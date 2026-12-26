"""Điều phối control B2.3: request bất biến, ACK thật và deadline chung.

Module này không tạo ROS context hoặc tự cấp runtime authority. Runner sở hữu
node/client, lifecycle, guard và sink; port nhận đúng generated interface.
"""
from __future__ import annotations

import asyncio
from collections import OrderedDict
from dataclasses import dataclass
import hashlib
import threading
import time
from typing import Callable

from rclpy.serialization import deserialize_message, serialize_message
from mecanum_nav_rl_interfaces.msg import SafetyLifecycleState
from mecanum_nav_rl_interfaces.srv import LocalTrainingBackendControl as Control
from mecanum_nav_rl.runtime_simulation.local_training_ports import LocalTrainingBackendControlPort


def bounded_cleanup_call(callback, *, deadline_ns, now, label, pending):
    """Chỉ dùng cho thao tác đóng cục bộ hoặc ghi chứng cứ, không gửi RPC."""
    errors = []

    def invoke():
        try:
            callback()
        except BaseException as exc:
            errors.append(exc)

    thread = threading.Thread(target=invoke, name='cleanup-' + label, daemon=True)
    thread.start()
    # Chừa ngân sách cho INHIBIT ngay cả khi khóa hoặc sink không trả về.
    thread.join(min(.02, max(0., (deadline_ns - now()) / 10_000_000_000)))
    if thread.is_alive():
        pending.append(thread)
        raise TimeoutError(label + ':cleanup_call_not_joined')
    if errors:
        raise errors[0]


@dataclass(frozen=True)
class BackendSessionIdentity:
    session_id: str
    config_hash: str
    asset_manifest_sha256: str
    coordinator_ingress_instance_id: int
    backend_instance_id: int

    def __post_init__(self):
        if (not isinstance(self.session_id, str) or not self.session_id
                or self.session_id != self.session_id.strip() or len(self.session_id) > 64):
            raise ValueError('B23 session identity invalid')
        for digest in (self.config_hash, self.asset_manifest_sha256):
            if not isinstance(digest, str) or len(digest) != 64 or any(c not in '0123456789abcdef' for c in digest):
                raise ValueError('B23 config/asset digest invalid')
        for value in (self.coordinator_ingress_instance_id, self.backend_instance_id):
            if type(value) is not int or not 0 < value < 2**64:
                raise ValueError('B23 instance identity invalid')


@dataclass(frozen=True)
class BackendControlAck:
    request_bytes: bytes
    response_bytes: bytes
    observed_steady_ns: int

    @property
    def response(self):
        return deserialize_message(self.response_bytes, Control.Response)

    @property
    def request(self):
        return deserialize_message(self.request_bytes, Control.Request)


def validate_applied_ack_handoff(callback_ack: BackendControlAck,
                                 transaction_ack: BackendControlAck) -> bool:
    """Verify that the executor callback and waiter observed one APPLIED ACK.

    The callback opens pending admission before the worker coroutine resumes.
    The transaction waiter later joins that already completed response. Compare
    contract fields, not CDR padding, and fail closed if either observation
    changes the request identity or the backend's application fact.
    Returns whether the two serialized response payloads were byte-identical.
    """
    if (not isinstance(callback_ack, BackendControlAck)
            or not isinstance(transaction_ack, BackendControlAck)
            or callback_ack.request_bytes != transaction_ack.request_bytes):
        raise BackendControlError('backend callback/waiter ACK request identity changed')
    left, right = callback_ack.response, transaction_ack.response
    fields = (
        'schema_version', 'backend_instance_id', 'request_sequence', 'result',
        'reason_code', 'binding_revision', 'applied_binding_revision',
        'applied_physics_iteration',
    )
    if any(getattr(left, field) != getattr(right, field) for field in fields):
        raise BackendControlError('backend callback/waiter APPLIED ACK semantics changed')
    if bytes(left.pending_admission_token) != bytes(right.pending_admission_token):
        raise BackendControlError('backend callback/waiter admission token changed')
    if (left.applied_sim_stamp.sec != right.applied_sim_stamp.sec
            or left.applied_sim_stamp.nanosec != right.applied_sim_stamp.nanosec):
        raise BackendControlError('backend callback/waiter application timestamp changed')
    return callback_ack.response_bytes == transaction_ack.response_bytes


def lifecycle_request_fields(snapshot: SafetyLifecycleState) -> dict:
    """Sao chép facts nguồn, gồm motion_permitted; không đổi READY thành hold giả."""
    if not isinstance(snapshot, SafetyLifecycleState):
        raise TypeError('actual SafetyLifecycleState is required')
    return {
        'episode_generation': snapshot.episode_generation,
        'reset_epoch': snapshot.reset_epoch,
        'runtime_generation': snapshot.runtime_generation,
        'lifecycle_sequence': snapshot.sequence,
        'primary_state': snapshot.primary_state,
        'barrier_state': snapshot.barrier_state,
        'lifecycle_header_stamp': snapshot.header.stamp,
        'lifecycle_frame_id': snapshot.header.frame_id,
        'barrier_stamp': snapshot.barrier_stamp,
        'motion_permitted': snapshot.motion_permitted,
    }


class BackendControlError(RuntimeError):
    def __init__(self, message: str, ack: BackendControlAck | None = None):
        super().__init__(message)
        self.ack = ack


class BackendControlSession:
    """Một sequence/revision owner cho backend service trong đúng phiên."""

    MUTATION_NS = 1_000_000_000
    POLL_NS = 5_000_000
    _PINNED = frozenset((
        'schema_version', 'coordinator_ingress_instance_id', 'request_sequence',
        'expected_binding_revision', 'expected_backend_instance_id',
        'session_id', 'config_hash', 'asset_manifest_sha256',
    ))

    def __init__(self, port: LocalTrainingBackendControlPort,
                 identity: BackendSessionIdentity, *, emit: Callable[[str, dict], None],
                 now_ns: Callable[[], int] = time.monotonic_ns,
                 pause: Callable = asyncio.sleep, defer_inhibit_request=False):
        self._defer_inhibit_request = defer_inhibit_request
        self.pending_cleanup_writes = []
        if (Control.Request.SCHEMA_VERSION != 2
                or Control.Response.RESPONSE_SCHEMA_VERSION != 2):
            raise ValueError('B23 requires schema 2 at both control endpoints')
        if not isinstance(identity, BackendSessionIdentity) or not callable(emit):
            raise TypeError('B23 identity/evidence sink required')
        self.identity = identity
        self._port, self._emit = port, emit
        self._now_ns, self._pause = now_ns, pause
        self._sequence = 0
        self._revision = 0
        self._last_clock_ns = -1
        self._faulted = False
        self._uncertain_mutation = False
        self._lock = asyncio.Lock()
        self._futures = []
        self._active_task = None
        self.evidence_errors = []
        self.inhibit_status = None
        self.inhibit_dispatches = 0
        self._completed_acks = OrderedDict()

    @property
    def revision(self):
        return self._revision

    @property
    def owned_calls(self):
        return tuple(self._futures)

    def _now(self):
        now = self._now_ns()
        if type(now) is not int or now < 0 or now < self._last_clock_ns:
            self._faulted = True
            raise BackendControlError('control monotonic clock invalid')
        self._last_clock_ns = now
        return now

    async def _bounded_pause(self, deadline):
        before = self._now()
        remaining = deadline - before
        if remaining <= 0:
            raise TimeoutError('backend control deadline expired')
        await self._pause(min(self.POLL_NS, remaining) / 1_000_000_000)
        if self._now() <= before:
            raise BackendControlError('control pause did not advance monotonic clock')

    def _request_bytes(self, operation, fields):
        if self._PINNED.intersection(fields):
            raise ValueError('cannot override pinned backend identity/revision')
        request = Control.Request()
        request.schema_version = request.SCHEMA_VERSION
        request.operation = operation
        request.coordinator_ingress_instance_id = self.identity.coordinator_ingress_instance_id
        request.expected_backend_instance_id = self.identity.backend_instance_id
        request.session_id = self.identity.session_id
        request.config_hash = self.identity.config_hash
        request.asset_manifest_sha256 = self.identity.asset_manifest_sha256
        request.request_sequence = self._sequence + 1
        request.expected_binding_revision = self._revision
        known = request.get_fields_and_field_types()
        for key, value in fields.items():
            if key not in known:
                raise ValueError('unknown backend request field: ' + key)
            setattr(request, key, value)
        return serialize_message(request)

    def _emit_control(self, operation, event, facts):
        if operation != Control.Request.OP_INHIBIT and not hasattr(self, '_inhibit_deadline'):
            return self._emit(event, facts)
        if self.pending_cleanup_writes:
            raise TimeoutError('ghi INHIBIT trước chưa xác nhận')
        bounded_cleanup_call(lambda: self._emit(event, facts),
            deadline_ns=self._inhibit_deadline, now=self._now_ns,
            label=event, pending=self.pending_cleanup_writes)

    def _record_control(self, operation, event, facts):
        try:
            self._emit_control(operation, event, facts)
        except Exception as error:
            cause = f' <- {error.__cause__!r}' if error.__cause__ is not None else ''
            self.evidence_errors.append(f"{event}[{facts['request_sequence']}]:{error!r}{cause}")
            if operation != Control.Request.OP_INHIBIT:
                raise

    async def transact(self, operation: int, *, deadline_ns: int,
                       on_applied: Callable[[BackendControlAck], None] | None = None,
                       **fields) -> BackendControlAck:
        if type(deadline_ns) is not int:
            raise TypeError('backend control deadline must be monotonic integer nanoseconds')
        if on_applied is not None and not callable(on_applied):
            raise TypeError('backend APPLIED callback must be callable')
        if operation == Control.Request.OP_INHIBIT:
            self._faulted = True
            self.inhibit_dispatches = 0
            self.inhibit_status = dict(state='NOT_SUBMITTED', request_sequence=None, submits=0)
        start = self._now()
        deadline = min(deadline_ns, start + self.MUTATION_NS)
        if operation == Control.Request.OP_INHIBIT:
            self._inhibit_deadline = deadline
        while self._lock.locked():
            await self._bounded_pause(deadline)
        async with self._lock:
            if self._faulted and operation != Control.Request.OP_INHIBIT:
                raise BackendControlError('backend session already uncertain/faulted')
            if deadline <= self._now():
                raise TimeoutError('backend control deadline expired before submit')
            raw = self._request_bytes(operation, fields)
            request = deserialize_message(raw, Control.Request)
            self._active_task = asyncio.current_task()
            submits = 0
            try:
                facts = {'request_sequence': request.request_sequence,
                           'operation': operation, 'request_cdr_hex': raw.hex(),
                           'request_sha256': hashlib.sha256(raw).hexdigest(),
                           'started_ns': start, 'deadline_ns': deadline}
                defer = operation == Control.Request.OP_INHIBIT and self._defer_inhibit_request
                if not defer:
                    self._record_control(operation, 'CONTROL_REQUEST', facts)
                while self._now() < deadline:
                    # Mỗi lần gửi lấy lại cùng bytes: QUEUED không tạo request/actor mới.
                    outgoing = deserialize_message(raw, Control.Request)
                    if self._now() >= deadline:
                        raise TimeoutError('backend control deadline expired before submit')
                    # Từ lúc vào submit, kể cả ngoại lệ cũng không chứng minh chưa gửi.
                    self._sequence = request.request_sequence
                    submits += 1
                    if operation == Control.Request.OP_INHIBIT:
                        self.inhibit_status = dict(state='SUBMITTED_UNKNOWN',
                            request_sequence=self._sequence, submits=submits)
                    try:
                        future = self._port.submit(outgoing)
                        if operation == Control.Request.OP_INHIBIT:
                            # Port đã trả future, chưa chứng minh backend nhận hoặc ACK.
                            self.inhibit_dispatches += 1
                    finally:
                        if defer and submits == 1:
                            self._record_control(operation, 'CONTROL_REQUEST', facts)
                    self._futures.append(future)
                    future_completed_ns = []
                    add_done_callback = getattr(future, 'add_done_callback', None)
                    if callable(add_done_callback):
                        # Ghi mốc Future được rclpy hoàn tất, tách khỏi lúc
                        # coroutine worker được lập lịch lại để quan sát ACK.
                        # Với đường bind POLICY, callback APPLIED đã được xác
                        # minh có thể mở admission ngay trên control executor;
                        # không để worker polling làm trễ Safety tick kế tiếp.
                        hook_state = {'invoked':False, 'ack':None, 'error':None}
                        hook_lock = threading.Lock()

                        def invoke_applied_hook(ack, *, _state=hook_state,
                                                _lock=hook_lock, _callback=on_applied):
                            with _lock:
                                if _state['invoked']:
                                    if (_state['ack'] is None
                                            or _state['ack'].response_bytes != ack.response_bytes):
                                        _state['error'] = BackendControlError(
                                            'APPLIED callback observed conflicting ACK')
                                    return
                                _state['invoked'] = True
                                _state['ack'] = ack
                                try:
                                    _callback(ack)
                                except BaseException as error:
                                    _state['error'] = error

                        def observe_future(_future, *, _completed=future_completed_ns,
                                _state=hook_state, _lock=hook_lock, _request=request,
                                _raw=raw, _deadline=deadline,
                                _invoke=invoke_applied_hook):
                            completed_ns = self._now_ns()
                            _completed.append(completed_ns)
                            if on_applied is None or completed_ns >= _deadline:
                                return
                            try:
                                response = _future.result()
                                ack = self._validated_response_ack(
                                    request=_request, request_bytes=_raw,
                                    response=response, observed_ns=completed_ns,
                                    allow_queued=True)
                                if ack is not None and on_applied is not None:
                                    _invoke(ack)
                            except BaseException as error:
                                with _lock:
                                    _state['error'] = error

                        add_done_callback(observe_future)
                    else:
                        hook_state = None
                        hook_lock = None
                    while not future.done():
                        await self._bounded_pause(deadline)
                    observed = self._now()
                    if observed >= deadline:
                        raise TimeoutError('backend ACK observed after deadline')
                    try:
                        response = future.result()
                    finally:
                        self._futures.remove(future)
                    if not isinstance(response, Control.Response):
                        raise BackendControlError('backend ACK missing/generated type mismatch')
                    ack = BackendControlAck(raw, serialize_message(response), observed)
                    self._record_control(operation, 'CONTROL_RESPONSE', {'request_sequence': request.request_sequence,
                               'observed_ns': observed, 'response_cdr_hex': ack.response_bytes.hex(),
                               'result': response.result, 'reason': response.reason_code,
                               'future_completed_ns': (future_completed_ns[0]
                                   if future_completed_ns else None),
                               'future_observation_delay_ns': (observed - future_completed_ns[0]
                                   if future_completed_ns else None)})
                    if (response.schema_version != response.RESPONSE_SCHEMA_VERSION
                            or response.request_sequence != request.request_sequence
                            or response.backend_instance_id != self.identity.backend_instance_id):
                        raise BackendControlError('backend ACK identity/schema mismatch', ack)
                    if response.result == response.RESULT_QUEUED:
                        if response.reason_code != response.REASON_NONE or any(response.pending_admission_token):
                            raise BackendControlError('QUEUED ACK contains reason or admission token', ack)
                        await self._bounded_pause(deadline)
                        continue
                    ack = self._validated_response_ack(request=request,
                        request_bytes=raw, response=response, observed_ns=observed,
                        allow_queued=False)
                    token = bytes(response.pending_admission_token)
                    if hook_state is not None and on_applied is not None:
                        # Do not let the coroutine's polling path race the
                        # executor callback and perform admission work itself.
                        # The callback is the low-latency handoff; await its
                        # completion using the same transaction deadline.
                        while True:
                            with hook_lock:
                                if hook_state['error'] is not None:
                                    raise BackendControlError(
                                        'backend APPLIED callback failed', ack) from hook_state['error']
                                if hook_state['invoked']:
                                    break
                            await self._bounded_pause(deadline)
                    elif on_applied is not None:
                        on_applied(ack)
                    if operation == Control.Request.OP_INHIBIT:
                        if self._now() >= deadline:
                            raise TimeoutError('INHIBIT ACK validation exceeded deadline')
                        self.inhibit_status = dict(state='APPLIED', observed_ns=observed,
                            revision=response.applied_binding_revision,
                            request_sequence=request.request_sequence, submits=submits)
                        self._uncertain_mutation = False
                    self._revision = response.applied_binding_revision
                    self._record_control(operation, 'ACK_OBSERVED', {'request_sequence': request.request_sequence,
                               'revision': self._revision, 'observed_ns': observed,
                               'admission_token_hex': token.hex()})
                    self._completed_acks[request.request_sequence] = ack
                    if len(self._completed_acks) > 128:
                        self._completed_acks.popitem(last=False)
                    return ack
                raise TimeoutError('backend control mutation did not apply within deadline')
            except BaseException as error:
                self._faulted = True
                if (submits and self._revision == request.expected_binding_revision
                        and operation not in (Control.Request.OP_INHIBIT,
                                              Control.Request.OP_VERIFY_CONTACT_CAPABILITY)):
                    self._uncertain_mutation = True
                try:
                    self._emit_control(operation, 'CONTROL_UNCERTAIN', {'request_sequence': request.request_sequence,
                               'at_ns': self._now_ns(), 'error': type(error).__name__, 'detail': str(error)})
                except BaseException as sink_error:
                    self.evidence_errors.append(
                        f'CONTROL_UNCERTAIN[{request.request_sequence}]:{sink_error!r}')
                raise
            finally:
                self._active_task = None
                self._futures[:] = [call for call in self._futures if not call.done()]

    async def inhibit(self, *, deadline_ns: int) -> BackendControlAck:
        """Dừng transaction chờ ở client rồi gửi INHIBIT; không đợi hết 1 s mutation.

        Cancel client không chứng minh server đã hủy mutation: chỉ ACK INHIBIT
        từ native mới là fact đóng quyền. Call chưa xong vẫn thuộc session.
        """
        self._faulted = True
        # CONTROL_UNCERTAIN của RPC đang bị hủy cũng không được giữ đường dừng.
        self._inhibit_deadline = deadline_ns
        active = self._active_task
        if active is not None and active is not asyncio.current_task():
            self.inhibit_dispatches = 0
            self.inhibit_status = dict(state='NOT_SUBMITTED', request_sequence=None, submits=0)
            active.cancel()
            while not active.done():
                await self._bounded_pause(deadline_ns)
        return await self.transact(Control.Request.OP_INHIBIT, deadline_ns=deadline_ns)

    def cancel_pending_calls(self):
        """Thu hồi future local sau khi ingress đã đóng; không coi đây là backend ACK."""
        for future in tuple(self._futures):
            if not future.done():
                future.cancel()
        self._futures[:] = [future for future in self._futures if not future.done()]


    async def replay(self, original: BackendControlAck, *, deadline_ns: int) -> BackendControlAck:
        """Gửi lại bytes ACK đã thuộc session; không tăng sequence/revision/budget cũ."""
        if type(deadline_ns) is not int or not isinstance(original, BackendControlAck):
            raise TypeError('owned ACK and integer replay deadline required')
        request = original.request
        owned = self._completed_acks.get(request.request_sequence)
        if owned is None or owned.request_bytes != original.request_bytes or owned.response_bytes != original.response_bytes:
            raise BackendControlError('replay is not a retained owned APPLIED transaction')
        deadline = min(deadline_ns, self._now() + self.MUTATION_NS)
        while self._lock.locked():
            await self._bounded_pause(deadline)
        async with self._lock:
            if self._faulted and request.operation != Control.Request.OP_INHIBIT:
                raise BackendControlError('backend session already uncertain/faulted')
            if self._now() >= deadline:
                raise TimeoutError('replay deadline expired before submit')
            self._emit('CONTROL_EXACT_REPLAY', {'request_sequence': request.request_sequence,
                'request_sha256': hashlib.sha256(original.request_bytes).hexdigest(), 'deadline_ns': deadline})
            self._active_task = asyncio.current_task()
            future = None
            try:
                future = self._port.submit(deserialize_message(original.request_bytes, Control.Request))
                self._futures.append(future)
                while not future.done():
                    await self._bounded_pause(deadline)
                observed = self._now()
                if observed >= deadline:
                    raise TimeoutError('replay ACK observed after deadline')
                response = future.result()
                if not isinstance(response, Control.Response):
                    raise BackendControlError('replay ACK identity/schema mismatch')
                ack = BackendControlAck(original.request_bytes, serialize_message(response), observed)
                if (response.schema_version != 2
                        or response.backend_instance_id != self.identity.backend_instance_id
                        or response.request_sequence != request.request_sequence):
                    self._emit('CONTROL_REPLAY_RESPONSE_REJECTED', {
                        'request_sequence':request.request_sequence,
                        'response_cdr_hex':ack.response_bytes.hex(),
                        'observed_ns':observed,
                        'reason':'schema/backend/request identity mismatch'})
                    raise BackendControlError('replay ACK identity/schema mismatch', ack)
                self._emit('CONTROL_REPLAY_RESPONSE', {'request_sequence': request.request_sequence,
                    'response_cdr_hex': ack.response_bytes.hex(), 'observed_ns': observed})
                return ack
            except BaseException as error:
                self._faulted = True
                try:
                    self._emit('CONTROL_REPLAY_UNCERTAIN', {'request_sequence': request.request_sequence,
                        'error': repr(error), 'at_ns': self._now_ns()})
                except BaseException as sink_error:
                    self.evidence_errors.append(repr(sink_error))
                raise
            finally:
                self._active_task = None
                if future is not None and future.done():
                    self._futures.remove(future)

    def _validated_response_ack(self, *, request, request_bytes, response,
                                observed_ns, allow_queued):
        """Validate an actual response before it can open pending admission."""
        if (not isinstance(response, Control.Response)
                or response.schema_version != response.RESPONSE_SCHEMA_VERSION
                or response.request_sequence != request.request_sequence
                or response.backend_instance_id != self.identity.backend_instance_id):
            raise BackendControlError('backend ACK identity/schema mismatch')
        ack = BackendControlAck(request_bytes, serialize_message(response), observed_ns)
        if response.result == response.RESULT_QUEUED:
            if (not allow_queued or response.reason_code != response.REASON_NONE
                    or any(response.pending_admission_token)):
                raise BackendControlError('QUEUED ACK contains reason or admission token', ack)
            return None
        if response.result != response.RESULT_APPLIED or response.reason_code != response.REASON_NONE:
            raise BackendControlError('backend control rejected: ' + str(response.reason_code), ack)
        mutates = request.operation != Control.Request.OP_VERIFY_CONTACT_CAPABILITY
        expected = request.expected_binding_revision + int(mutates)
        allowed_revisions = {expected}
        if request.operation == Control.Request.OP_INHIBIT and self._uncertain_mutation:
            # Một mutation đã gửi có thể APPLIED dù client chưa nhận ACK.
            allowed_revisions.add(expected + 1)
        if (response.binding_revision not in allowed_revisions
                or response.applied_binding_revision != response.binding_revision
                or (response.applied_physics_iteration == 0
                    and request.operation != Control.Request.OP_INHIBIT)
                or response.applied_sim_stamp.sec < 0
                or not 0 <= response.applied_sim_stamp.nanosec < 1_000_000_000):
            raise BackendControlError('backend APPLIED revision/application fact invalid', ack)
        token = bytes(response.pending_admission_token)
        if request.operation == Control.Request.OP_BIND_PENDING_STEP and not any(token):
            raise BackendControlError('pending step APPLIED without admission token', ack)
        if request.operation != Control.Request.OP_BIND_PENDING_STEP and any(token):
            raise BackendControlError('non-pending ACK carries admission token', ack)
        return ack


class B1SnapshotPending(ValueError):
    """Chưa đủ facts trong budget; caller không được tạo transition thay thế."""

    def __init__(self, message, *, diagnostic=None):
        super().__init__(message)
        if diagnostic is not None and type(diagnostic) is not dict:
            raise TypeError('pending diagnostic must be a dict of observed facts')
        self.diagnostic = None if diagnostic is None else dict(diagnostic)


class LocalTrainingB1Adapter:
    """Ghép facts runtime thật rồi gọi transaction owner B1 không sửa core.

    Adapter đặc quyền giữ ingress để đọc oracle/reset. Vector trả cho POLICY
    chỉ được lắp từ scan, reference noisy, measured twist noisy và receipt.
    """

    def __init__(self, ingress, artifact_result, asset_manifest, *, scan_transform,
                 emit, task_id='local_training', goal_id='scenario_goal'):
        from mecanum_nav_rl.core.episode_lifecycle import EpisodeLifecycle
        from mecanum_nav_rl.core.rl_transition import RLTransitionCommitter
        from mecanum_nav_rl.simulation.contact_latch import ContactLatch
        from mecanum_nav_rl.tasks.scenario_artifact import ScenarioArtifactLoadResult
        import copy
        if (not isinstance(artifact_result, ScenarioArtifactLoadResult)
                or not artifact_result.ready or artifact_result.artifact is None):
            raise ValueError('B1 requires validated scenario artifact')
        artifact = artifact_result.artifact
        if (artifact.identity.gazebo_world_name != asset_manifest['world_id']
                or artifact.identity.world_file_sha256 != asset_manifest['world_file_sha256']
                or artifact.identity.scenario_content_sha256 != asset_manifest['scenario_artifacts'][
                    artifact.identity.scenario_id]['scenario_content_sha256']):
            raise ValueError('B1 scenario/asset closure mismatch')
        if not all(callable(value) for value in (scan_transform, emit)):
            raise TypeError('B1 requires actual scan transform and evidence sink')
        self.ingress, self.artifact_result = ingress, artifact_result
        self.asset_manifest = copy.deepcopy(asset_manifest)
        self.scan_transform, self.emit = scan_transform, emit
        self.task_id, self.goal_id = task_id, goal_id
        self.lifecycle = EpisodeLifecycle()
        self.committer = RLTransitionCommitter(self.lifecycle)
        self.contact = ContactLatch()
        self.binding = None
        self.last_contact_iteration = 0
        self.issuance = None
        self.action_barrier_ns = None
        self._application_logged = set()
        p = ingress.profile
        self.scales = tuple(p[key] for key in ('max_vx_mps', 'max_vy_mps', 'max_wz_radps'))

    def begin_reset(self):
        from mecanum_nav_rl.runtime_simulation.local_training_ingress import lifecycle_identity
        from mecanum_nav_rl.tasks.scenario_artifact import scenario_session_binding_from_ready_artifact
        if self.ingress.lifecycle is None or self.ingress.fault:
            raise ValueError('reset has no valid lifecycle source')
        identity = lifecycle_identity(self.ingress.lifecycle)
        self.binding = scenario_session_binding_from_ready_artifact(self.artifact_result, identity)
        result = self.lifecycle.begin_reset(identity, self.binding)
        self.lifecycle.wait_for_initial_observation(identity)
        self.contact.reset(identity)
        self.last_contact_iteration = 0
        self.issuance = self.action_barrier_ns = None
        self.emit('B1_RESET_STARTED', {'identity': list((identity.episode_generation,
            identity.reset_epoch, identity.runtime_generation)), 'steady_ns': self.ingress.now()})
        return result

    def _joined(self, cutoff_ns, *, evaluation_ros_now_ns=None,
                evaluation_steady_now_ns=None):
        from nav_msgs.msg import Odometry
        from sensor_msgs.msg import LaserScan
        from mecanum_nav_rl_interfaces.msg import SimulationContactState
        from mecanum_nav_rl.runtime_simulation.local_training_ingress import stamp_ns, lifecycle_identity, quaternion_rpy
        from mecanum_nav_rl.simulation.local_training_io import validate_dual_clock_freshness
        source = self.ingress
        if source.fault or self.binding is None or source.lifecycle is None:
            raise ValueError('B1 source/context fault or missing binding')
        identity = lifecycle_identity(source.lifecycle)
        if identity != self.binding.lifecycle_identity:
            raise ValueError('B1 lifecycle changed before transaction')
        if cutoff_ns not in source.scans or cutoff_ns not in source.noisy_samples:
            nearest_noisy_stamp = min(
                source.noisy_samples,
                key=lambda stamp: (abs(stamp - cutoff_ns), stamp),
                default=None,
            )
            nearest_noisy = (None if nearest_noisy_stamp is None
                else source.noisy_samples[nearest_noisy_stamp])
            scan = source.scans.get(cutoff_ns)
            noisy = source.noisy_samples.get(cutoff_ns)
            raise B1SnapshotPending('exact scan/noisy pair is not available', diagnostic={
                'cutoff_ns': cutoff_ns,
                'scan_exact_present': scan is not None,
                'scan_received_steady_ns': (None if scan is None
                    else scan.received_steady_ns),
                'noisy_exact_present': noisy is not None,
                'noisy_exact_received_steady_ns': (None if noisy is None
                    else noisy.received_steady_ns),
                'nearest_noisy_stamp_ns': nearest_noisy_stamp,
                'nearest_noisy_offset_ns': (None if nearest_noisy_stamp is None
                    else nearest_noisy_stamp - cutoff_ns),
                'nearest_noisy_received_steady_ns': (None if nearest_noisy is None
                    else nearest_noisy.received_steady_ns),
                'noisy_buffer_count': len(source.noisy_samples),
                'noisy_buffer_min_stamp_ns': (None if not source.noisy_samples
                    else next(iter(source.noisy_samples))),
                'noisy_buffer_max_stamp_ns': (None if not source.noisy_samples
                    else next(reversed(source.noisy_samples))),
            })
        scan, noisy = source.scans[cutoff_ns], source.noisy_samples[cutoff_ns]
        pairs = source.physics_pairs_at(cutoff_ns)
        if len(pairs) != 1:
            raise B1SnapshotPending('exact oracle/backend iteration pair is not available')
        pair = pairs[0]
        ros_now = (source.ros_now() if evaluation_ros_now_ns is None
                   else evaluation_ros_now_ns)
        steady_now = (source.now() if evaluation_steady_now_ns is None
                      else evaluation_steady_now_ns)
        if (type(ros_now) is not int or ros_now < cutoff_ns
                or type(steady_now) is not int or steady_now > source.now()):
            raise B1SnapshotPending('sample evaluation clock is invalid')
        for name, stamp, received, age_ms in (
                ('scan', cutoff_ns, scan.received_steady_ns, source.profile['scan_max_age_ms']),
                ('noisy odometry', cutoff_ns, noisy.received_steady_ns, source.profile['odometry_max_age_ms']),
                ('oracle', cutoff_ns, pair.oracle_received_steady_ns, source.profile['oracle_max_age_ms']),
                ('lifecycle', stamp_ns(source.lifecycle.header.stamp), source.lifecycle_received_ns,
                 source.profile['lifecycle_max_age_ms'])):
            try:
                validate_dual_clock_freshness(source_ros_ns=stamp, now_ros_ns=ros_now,
                    receive_steady_ns=received, now_steady_ns=steady_now, max_age_ns=age_ms * 1_000_000)
            except ValueError as error:
                if str(error) == 'input exceeds ROS or local steady receive age':
                    # policy_step may inspect retained cutoffs in order while
                    # newer sensor pairs arrive. An expired candidate is not
                    # committable, but must not abort evaluation of the next
                    # fresh cutoff. Future/malformed timestamps still fail
                    # closed in the validator above.
                    raise B1SnapshotPending(f'joined {name} freshness age expired') from error
                raise
        if not 0 <= steady_now - pair.backend_received_steady_ns <= source.profile['backend_status_receive_age_ms'] * 1_000_000:
            # A cutoff candidate can age while policy_step scans older samples
            # before a newer applied receipt arrives. It is not a valid
            # transaction, but it must not abort evaluation of later cutoffs.
            raise B1SnapshotPending('joined backend state receive age expired')
        oracle = deserialize_message(pair.oracle_bytes, Odometry)
        status = deserialize_message(pair.backend_bytes, SimulationContactState)
        if (stamp_ns(oracle.header.stamp) != cutoff_ns or stamp_ns(status.header.stamp) != cutoff_ns
                or noisy.output.snapshot.timestamp_ns != cutoff_ns or noisy.lifecycle != identity
                or lifecycle_identity(status) != identity or status.physics_iteration != pair.iteration
                or stamp_ns(source.lifecycle.barrier_stamp) >= cutoff_ns):
            raise ValueError('exact source/context/barrier pairing failed')
        quaternion_rpy(oracle.pose.pose.orientation)
        return {'identity': identity, 'scan': deserialize_message(scan.message_bytes, LaserScan),
                'scan_record': scan, 'noisy': noisy, 'pair': pair, 'oracle': oracle, 'status': status,
                'cutoff': cutoff_ns, 'ros_now': ros_now, 'steady_now': steady_now}

    def _selection(self, facts, *, reset):
        from mecanum_nav_rl.core.issued_command_cutoff import (
            ReceiptStreamBinding, CutoffStatus, select_reset_zero_at_cutoff, select_final_issued_at_cutoff,
        )
        from mecanum_nav_rl.runtime_simulation.local_training_ingress import stamp_ns
        source = self.ingress
        stream = ReceiptStreamBinding(source.final_publisher_id, source.identity.session_id,
            source.identity.config_hash, facts['identity'], 'base_link')
        barrier = stamp_ns(source.lifecycle.barrier_stamp)
        phase_start = barrier if reset else max(barrier, self.action_barrier_ns)
        # Ingress đã kiểm toàn chuỗi; core chỉ nhận cửa sổ pha sau barrier.
        # Lịch sử trước pha vẫn được giữ nguyên để audit, không dùng làm fallback.
        receipts = tuple(receipt for receipt in source.receipts if receipt.lifecycle == facts['identity']
                         and receipt.publish_stamp_ns > phase_start)
        kwargs = dict(binding=stream, cutoff_ros_ns=facts['cutoff'], evaluation_ros_now_ns=facts['ros_now'],
            evaluation_steady_now_ns=facts['steady_now'],
            reset_barrier_ros_ns=stamp_ns(source.lifecycle.barrier_stamp), physical_scales=self.scales)
        selection = (select_reset_zero_at_cutoff(receipts, **kwargs) if reset else
                     select_final_issued_at_cutoff(receipts, issuance=self.issuance,
                        action_barrier_ros_ns=self.action_barrier_ns, **kwargs))
        if selection.status is CutoffStatus.PENDING:
            raise B1SnapshotPending('B1 cutoff pending: ' + str(selection.reason))
        if selection.status is not CutoffStatus.READY:
            if (not reset and selection.reason ==
                    'the step has no matching successfully issued POLICY receipt'):
                # Safety may still be evaluating the already-issued slot, or
                # may reject it. Keep the current B1 attempt pending within
                # its existing step deadline; only a real matching receipt can
                # make a later exact cutoff ready.
                raise B1SnapshotPending('POLICY receipt not yet observed')
            if (not reset and selection.reason ==
                    'POLICY issuance is after this observation cutoff'):
                # A scan cutoff can precede the final publication receipt for
                # the already-issued step. Let the runner advance to a later
                # exact cutoff within its existing step deadline; never reuse
                # or synthesize a receipt at this earlier boundary.
                raise B1SnapshotPending('POLICY receipt follows observation cutoff')
            if reset and selection.reason == 'ready selection receipt is stale or future':
                raise B1SnapshotPending(
                    'B1 reset cutoff pending: selected SAFE_STOP receipt '
                    'exceeds the unchanged 500 ms freshness limit'
                )
            raise ValueError('B1 cutoff rejected: ' + str(selection.reason))
        return selection

    def preview_observation0_selection(self, cutoff_ns):
        """Select the reset receipt boundary without committing the B1 episode."""
        with self.ingress.lock:
            facts = self._joined(cutoff_ns)
            return self._selection(facts, reset=True)

    def _prove_application(self, receipt, cutoff_ns):
        from mecanum_nav_rl_interfaces.msg import SimulationContactState
        from mecanum_nav_rl.runtime_simulation.local_training_ingress import stamp_ns, lifecycle_identity
        # `physics_pairs` is the rolling oracle/status join window used by
        # observation cutoffs. A POLICY step can wait for its adjacent receipt
        # while newer physics pairs arrive, so a valid application may age out
        # of that 64-sample window before B1 retries the same cutoff. The ingress
        # application ledger is recorded from the native status callback and
        # joined to the exact accepted receipt; use that pinned fact here.
        with self.ingress.lock:
            key = receipt.final_publish_sequence
            accepted_receipt = self.ingress._receipt_views.get(key)
            raw = self.ingress._application_bytes.get(key)
            if accepted_receipt != receipt or raw is None:
                raise B1SnapshotPending('selected receipt lacks native application at/before cutoff')
            raw = bytes(raw)
        status = deserialize_message(raw, SimulationContactState)
        applied_stamp = stamp_ns(status.applied_sim_stamp)
        if (not status.applied_receipt_valid or status.local_zero_override
                or lifecycle_identity(status) != receipt.lifecycle
                or status.applied_final_publisher_instance_id != receipt.final_publisher_instance_id
                or status.applied_final_publish_sequence != receipt.final_publish_sequence
                or status.applied_physics_iteration != status.physics_iteration
                or applied_stamp != stamp_ns(status.header.stamp)
                or not receipt.publish_stamp_ns <= applied_stamp <= cutoff_ns):
            raise B1SnapshotPending('selected receipt lacks native application at/before cutoff')
        return status

    def _applied_policy_receipt_at_cutoff(self, token, cutoff_ns):
        """Choose the freshest applied publication for this one POLICY slot.

        The publisher may repeat an already-issued envelope while the runner
        waits for the exact observation cutoff. All repeats retain the same
        source sequence and transition identity; B1 freshness is measured from
        the receipt selected here, while adapter issuance remains exactly once.
        """
        from mecanum_nav_rl.core.issued_command_cutoff import ReceiptSource

        policies = [receipt for receipt in self.ingress.receipts
            if receipt.source is ReceiptSource.POLICY
            and receipt.lifecycle == token.identity
            and receipt.transition_id == token.transition_id
            and receipt.source_instance_id == self.ingress.policy_source_id
            and receipt.source_sequence == token.step_index
            and receipt.publish_stamp_ns <= cutoff_ns]
        for receipt in sorted(
                policies, key=lambda value: value.final_publish_sequence,
                reverse=True):
            try:
                return receipt, self._prove_application(receipt, cutoff_ns)
            except B1SnapshotPending:
                continue
        return None

    def _goal_fact(self, facts, transition=None):
        from mecanum_nav_rl.core.goal_facts import GoalFactProvenance, GoalFactJoinMode
        from mecanum_nav_rl.core.lifecycle_types import ExactObservationProvenance
        from mecanum_nav_rl.tasks.training_task_oracle import TrainingTaskOracle, OraclePose2D
        from mecanum_nav_rl.runtime_simulation.local_training_ingress import quaternion_rpy
        stamp = facts['cutoff']
        provenance = ExactObservationProvenance(facts['identity'], stamp, stamp, stamp)
        pose = facts['oracle'].pose.pose
        result = TrainingTaskOracle().derive_goal_fact(artifact_result=self.artifact_result,
            pose=OraclePose2D(pose.position.x, pose.position.y, quaternion_rpy(pose.orientation)[2], self.binding),
            provenance=GoalFactProvenance(GoalFactJoinMode.RESET_OBSERVATION0 if transition is None
                else GoalFactJoinMode.STEP_TRANSITION, self.binding, provenance, stamp, transition),
            expected_transition_identity=transition)
        if result.fact is None:
            raise ValueError('task oracle rejected actual source: ' + result.status.value)
        return provenance, result

    def _observation(self, facts, selection):
        import math
        import numpy as np
        from mecanum_nav_rl.config.models import ObservationConfig, MotionLimitsConfig
        from mecanum_nav_rl.observations.lidar import LidarAngularBinner, RawLidarScan
        from mecanum_nav_rl.observations.measured_twist import MeasuredTwistFeatureExtractor
        from mecanum_nav_rl.observations.local_training_reference import (
            NoisyOdometryContext, LocalTrainingGoal, build_local_training_reference,
        )
        from mecanum_nav_rl.observations.v3_snapshot_types import (
            ActiveLifecycleConfigContext, LidarSnapshot, LocalReferenceSnapshot,
            MeasuredTwistSnapshot, FinalIssuedReceiptContext, LIFECYCLE_BARRIER_CONTRACT_ID,
            FRAME_TF_CONTRACT_ID, LIDAR_CONTRACT_ID, LOCAL_REFERENCE_CONTRACT_ID, MEASURED_TWIST_CONTRACT_ID,
        )
        from mecanum_nav_rl.observations.v3_snapshot_validation import validate_observation_inputs
        from mecanum_nav_rl.observations.v3_observation_assembler import assemble_observation
        sample, scan, identity = facts['noisy'], facts['scan'], facts['identity']
        odom = NoisyOdometryContext(sample.output.snapshot, identity,
            self.binding.coordinate_reference_id, self.binding.scenario_id, sample.received_steady_ns)
        goal = self.artifact_result.artifact.task_definition.goal
        reference = build_local_training_reference(LocalTrainingGoal(goal.x_m, goal.y_m,
            self.binding.coordinate_reference_id, self.binding.scenario_id), odom,
            evaluation_ros_now_ns=facts['ros_now'], evaluation_steady_now_ns=facts['steady_now'],
            scan_timestamp_ns=facts['cutoff'], scan_lifecycle=identity, scan_scenario_identity=self.binding.scenario_id)
        if not reference.ready:
            raise ValueError('noisy reference rejected: ' + str(reference.reason))
        config = ObservationConfig()
        limits = MotionLimitsConfig(max_vx_mps=self.scales[0], max_vy_mps=self.scales[1], max_wz_radps=self.scales[2])
        twist = MeasuredTwistFeatureExtractor(config, limits).extract(sample.output.snapshot)
        if twist.features is None:
            raise ValueError('noisy twist not ready')
        sector = LidarAngularBinner(config).bin_scan(RawLidarScan(facts['cutoff'], scan.angle_min,
            scan.angle_increment, scan.range_min, scan.range_max, tuple(scan.ranges)))
        # Clearance dùng transform base_link thật, đối chiếu extrinsic asset.
        transform = self.scan_transform()
        translation, rotation = transform.transform.translation, transform.transform.rotation
        expected = self.asset_manifest['sensor']['extrinsic_xyz_m']
        if (any(abs(a - b) > 1e-9 for a, b in zip((translation.x, translation.y, translation.z), expected))
                or any(abs(v) > 1e-9 for v in (rotation.x, rotation.y, rotation.z))
                or abs(abs(rotation.w) - 1.) > 1e-9):
            raise ValueError('scan transform differs from verified asset')
        points = ((translation.x + (scan.range_max if value == math.inf else value) * math.cos(scan.angle_min + i * scan.angle_increment),
                   translation.y + (scan.range_max if value == math.inf else value) * math.sin(scan.angle_min + i * scan.angle_increment))
                  for i, value in enumerate(scan.ranges))
        clearance = max(0., min(math.hypot(x, y) for x, y in points) - self.ingress.profile['robot_bounding_radius_m'])
        common = (identity.episode_generation, identity.reset_epoch, identity.runtime_generation, self.ingress.identity.config_hash)
        normalized = tuple(float(value) for value in np.asarray(selection.normalized_command, dtype=np.float32))
        inputs = validate_observation_inputs(context=ActiveLifecycleConfigContext(LIFECYCLE_BARRIER_CONTRACT_ID, *common),
            lidar=LidarSnapshot(LIDAR_CONTRACT_ID, FRAME_TF_CONTRACT_ID, *common, 'lidar_frame',
                tuple(float(value / scan.range_max) for value in sector.sector_ranges_m)),
            local_reference=LocalReferenceSnapshot(LOCAL_REFERENCE_CONTRACT_ID, FRAME_TF_CONTRACT_ID, *common,
                'base_link', tuple(float(value) for value in reference.features)),
            measured_twist=MeasuredTwistSnapshot(MEASURED_TWIST_CONTRACT_ID, FRAME_TF_CONTRACT_ID, *common,
                'base_link', twist.features),
            receipt=FinalIssuedReceiptContext(LIFECYCLE_BARRIER_CONTRACT_ID, FRAME_TF_CONTRACT_ID,
                *common, 'base_link', normalized))
        assembled = assemble_observation(inputs)
        if not assembled.ready or assembled.vector is None:
            raise ValueError('81D observation assembly rejected')
        self.emit('OBSERVATION_81D_ASSEMBLED', {'cutoff_ns': facts['cutoff'],
            'dtype': str(assembled.vector.dtype), 'shape': list(assembled.vector.shape),
            'vector_sha256': hashlib.sha256(assembled.vector.tobytes()).hexdigest(),
            'vector': [float(value) for value in assembled.vector],
            'selected_receipt_key': selection.receipt.receipt_key,
            'adjacent_receipt_key': selection.adjacent_receipt.receipt_key,
            'noisy_sample_received_ns': sample.received_steady_ns,
            'scan_received_ns': facts['scan_record'].received_steady_ns,
            'evaluation_ros_ns': facts['ros_now'], 'evaluation_steady_ns': facts['steady_now']})
        return inputs, assembled.vector, reference, odom, twist, clearance

    def commit_observation0(self, cutoff_ns, *, expected_selection_keys=None):
        from mecanum_nav_rl.core.episode_lifecycle import ResetCommitCandidate, ResetZeroReceipt, EpisodeOperationStatus
        from mecanum_nav_rl.observations.previous_command import PreviousNormalizedCommand
        from mecanum_nav_rl.runtime_simulation.local_training_ingress import stamp_ns
        with self.ingress.lock:
            facts = self._joined(cutoff_ns)
            selection = self._selection(facts, reset=True)
            actual_keys = (selection.receipt.receipt_key, selection.adjacent_receipt.receipt_key)
            if expected_selection_keys is not None and actual_keys != expected_selection_keys:
                raise B1SnapshotPending('reset receipt selection changed before B1 commit')
            self._prove_application(selection.receipt, cutoff_ns)
            self._observe_contact(cutoff_ns)
            if self.contact.state.contact_active:
                raise ValueError('reset observation0 has active contact')
            provenance, goal_result = self._goal_fact(facts)
            observed = self._observation(facts, selection)
            observation, clearance = observed[1], observed[-1]
            if clearance < self.ingress.profile['reset_footprint_clearance_expansion_m']:
                raise ValueError('reset observation0 clearance is not proven')
            goal = self.artifact_result.artifact.task_definition.goal
            result = self.lifecycle.commit_reset(ResetCommitCandidate(facts['identity'], provenance, goal_result,
                PreviousNormalizedCommand(0., 0., 0.), self.task_id, self.ingress.identity.session_id,
                self.goal_id, (goal.x_m, goal.y_m), stamp_ns(self.ingress.lifecycle.barrier_stamp),
                ResetZeroReceipt(selection.receipt.receipt_key, facts['identity'], selection.receipt.publish_stamp_ns,
                    'SAFE_STOP', PreviousNormalizedCommand(0., 0., 0.), selection, selection.stream_binding)))
            if result.status is not EpisodeOperationStatus.RESET_COMMITTED:
                raise ValueError('B1 reset commit rejected: ' + str(result.reason))
            self.emit('B1_RESET_COMMITTED', {'cutoff_ns': cutoff_ns, 'receipt_key': selection.receipt.receipt_key,
                'steady_ns': self.ingress.now()})
            # Không giao observation0 cho POLICY trước ACK backend CONFIRM.
            return observation, selection

    def begin_step(self):
        from mecanum_nav_rl.core.lifecycle_types import policy_transition_identity
        snapshot = self.lifecycle.snapshot
        if snapshot.identity is None or snapshot.step_index is None:
            raise ValueError('step has no committed B1 baseline')
        token = policy_transition_identity(identity=snapshot.identity, session_id=self.ingress.identity.session_id,
            source_instance_id=self.ingress.policy_source_id, source_sequence=snapshot.step_index + 1,
            step_index=snapshot.step_index + 1)
        self.lifecycle.begin_step(token)
        self.issuance = self.action_barrier_ns = None
        return token

    def record_issuance(self, envelope, *, action_barrier_ns):
        """Chỉ gọi sau publisher adapter trả về; không suy Safety/backend đã chấp nhận."""
        from mecanum_nav_rl.core.issued_command_cutoff import PolicyActionIssuance
        from mecanum_nav_rl.core.lifecycle_types import policy_transition_identity
        from mecanum_nav_rl.runtime_simulation.local_training_ingress import lifecycle_identity, stamp_ns
        token = self.lifecycle.snapshot.active_transition_identity
        if token is None or self.issuance is not None:
            raise ValueError('missing pending B1 step or duplicate issuance')
        expected = policy_transition_identity(identity=lifecycle_identity(envelope), session_id=self.ingress.identity.session_id,
            source_instance_id=envelope.source_instance_id, source_sequence=envelope.sequence, step_index=envelope.sequence)
        if (expected != token or envelope.source != envelope.SOURCE_POLICY
                or envelope.source_instance_id != self.ingress.policy_source_id or envelope.header.frame_id != 'base_link'
                or type(action_barrier_ns) is not int
                or not stamp_ns(self.ingress.lifecycle.barrier_stamp) < action_barrier_ns <= stamp_ns(envelope.header.stamp)
                or stamp_ns(envelope.header.stamp) > self.ingress.ros_now()
                or self.ingress.pending_ack is None
                or stamp_ns(self.ingress.pending_ack.request.action_barrier_stamp) != action_barrier_ns
                or self.ingress.pending_ack.request.pending_transition_id != token.transition_id):
            raise ValueError('actual issuance does not match bound B1 step/barrier')
        self.issuance = PolicyActionIssuance(envelope.source_instance_id, envelope.sequence,
            expected.identity, expected.step_index, expected.transition_id)
        self.action_barrier_ns = action_barrier_ns
        self.emit('policy_adapter_issued', {'step_index': expected.step_index, 'transition_id': expected.transition_id,
            'sequence': envelope.sequence, 'source_instance_id': envelope.source_instance_id,
            'identity': [expected.identity.episode_generation, expected.identity.reset_epoch, expected.identity.runtime_generation],
            'steady_ns': self.ingress.now(), 'envelope_cdr_hex': serialize_message(envelope).hex()})

    def _observe_contact(self, cutoff_ns):
        from mecanum_nav_rl_interfaces.msg import SimulationContactState
        from mecanum_nav_rl.simulation.contact_latch import ContactFact
        pairs = self.ingress.physics_pairs
        if not pairs:
            return
        # B1's exact scan/backend join identifies the cutoff iteration. Walk
        # only the contiguous, previously unobserved iterations up to that
        # point; scanning the full retained physics window on every commit
        # made contact continuity work grow with soak duration.
        cutoff_pairs = self.ingress.physics_pairs_at(cutoff_ns)
        if len(cutoff_pairs) != 1:
            raise ValueError('contact cutoff has no unique joined physics pair')
        target_iteration = cutoff_pairs[0].iteration
        if target_iteration <= self.last_contact_iteration:
            return
        first_iteration = (self.last_contact_iteration + 1
                           if self.last_contact_iteration else pairs[0].iteration)
        for iteration in range(first_iteration, target_iteration + 1):
            pair = self.ingress.physics_pair_for_iteration(iteration)
            if pair is None:
                raise ValueError('contact coverage history has a physics gap')
            status = deserialize_message(pair.backend_bytes, SimulationContactState)
            healthy = (status.contact_source_healthy and status.coverage_complete
                and status.required_collision_mask != 0
                and status.required_collision_mask == status.observed_collision_mask)
            fact = ContactFact(self.binding.lifecycle_identity,
                f'{status.backend_instance_id}:{status.status_sequence}', status.status_sequence,
                status.contact_active, healthy)
            result = self.contact.observe(fact)
            self.last_contact_iteration = iteration
            if not result.accepted:
                raise ValueError('contact source continuity invalid: ' + str(result.reason))

    def _goal_sample(self, facts, selection, reference, odometry, twist, *,
                     safety_state=None, safety_received_ns=None):
        from mecanum_nav_rl.tasks.local_training_goal import LocalTrainingHealth, OracleGoalSample
        from mecanum_nav_rl.runtime_simulation.local_training_ingress import stamp_ns, lifecycle_identity
        from mecanum_nav_rl.simulation.local_training_io import validate_dual_clock_freshness
        source, status, life = self.ingress, facts['status'], self.ingress.lifecycle
        if safety_state is None or safety_received_ns is None:
            identity = facts['identity']
            candidates = [item for item in source.safety_states
                if item[0] <= facts['cutoff'] and item[1] <= facts['steady_now']
                and item[2].reset_epoch == identity.reset_epoch
                and item[2].runtime_generation == identity.runtime_generation]
            if not candidates:
                raise ValueError('no actual Safety state at or before goal cutoff')
            _safety_stamp, safety_received_ns, safety_state = max(
                candidates, key=lambda item: (item[0], item[1]))
        safety = safety_state
        if safety is None:
            raise ValueError('actual Safety state/endpoint is missing')
        max_safety_age_ns = source.profile['policy_ttl_ms'] * 1_000_000
        try:
            validate_dual_clock_freshness(source_ros_ns=stamp_ns(safety.header.stamp),
                now_ros_ns=facts['ros_now'], receive_steady_ns=safety_received_ns,
                now_steady_ns=facts['steady_now'], max_age_ns=max_safety_age_ns)
        except ValueError as error:
            if str(error) == 'input exceeds ROS or local steady receive age':
                raise B1SnapshotPending('goal-cutoff Safety state receive age expired',
                    diagnostic={'safety_stamp_ns':stamp_ns(safety.header.stamp),
                        'safety_received_steady_ns':safety_received_ns,
                        'evaluation_ros_ns':facts['ros_now'],
                        'evaluation_steady_ns':facts['steady_now'],
                        'max_age_ns':max_safety_age_ns}) from error
            raise
        identity = facts['identity']
        key = (identity.episode_generation, identity.reset_epoch, identity.runtime_generation)
        selected = selection.receipt
        receipt_key = (selected.lifecycle.episode_generation, selected.lifecycle.reset_epoch, selected.lifecycle.runtime_generation)
        artifact = self.artifact_result.artifact
        goal, pose, velocity = artifact.task_definition.goal, facts['oracle'].pose.pose, facts['oracle'].twist.twist
        clock_ok = facts['cutoff'] <= facts['ros_now'] and not status.paused and not (status.fault_flags & status.FAULT_CLOCK)
        safety_context = (safety.reset_epoch == identity.reset_epoch and safety.runtime_generation == identity.runtime_generation)
        safety_ready = (safety_context and safety.state in (safety.STATE_NORMAL, safety.STATE_LIMITED, safety.STATE_STOPPED)
                        and safety.fault_bits == 0)
        healthy_contact = (self.contact.state.source_healthy is True and status.contact_source_healthy
            and status.coverage_complete and status.required_collision_mask == status.observed_collision_mask)
        values = dict(simulator_valid=(status.backend_instance_id == source.identity.backend_instance_id
                             and not status.paused and status.fault_flags == 0),
            clock_valid=clock_ok,
            reset_complete=(self.lifecycle.snapshot.reset_commit_facts is not None and source.observation0_ack is not None),
            scenario_identity_valid=(artifact.identity.scenario_content_sha256 == self.binding.scenario_content_sha256),
            world_identity_valid=(status.header.frame_id == artifact.identity.gazebo_world_name),
            session_identity_valid=(status.session_id == source.identity.session_id and selected.session_id == source.identity.session_id),
            lifecycle_valid=(lifecycle_identity(life) == identity),
            barrier_valid=(life.barrier_state == life.BARRIER_READY and stamp_ns(life.barrier_stamp) < facts['cutoff']),
            safety_ready=safety_ready, safety_fault=(safety.state == safety.STATE_FAULT or safety.fault_bits != 0),
            estop_active=safety.estop_active,
            reset_pending=self.lifecycle.snapshot.reset_in_progress,
            scan_valid=(facts['scan'].header.frame_id == 'lidar_frame'),
            noisy_odometry_valid=(odometry.snapshot.measurement is not None and odometry.snapshot.status.value == 'valid'),
            reference_valid=reference.ready, measured_twist_valid=twist.ready,
            oracle_pose_valid=(facts['oracle'].header.frame_id == 'world'),
            oracle_twist_valid=(facts['oracle'].child_frame_id == 'base_link'),
            contact_source_healthy=healthy_contact,
            receipt_valid=selected.admission_valid,
            context_matches=(selected.lifecycle == identity and self.binding.lifecycle_identity == identity
                and selected.ingress_config_hash == source.identity.config_hash and status.config_hash == source.identity.config_hash),
            scenario_session_binding=self.binding, task_id=self.task_id, session_id=source.identity.session_id,
            lifecycle_key=key, goal_id=self.goal_id, goal_x_m=goal.x_m, goal_y_m=goal.y_m,
            receipt_session_id=selected.session_id, receipt_lifecycle_key=receipt_key,
            oracle_timestamp_ns=facts['cutoff'], oracle_twist_timestamp_ns=facts['cutoff'],
            scan_timestamp_ns=facts['cutoff'], noisy_odometry_timestamp_ns=odometry.snapshot.timestamp_ns,
            reference_timestamp_ns=reference.timestamp_ns, measured_twist_timestamp_ns=twist.timestamp_ns,
            lifecycle_timestamp_ns=stamp_ns(life.header.stamp), receipt_timestamp_ns=selected.publish_stamp_ns,
            cutoff_ros_ns=facts['cutoff'], evaluation_ros_now_ns=facts['ros_now'],
            oracle_received_steady_ns=facts['pair'].oracle_received_steady_ns,
            oracle_twist_received_steady_ns=facts['pair'].oracle_received_steady_ns,
            scan_received_steady_ns=facts['scan_record'].received_steady_ns,
            noisy_odometry_received_steady_ns=odometry.received_steady_ns,
            lifecycle_received_steady_ns=source.lifecycle_received_ns,
            receipt_received_steady_ns=selected.received_steady_ns,
            evaluation_steady_now_ns=facts['steady_now'])
        for name, stamp, received in (
                ('scan', facts['cutoff'], facts['scan_record'].received_steady_ns),
                ('noisy_odom', odometry.snapshot.timestamp_ns, odometry.received_steady_ns),
                ('oracle', facts['cutoff'], facts['pair'].oracle_received_steady_ns),
                ('oracle_twist', facts['cutoff'], facts['pair'].oracle_received_steady_ns),
                ('lifecycle', stamp_ns(life.header.stamp), source.lifecycle_received_ns),
                ('receipt', selected.publish_stamp_ns, selected.received_steady_ns)):
            values[name + '_ros_age_ns'] = facts['ros_now'] - stamp
            values[name + '_steady_age_ns'] = facts['steady_now'] - received
        health = LocalTrainingHealth(**values)
        if not health.healthy():
            raise ValueError('actual LOCAL_TRAINING source health is incomplete/invalid')
        return OracleGoalSample(facts['cutoff'], facts['pair'].oracle_received_steady_ns,
            key, self.binding, self.task_id, source.identity.session_id, self.goal_id,
            goal.x_m, goal.y_m, pose.position.x, pose.position.y,
            velocity.linear.x, velocity.linear.y, velocity.angular.z, health)

    def _goal_settle_sample_for_exact_cutoff(self, facts, receipt, safety_state,
                                             safety_received_ns):
        """Create goal evidence from one exact scan/noisy/oracle/native cutoff."""
        from mecanum_nav_rl.config.models import MotionLimitsConfig, ObservationConfig
        from mecanum_nav_rl.observations.local_training_reference import (
            LocalTrainingGoal, NoisyOdometryContext, build_local_training_reference,
        )
        from mecanum_nav_rl.observations.measured_twist import MeasuredTwistFeatureExtractor
        from types import SimpleNamespace
        identity, sample = facts['identity'], facts['noisy']
        odometry = NoisyOdometryContext(sample.output.snapshot, identity,
            self.binding.coordinate_reference_id, self.binding.scenario_id,
            sample.received_steady_ns)
        goal = self.artifact_result.artifact.task_definition.goal
        reference = build_local_training_reference(
            LocalTrainingGoal(goal.x_m, goal.y_m,
                self.binding.coordinate_reference_id, self.binding.scenario_id),
            odometry, evaluation_ros_now_ns=facts['ros_now'],
            evaluation_steady_now_ns=facts['steady_now'],
            scan_timestamp_ns=facts['cutoff'], scan_lifecycle=identity,
            scan_scenario_identity=self.binding.scenario_id)
        if not reference.ready:
            raise ValueError('goal settle noisy reference is not ready: ' + str(reference.reason))
        twist = MeasuredTwistFeatureExtractor(
            ObservationConfig(), MotionLimitsConfig(max_vx_mps=self.scales[0],
                max_vy_mps=self.scales[1], max_wz_radps=self.scales[2]),
        ).extract(sample.output.snapshot)
        if twist.features is None:
            raise ValueError('goal settle measured twist is not ready')
        return self._goal_sample(facts, SimpleNamespace(receipt=receipt),
            reference, odometry, twist, safety_state=safety_state,
            safety_received_ns=safety_received_ns)

    def _goal_settle_zero_receipt_candidate(self, cutoff_ns, identity):
        """Return retained native proof for the newest zero receipt before cutoff."""
        from mecanum_nav_rl.core.issued_command_cutoff import ReceiptSource
        from mecanum_nav_rl.runtime_simulation.local_training_ingress import (
            lifecycle_identity, stamp_ns,
        )
        from mecanum_nav_rl_interfaces.msg import SimulationContactState

        source = self.ingress
        max_age_ns = source.profile['b1_receipt_max_age_ms'] * 1_000_000
        with source.lock:
            receipts = tuple(source.receipts)
            receipt_views = dict(source._receipt_views)
            applications = dict(source._application_bytes)
            application_received = dict(source._application_received_ns)

        # The selected historical zero remains valid only if no later
        # nonzero final command was published by this lifecycle before the
        # cutoff. Compute that watermark once: checking the whole receipt
        # deque from inside each eligible zero candidate made this scan
        # quadratic as the bounded stream filled during soak.
        latest_nonzero_key = max((
            (item.publish_stamp_ns, item.final_publish_sequence)
            for item in receipts
            if item.lifecycle == identity
            and item.final_publisher_instance_id == source.final_publisher_id
            and item.publish_stamp_ns <= cutoff_ns
            and any(item.final_command)
        ), default=None)
        eligible = []
        for receipt in receipts:
            if (receipt.lifecycle != identity
                    or receipt.final_publisher_instance_id != source.final_publisher_id
                    or receipt.session_id != source.identity.session_id
                    or receipt.ingress_config_hash != source.identity.config_hash
                    or receipt.frame_id != 'base_link'
                    or receipt.source not in (ReceiptSource.POLICY, ReceiptSource.SAFE_STOP)
                    or not receipt.admission_valid
                    or receipt.publish_stamp_ns > cutoff_ns
                    or cutoff_ns - receipt.publish_stamp_ns > max_age_ns
                    or receipt.final_command != (0.0, 0.0, 0.0)
                    or receipt_views.get(receipt.final_publish_sequence) != receipt):
                continue
            raw = applications.get(receipt.final_publish_sequence)
            received = application_received.get(receipt.final_publish_sequence)
            if raw is None or type(received) is not int:
                continue
            decoded = getattr(self, '_goal_application_decode_cache', None)
            sequence = receipt.final_publish_sequence
            if decoded is None:
                applied = deserialize_message(raw, SimulationContactState)
            else:
                applied = decoded.get(sequence)
                if applied is None:
                    applied = deserialize_message(raw, SimulationContactState)
                    decoded[sequence] = applied
            applied_stamp = stamp_ns(applied.applied_sim_stamp)
            if (not applied.applied_receipt_valid or applied.local_zero_override
                    or applied.paused or applied.fault_flags != 0
                    or (applied.actuator_inhibited
                        and receipt.source is not ReceiptSource.SAFE_STOP)
                    or lifecycle_identity(applied) != identity
                    or applied.session_id != source.identity.session_id
                    or applied.config_hash != source.identity.config_hash
                    or applied.backend_instance_id != source.identity.backend_instance_id
                    or applied.applied_final_publisher_instance_id != source.final_publisher_id
                    or applied.applied_final_publish_sequence != receipt.final_publish_sequence
                    or applied.applied_physics_iteration == 0
                    or applied.applied_physics_iteration != applied.physics_iteration
                    or applied_stamp != stamp_ns(applied.header.stamp)
                    or not receipt.publish_stamp_ns <= applied_stamp <= cutoff_ns):
                continue
            eligible.append((applied_stamp, receipt.final_publish_sequence,
                             receipt, received))
        if not eligible:
            return None
        applied_stamp, _sequence, selected, received = max(eligible)
        if (latest_nonzero_key is not None
                and (selected.publish_stamp_ns, selected.final_publish_sequence)
                    < latest_nonzero_key):
            return None
        return selected, applied_stamp, received

    def _goal_settle_zero_receipt_at_cutoff(self, facts, candidate):
        """Validate receipt freshness and the contemporaneous native zero fact."""
        from mecanum_nav_rl.runtime_simulation.local_training_ingress import (
            lifecycle_identity, stamp_ns,
        )

        if candidate is None:
            return None
        receipt, applied_stamp, application_received_ns = candidate
        source, state = self.ingress, facts['status']
        max_age_ns = source.profile['b1_receipt_max_age_ms'] * 1_000_000
        if (state.paused or state.fault_flags != 0
                or lifecycle_identity(state) != facts['identity']
                or state.session_id != source.identity.session_id
                or state.config_hash != source.identity.config_hash
                or state.backend_instance_id != source.identity.backend_instance_id
                or receipt.received_steady_ns > facts['steady_now']
                or facts['steady_now'] - receipt.received_steady_ns > max_age_ns
                or application_received_ns > facts['steady_now']
                or facts['steady_now'] - application_received_ns > max_age_ns
                or stamp_ns(state.header.stamp) != facts['cutoff']):
            return None
        if state.local_zero_override:
            if (not state.actuator_inhibited or state.applied_receipt_valid
                    or any((state.applied_final_publisher_instance_id,
                            state.applied_final_publish_sequence,
                            state.applied_physics_iteration,
                            stamp_ns(state.applied_sim_stamp)))):
                return None
        elif state.applied_receipt_valid:
            if (state.applied_final_publisher_instance_id != source.final_publisher_id
                    or state.applied_final_publish_sequence != receipt.final_publish_sequence
                    or stamp_ns(state.applied_sim_stamp) != facts['cutoff']):
                return None
        elif any((state.applied_final_publisher_instance_id,
                  state.applied_final_publish_sequence,
                  state.applied_physics_iteration,
                  stamp_ns(state.applied_sim_stamp))):
            # An invalid one-tick application record must not carry partial proof.
            return None
        # BackendState publishes application proof only on the physics update
        # that consumes a receipt, then clears those fields on the next update.
        # The retained receipt-keyed application ledger above proves that this
        # zero command really was applied. _goal_settle_zero_receipt_candidate
        # also rejects any later nonzero receipt; together with the bounded
        # receipt/application ages this is the current held zero command at
        # this exact, independently sourced backend cutoff. Requiring the
        # one-tick proof fields to repeat at every scan cutoff incorrectly
        # dropped otherwise valid 10 Hz samples between receipt applications.
        return receipt, {
            'application_stamp_ns': applied_stamp,
            'application_received_steady_ns': application_received_ns,
            'application_proof': ('current_tick' if state.applied_receipt_valid
                                  else 'retained_applied_zero_no_later_nonzero'),
            'native_zero_override': bool(state.local_zero_override),
            'native_actuator_inhibited': bool(state.actuator_inhibited),
        }

    def _goal_settle_sample_sequence(self, cutoff_ns, final_facts, final_selection,
                                     final_sample, prior_state, health_continuous):
        """Collect only retained actual scan-aligned samples in this B1 window.

        The terminal B1 sample remains the exact transaction cutoff. Earlier
        samples are accepted only when scan, noisy odometry, oracle, native
        application, Safety state and receipt all bind the same lifecycle and
        cutoff. Unavailable candidates are omitted; the evaluator resets
        continuity only when the gap between actual accepted samples exceeds
        the locked 250 ms limit.
        """
        source = self.ingress
        reset_prior = not health_continuous
        samples = []
        # Application payloads are immutable per receipt. Reuse their decode
        # across historical scan cutoffs in this commit, while re-running each
        # cutoff's freshness and identity validation independently.
        self._goal_application_decode_cache = {}
        if health_continuous:
            if prior_state is not None and prior_state.last_ros_ns is not None:
                lower_ns = prior_state.last_ros_ns
            else:
                reset_facts = self.lifecycle.snapshot.reset_commit_facts
                lower_ns = reset_facts.observation_provenance.observation_timestamp_ns
            candidate_stamps = sorted(stamp for stamp in source.scans
                                      if lower_ns < stamp < cutoff_ns)
            for sample_cutoff in candidate_stamps:
                scan = source.scans.get(sample_cutoff)
                noisy = source.noisy_samples.get(sample_cutoff)
                pairs = source.physics_pairs_at(sample_cutoff)
                if scan is None or noisy is None or len(pairs) != 1:
                    self.emit('GOAL_SETTLE_SAMPLE_GAP', {
                        'cutoff_ns': sample_cutoff,
                        'reason': 'exact scan/noisy/oracle/backend sample is unavailable',
                        'steady_ns': source.now()})
                    continue
                pair = pairs[0]
                candidate = self._goal_settle_zero_receipt_candidate(
                    sample_cutoff, self.binding.lifecycle_identity)
                safety_candidates = [item for item in source.safety_states
                    if item[0] <= sample_cutoff and item[1] <= source.now()
                    and item[2].reset_epoch == self.binding.lifecycle_identity.reset_epoch
                    and item[2].runtime_generation
                    == self.binding.lifecycle_identity.runtime_generation]
                if candidate is None or not safety_candidates:
                    self.emit('GOAL_SETTLE_SAMPLE_GAP', {
                        'cutoff_ns': sample_cutoff,
                        'reason': ('fresh zero receipt/native application unavailable'
                                   if candidate is None
                                   else 'no actual Safety state at or before cutoff'),
                        'steady_ns': source.now()})
                    continue
                _safety_stamp, safety_received_ns, _safety_state = max(
                    safety_candidates, key=lambda item: (item[0], item[1]))
                receipt = candidate[0]
                # A B1 step can finish after newer physics pairs have arrived.
                # Evaluate this retained measurement at the actual monotonic
                # instant when its last required source arrived, rather than
                # at the later B1 decision time. This preserves real receive-
                # age checks without making a fresh 100 ms sample stale while
                # waiting for its adjacent receipt. ROS freshness still uses
                # the current ROS clock, and _joined checks both clocks.
                decision_steady_ns = source.now()
                sample_receive_times = (
                    scan.received_steady_ns,
                    noisy.received_steady_ns,
                    pair.oracle_received_steady_ns,
                    pair.backend_received_steady_ns,
                    source.lifecycle_received_ns,
                    receipt.received_steady_ns,
                    candidate[2],
                    safety_received_ns,
                )
                if (any(type(value) is not int or value < 0
                        or value > decision_steady_ns for value in sample_receive_times)):
                    self.emit('GOAL_SETTLE_SAMPLE_GAP', {
                        'cutoff_ns': sample_cutoff,
                        'reason': 'sample source receive timestamp is incomplete or future',
                        'steady_ns': decision_steady_ns})
                    continue
                sample_collection_steady_ns = max(sample_receive_times)
                try:
                    evaluation_ros_ns = source.ros_time_at_receive(
                        sample_collection_steady_ns)
                except (AttributeError, KeyError, ValueError) as error:
                    self.emit('GOAL_SETTLE_SAMPLE_GAP', {
                        'cutoff_ns': sample_cutoff,
                        'reason': 'paired ROS clock is unavailable: ' + str(error),
                        'steady_ns': decision_steady_ns})
                    continue
                if type(evaluation_ros_ns) is not int or evaluation_ros_ns < sample_cutoff:
                    self.emit('GOAL_SETTLE_SAMPLE_GAP', {
                        'cutoff_ns': sample_cutoff,
                        'reason': 'paired ROS clock precedes the exact sample cutoff',
                        'steady_ns': decision_steady_ns})
                    continue
                evaluation_steady_ns = sample_collection_steady_ns
                try:
                    facts = self._joined(sample_cutoff,
                        evaluation_ros_now_ns=evaluation_ros_ns,
                        evaluation_steady_now_ns=evaluation_steady_ns)
                except B1SnapshotPending as error:
                    gap_facts = {'cutoff_ns': sample_cutoff, 'reason': str(error),
                                 'steady_ns': source.now()}
                    if str(error) == 'joined backend state receive age expired':
                        gap_facts.update(
                            evaluation_steady_ns=evaluation_steady_ns,
                            backend_received_steady_ns=pair.backend_received_steady_ns,
                            backend_receive_age_ns=(evaluation_steady_ns
                                - pair.backend_received_steady_ns),
                            backend_receive_age_limit_ns=(
                                source.profile['backend_status_receive_age_ms']
                                * 1_000_000),
                            sample_source_receive_ns={
                                'scan': scan.received_steady_ns,
                                'noisy_odometry': noisy.received_steady_ns,
                                'oracle': pair.oracle_received_steady_ns,
                                'backend': pair.backend_received_steady_ns,
                                'lifecycle': source.lifecycle_received_ns,
                                'receipt': receipt.received_steady_ns,
                                'application': candidate[2],
                                'safety': safety_received_ns,
                            })
                    self.emit('GOAL_SETTLE_SAMPLE_GAP', gap_facts)
                    continue
                selected = self._goal_settle_zero_receipt_at_cutoff(facts, candidate)
                if selected is None:
                    self.emit('GOAL_SETTLE_SAMPLE_GAP', {
                        'cutoff_ns': sample_cutoff,
                        'reason': 'fresh zero receipt/native zero state is unavailable',
                        'steady_ns': source.now()})
                    continue
                receipt, zero_evidence = selected
                safety_candidates = [item for item in source.safety_states
                    if item[0] <= sample_cutoff and item[1] <= facts['steady_now']
                    and item[2].reset_epoch == facts['identity'].reset_epoch
                    and item[2].runtime_generation == facts['identity'].runtime_generation]
                if not safety_candidates:
                    self.emit('GOAL_SETTLE_SAMPLE_GAP', {
                        'cutoff_ns': sample_cutoff,
                        'reason': 'no actual Safety state at or before cutoff',
                        'steady_ns': source.now()})
                    continue
                _safety_stamp, safety_received_ns, safety_state = max(
                    safety_candidates, key=lambda item: (item[0], item[1]))
                self.emit('GOAL_SETTLE_ZERO_RECEIPT_SELECTED', {
                    'cutoff_ns': sample_cutoff,
                    'receipt_key': receipt.receipt_key,
                    'receipt_publish_stamp_ns': receipt.publish_stamp_ns,
                    'receipt_received_steady_ns': receipt.received_steady_ns,
                    'sample_collection_steady_ns': sample_collection_steady_ns,
                    'sample_collection_ros_ns': evaluation_ros_ns,
                    'sample_decision_steady_ns': decision_steady_ns,
                    **zero_evidence,
                })
                try:
                    sample = self._goal_settle_sample_for_exact_cutoff(
                        facts, receipt, safety_state, safety_received_ns)
                except (TypeError, ValueError) as error:
                    self.emit('GOAL_SETTLE_SAMPLE_GAP', {
                        'cutoff_ns': sample_cutoff, 'reason': str(error),
                        'steady_ns': source.now()})
                    continue
                samples.append(sample)
        samples.append(final_sample)
        self._goal_application_decode_cache = None
        if any(left.timestamp_ns >= right.timestamp_ns
               for left, right in zip(samples, samples[1:])):
            raise ValueError('goal settle samples are not strictly ordered')
        self.emit('GOAL_SETTLE_SAMPLE_WINDOW', {
            'cutoff_ns': cutoff_ns,
            'decision_steady_ns': source.now(),
            'sample_timestamps_ns': [item.timestamp_ns for item in samples],
            'sample_facts': [{
                'timestamp_ns': item.timestamp_ns,
                'received_steady_ns': item.received_steady_ns,
                'pose_xy_m': [item.pose_x_m, item.pose_y_m],
                'body_twist': [item.body_vx_mps, item.body_vy_mps,
                               item.body_wz_radps],
                'identity': list(item.lifecycle_key),
                'receipt_timestamp_ns': item.health.receipt_timestamp_ns,
                'receipt_received_steady_ns': item.health.receipt_received_steady_ns,
                'evaluation_ros_now_ns': item.health.evaluation_ros_now_ns,
                'evaluation_steady_now_ns': item.health.evaluation_steady_now_ns,
                'scan_timestamp_ns': item.health.scan_timestamp_ns,
                'noisy_odometry_timestamp_ns': item.health.noisy_odometry_timestamp_ns,
                'scan_steady_age_ns': item.health.scan_steady_age_ns,
                'noisy_odometry_steady_age_ns': item.health.noisy_odom_steady_age_ns,
                'oracle_steady_age_ns': item.health.oracle_steady_age_ns,
                'receipt_steady_age_ns': item.health.receipt_steady_age_ns,
                'healthy': item.health.healthy(),
            } for item in samples],
            'sample_count': len(samples), 'reset_prior_state': reset_prior,
            'final_receipt_key': final_selection.receipt.receipt_key,
            'steady_ns': source.now()})
        return tuple(samples), reset_prior

    def commit_step(self, cutoff_ns):
        """Join one immutable ingress view, then let callbacks run during B1 computation."""
        live_ingress = self.ingress
        commit_ingress = live_ingress.snapshot_for_b1_commit()
        self.ingress = commit_ingress
        try:
            return self._commit_step_from_snapshot(cutoff_ns)
        finally:
            self.ingress = live_ingress

    def _commit_step_from_snapshot(self, cutoff_ns):
        import time
        import numpy as np
        from mecanum_nav_rl.core.episode_lifecycle import CommandReceiptSnapshot, StepCommitCandidate, EpisodeLifecycleState
        from mecanum_nav_rl.core.issued_command_cutoff import ReceiptSource
        from mecanum_nav_rl.core.rl_transition import RLTransitionContext
        from mecanum_nav_rl.observations.previous_command import PreviousNormalizedCommand
        from mecanum_nav_rl.tasks.local_training_goal import (
            GoalSettleState, evaluate_local_training_goal_sequence,
        )
        from mecanum_nav_rl.termination.manager import EpisodeTaskSample, TerminationInput, TerminationManager, TerminationReason
        from mecanum_nav_rl.rewards.manager import RewardManager, TransitionRewardInput
        phase_started_ns = time.perf_counter_ns()
        phase_timings = {}
        with self.ingress.lock:
            snapshot = self.lifecycle.snapshot
            token = snapshot.active_transition_identity
            if token is None or self.issuance is None or self.action_barrier_ns is None:
                raise ValueError('step has no actual issuance or pending B1 identity')
            phase_started_ns = time.perf_counter_ns()
            facts = self._joined(cutoff_ns)
            phase_timings['joined_snapshot_ns'] = time.perf_counter_ns() - phase_started_ns
            phase_started_ns = time.perf_counter_ns()
            selection = self._selection(facts, reset=False)
            self._prove_application(selection.receipt, cutoff_ns)
            applied_policy = self._applied_policy_receipt_at_cutoff(
                token, cutoff_ns)
            if applied_policy is None:
                raise B1SnapshotPending('issued POLICY has no native application before cutoff')
            phase_timings['receipt_and_application_ns'] = time.perf_counter_ns() - phase_started_ns
            phase_started_ns = time.perf_counter_ns()
            self._observe_contact(cutoff_ns)
            provenance, fact = self._goal_fact(facts, token)
            phase_timings['task_and_contact_ns'] = time.perf_counter_ns() - phase_started_ns
            phase_started_ns = time.perf_counter_ns()
            inputs, observation, reference, odometry, twist, clearance = self._observation(facts, selection)
            goal_sample = self._goal_sample(facts, selection, reference, odometry, twist)
            old = snapshot.goal_settle_state
            continuous = (snapshot.task_health_epoch == snapshot.committed_task_health_epoch
                          and self.contact.state.health_epoch == snapshot.committed_contact_health_epoch)
            goal_samples, reset_goal_state = self._goal_settle_sample_sequence(
                cutoff_ns, facts, selection, goal_sample, old, continuous)
            settle_state = GoalSettleState() if old is None or not continuous else GoalSettleState(
                goal_sample.lifecycle_key, old.settled_since_ros_ns, old.last_ros_ns, old.success,
                self.binding, old.task_id, old.session_id, old.goal_id, old.goal_xy_m)
            goal = self.artifact_result.artifact.task_definition.goal
            if reset_goal_state:
                settle_state = GoalSettleState()
            goal_result = evaluate_local_training_goal_sequence(goal_samples, settle_state,
                expected_scenario_session_binding=self.binding, expected_task_id=self.task_id,
                expected_session_id=self.ingress.identity.session_id, expected_goal_id=self.goal_id,
                expected_goal_xy_m=(goal.x_m, goal.y_m))
            if not goal_result.healthy:
                raise ValueError('goal settle source health rejected: ' + str(goal_result.reason))
            phase_timings['observation_and_goal_window_ns'] = time.perf_counter_ns() - phase_started_ns
            phase_started_ns = time.perf_counter_ns()
            history = tuple(EpisodeTaskSample(sample.ros_time_ns, sample.x_m, sample.y_m,
                sample.true_goal_distance_m, sample.required_health_valid) for sample in snapshot.task_history
                if (continuous and sample.lifecycle == token.identity and sample.task_id == self.task_id
                    and sample.session_id == self.ingress.identity.session_id and sample.goal_id == self.goal_id
                    and sample.goal_xy_m == (goal.x_m, goal.y_m)))
            contact = self.contact.state
            termination = TerminationManager().evaluate(TerminationInput(
                cutoff_ns - snapshot.reset_commit_facts.observation_provenance.observation_timestamp_ns,
                EpisodeTaskSample(cutoff_ns, goal_sample.pose_x_m, goal_sample.pose_y_m,
                    goal_result.distance_m, goal_result.healthy), history,
                contact.contact_active or contact.collision_pulse_pending, goal_result.success))
            normalized = tuple(float(value) for value in np.asarray(selection.normalized_command, dtype=np.float32))
            candidate = StepCommitCandidate(token, provenance, fact,
                CommandReceiptSnapshot(token, selection.receipt.receipt_key, PreviousNormalizedCommand(*normalized)),
                EpisodeLifecycleState.TERMINATED if termination.terminated else
                EpisodeLifecycleState.TRUNCATED if termination.truncated else EpisodeLifecycleState.RUNNING)
            baseline, previous = snapshot.reward_baseline, snapshot.previous_issued_command
            reward = RewardManager().compute(TransitionRewardInput(baseline.previous_goal_distance_m,
                fact.fact.goal_distance_m, clearance, (cutoff_ns - baseline.previous_committed_sim_time_ns) / 1e9,
                normalized, tuple(float(value) for value in np.asarray((previous.vx, previous.vy, previous.wz), dtype=np.float32)),
                goal=termination.reason is TerminationReason.GOAL,
                collision=termination.reason is TerminationReason.COLLISION,
                stuck=termination.reason is TerminationReason.STUCK))
            context = RLTransitionContext(token, candidate, observation, reward, termination,
                (('step_index', token.step_index),), selection.receipt.receipt_key, selection, normalized,
                token.transition_id, self.contact, self.issuance, applied_policy[0], clearance, provenance,
                inputs, reference, odometry, twist, goal_sample, self.task_id, self.ingress.identity.session_id,
                self.goal_id, (goal.x_m, goal.y_m), None,
                goal_settle_samples=goal_samples,
                goal_settle_reset_before=reset_goal_state)
            application = applied_policy[1]
            if token.transition_id not in self._application_logged:
                self._application_logged.add(token.transition_id)
                self.emit('B1_POLICY_APPLICATION_BOUND', {'step_index': token.step_index, 'transition_id': token.transition_id,
                    'publisher_instance_id': application.applied_final_publisher_instance_id,
                    'publish_sequence': application.applied_final_publish_sequence,
                    'iteration': application.applied_physics_iteration,
                    'stamp_ns': application.applied_sim_stamp.sec * 10**9 + application.applied_sim_stamp.nanosec,
                    'steady_ns': self.ingress.now()})
            result = self.committer.commit(context)
            if not result.committed:
                raise ValueError('B1 transition commit rejected: ' + str(result.reason))
            phase_timings['lifecycle_commit_ns'] = time.perf_counter_ns() - phase_started_ns
            total_phase_ns = sum(phase_timings.values())
            if total_phase_ns >= 10_000_000:
                self.ingress.emit('B1_COMMIT_PHASE_TIMING', {
                    'step_index': token.step_index,
                    'transition_id': token.transition_id,
                    'cutoff_ns': cutoff_ns,
                    'total_phase_ns': total_phase_ns,
                    'phase_ns': phase_timings,
                    'scan_buffer_count': len(self.ingress.scans),
                    'noisy_buffer_count': len(self.ingress.noisy_samples),
                    'physics_pair_buffer_count': len(self.ingress.physics_pairs),
                    'receipt_buffer_count': len(self.ingress.receipts),
                    'safety_state_buffer_count': len(self.ingress.safety_states),
                    'steady_ns': self.ingress.now(),
                })
            self.emit('b1_transition_committed', {'step_index': token.step_index,
                'transition_id': token.transition_id, 'receipt_key': selection.receipt.receipt_key,
                'cutoff_ns': cutoff_ns, 'reward': result.transition.reward.total,
                'terminated': result.transition.termination.terminated, 'truncated': result.transition.termination.truncated,
                'steady_ns': self.ingress.now()})
            return result.transition
