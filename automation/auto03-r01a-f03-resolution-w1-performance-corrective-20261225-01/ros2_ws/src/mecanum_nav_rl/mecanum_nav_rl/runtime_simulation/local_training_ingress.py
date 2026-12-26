"""Ingress B2.3: GT chỉ ở oracle/emulator; POLICY nhận bản sao noisy.

Runner sở hữu node/executor và subscriptions. Adapter không tạo ROS context,
không publish /cmd_vel, không tự bind/rearm hoặc tạo application fact.
"""
from __future__ import annotations

from collections import OrderedDict, deque
from contextlib import contextmanager, nullcontext
import copy
import hashlib
import json
from dataclasses import dataclass
import math
import threading
import time

from rclpy.serialization import deserialize_message, serialize_message
# Nạp converter khi khởi tạo worker, trước cửa sổ watchdog của Safety tick đầu.
from rosidl_runtime_py.convert import message_to_ordereddict
from mecanum_nav_rl_interfaces.msg import LocalTrainingSafetyInput, SafetyLifecycleState, SimulationContactState, FinalIssuedCommandReceipt
from mecanum_nav_rl_interfaces.srv import LocalTrainingBackendControl as Control
from mecanum_nav_rl.core.lifecycle_types import EpisodeLifecycleIdentity, policy_transition_identity


from mecanum_nav_rl.core.issued_command_cutoff import IssuedCommandReceiptView, ReceiptSource
from mecanum_nav_rl.runtime_simulation.local_training_coordinator import BackendControlAck, BackendSessionIdentity
from mecanum_nav_rl.runtime_simulation.local_training_ports import GroundTruthPortSample, PolicySafeOdometryPort, SimulatedOdometryPort
from mecanum_nav_rl.simulation.simulated_odometry import SimulatedOdometryNoiseConfig, SimulatedOdometryStatus
from mecanum_nav_rl.simulation.local_training_io import validate_dual_clock_freshness


# Head FIFO chưa được nhận vì ingress đang bận.
RECEIPT_INGRESS_BUSY = object()


def _producer_span_start(owner):
    try:
        if owner is not None and getattr(owner._timing_local, 'current', None) is not None:
            return time.monotonic_ns(), time.thread_time_ns()
    except Exception:
        pass
    return None


def _producer_span_end(owner, started, name, **facts):
    if started is None:
        return
    try:
        owner.append_producer_timing({'kind':name, 'started_ns':started[0],
            'thread_cpu_started_ns':started[1], 'completed_ns':time.monotonic_ns(),
            'thread_cpu_completed_ns':time.thread_time_ns(), **facts})
    except Exception:
        pass

@dataclass(frozen=True)
class ReceivedNoisySample:
    """Không giữ message GT hoặc pose oracle trong dữ liệu POLICY."""
    output: PolicySafeOdometryPort
    received_steady_ns: int
    lifecycle: EpisodeLifecycleIdentity


@dataclass(frozen=True)
class ReceivedScan:
    stamp_ns: int
    received_steady_ns: int
    message_bytes: bytes


@dataclass(frozen=True)
class ResetScanView:
    """Ảnh scan cùng lifecycle/barrier tại một điểm commit."""
    lifecycle_identity: EpisodeLifecycleIdentity | None
    barrier_ns: int
    scan_reset_stamp_ns: int
    entries: tuple[tuple[int, ReceivedScan], ...]


RESET_SCAN_VIEW_TRANSITION = object()


@dataclass(frozen=True)
class OracleJoinFields:
    """Immutable PHYSICS_PAIR fields copied from the callback-owned message."""
    frame_id: str
    child_frame_id: str
    stamp_ns: int
    body_twist: tuple[float, float, float]


@dataclass(frozen=True)
class TrustedPhysicsPair:
    """Chỉ dùng cho oracle/reset/contact, không thuộc observation POLICY."""
    stamp_ns: int
    iteration: int
    oracle_bytes: bytes
    backend_bytes: bytes
    oracle_received_steady_ns: int
    backend_received_steady_ns: int


def stamp_ns(value):
    if type(value.sec) is not int or value.sec < 0 or not 0 <= value.nanosec < 1_000_000_000:
        raise ValueError('invalid ROS source timestamp')
    return value.sec * 1_000_000_000 + value.nanosec


def lifecycle_identity(msg):
    return EpisodeLifecycleIdentity(msg.episode_generation, msg.reset_epoch, msg.runtime_generation)


def quaternion_rpy(q):
    values = (q.x, q.y, q.z, q.w)
    if not all(math.isfinite(v) for v in values) or abs(sum(v * v for v in values) - 1.) > 1e-5:
        raise ValueError('oracle quaternion is not normalized/finite')
    return (math.atan2(2 * (q.w * q.x + q.y * q.z), 1 - 2 * (q.x * q.x + q.y * q.y)),
            math.asin(max(-1., min(1., 2 * (q.w * q.y - q.z * q.x)))),
            math.atan2(2 * (q.w * q.z + q.x * q.y), 1 - 2 * (q.y * q.y + q.z * q.z)))


def safety_payload_bytes(msg):
    """Fingerprint đầy đủ giá trị SafetyState; CDR padding không thuộc payload."""
    from mecanum_nav_rl_interfaces.msg import SafetyState
    if not isinstance(msg,SafetyState):
        raise TypeError('SafetyState generated type required')
    return json.dumps(message_to_ordereddict(msg),sort_keys=True,separators=(',',':'),
        allow_nan=False).encode('utf-8')


class LocalTrainingIngress:
    CAPACITY = 64
    # The reset transaction may span 15 s while B1 advances contact coverage
    # only at its cutoff. Preserve every 100 Hz world pair across that window.
    PHYSICS_PAIR_CAPACITY = 4096

    def __init__(self, identity: BackendSessionIdentity, profile: dict, *, final_publisher_id: int,
                 policy_source_id: int, safe_stop_source_id: int, safety_publish, emit,
                 now_ns=time.monotonic_ns, now_ros_ns, lock_attribution=False):
        if not isinstance(identity, BackendSessionIdentity):
            raise TypeError('verified backend session identity required')
        if any(type(v) is not int or not 0 < v < 2**64 for v in
               (final_publisher_id, policy_source_id, safe_stop_source_id)):
            raise ValueError('publisher/source identity missing')
        if LocalTrainingSafetyInput.SCHEMA_VERSION != 2:
            raise ValueError('B23 ingress requires generated Safety schema 2')
        self.identity, self.profile = identity, copy.deepcopy(profile)
        self.final_publisher_id, self.policy_source_id, self.safe_stop_source_id = (
            final_publisher_id, policy_source_id, safe_stop_source_id)
        self.publish, self.emit, self.now, self.ros_now = safety_publish, emit, now_ns, now_ros_ns
        # State mutation and Safety publication use one serialization lock.
        # Keeping a second publication mutex created an ingress->publication
        # / publication->ingress lock cycle in runner helpers and callbacks.
        if lock_attribution:
            from mecanum_nav_rl.runtime_simulation.local_training_lock_probe import BoundedIngressLock
            self.lock = BoundedIngressLock()
        else:
            self.lock = threading.RLock()
        # Independent serialization is retained only for SafetyState producer
        # receipt vs its DDS callback; it is never acquired by admission or
        # revocation paths that already hold self.lock.
        self._safety_publication_lock = threading.Lock()
        # Pair local receive time with the ROS clock observed in that same
        # callback. Historical goal-settle samples can be evaluated at their
        # actual collection point without substituting the later B1 decision
        # clock. Keep this bounded like the source buffers.
        self._receive_ros_by_steady = OrderedDict()
        self.lifecycle = None
        self.lifecycle_received_ns = -1
        self.noise_port = SimulatedOdometryPort()
        self._noise_ready = False
        self.scan_reset_stamp_ns = -1
        self.noisy_samples = OrderedDict()
        self.scans = OrderedDict()
        self._reset_scan_view = ResetScanView(None, -1, -1, ())
        self._scan_view_poisoned = False
        self._oracles, self._states = OrderedDict(), OrderedDict()
        self.physics_pairs = deque(maxlen=self.PHYSICS_PAIR_CAPACITY)
        self._physics_retention_token = object()
        self._r01a_reset_pair_window_enabled = False
        self._r01a_reset_pair_window = None
        self.receipts = deque(maxlen=128)
        self.backend_state = None
        self.backend_received_ns = -1
        self._last_status_bytes = None
        self._last_gt_stamp = -1
        self._last_gt_bytes = None
        self._pose_mutation = None
        self._pause_transition = None
        self._paused_pose_raw = None
        self._last_join_iteration = 0
        # Keep exact Physics pairs addressable by their source stamp. B1 may
        # evaluate many retained scan cutoffs while waiting for a receipt;
        # scanning the 4096-entry history for every cutoff starves the live
        # receive path and can evict the exact noisy sample being joined.
        self._physics_pairs_by_stamp = {}
        # Contact continuity consumes pairs strictly by physics iteration.
        # A separate immutable-value index lets each B1 step visit only the
        # new iterations since its previous cutoff instead of rescanning the
        # entire accumulated history.
        self._physics_pairs_by_iteration = {}
        self._sample_sequence = 0
        self._admission_context_revision = 0
        self._w1_equivalent_lifecycle_count = 0
        self._w1_lifecycle_tracking = False
        self._freeze_after_first_policy_admission = False
        self.frozen_policy_admission_sequence = None
        self.last_published_admission_state = None
        self.last_published_sample_sequence = 0
        self._last_receipt_sequence = 0
        self._last_receipt_stamp_ns = -1
        self._receipt_bytes = OrderedDict()
        self._application_bytes = OrderedDict()
        self._application_received_ns = OrderedDict()
        self._unresolved_applications = OrderedDict()
        self._receipt_views = OrderedDict()
        self._last_applied_sequence = 0
        self.r08_selected_application_callback = None
        self.application_ready_callback = None
        self.physics_pair_ready_callback = None
        self.pending_ack = self.observation0_ack = None
        self.admission_state = LocalTrainingSafetyInput.ADMISSION_INHIBITED
        self.admission_publication_enabled = False
        self.fault = None
        self.safety_state = None
        self.safety_received_ns = -1
        self.safety_states = deque(maxlen=256)
        self._safety_publisher_gid = None
        self._safety_publications = OrderedDict()
        self._last_safety_payload = None

    @contextmanager
    def _timed_ingress_lock(self, section, identity=None, *, nonblocking=False):
        """Measure slow ingress-lock sections without writing evidence under lock."""
        wait_started_ns = time.monotonic_ns()
        acquired = self.lock.acquire(False) if nonblocking else self.lock.acquire()
        if nonblocking and not acquired:
            yield False
            return
        acquired_ns = time.monotonic_ns()
        try:
            yield True if nonblocking else None
        finally:
            released_ns = time.monotonic_ns()
            self.lock.release()
            wait_ns, hold_ns = acquired_ns-wait_started_ns, released_ns-acquired_ns
            if wait_ns >= 5_000_000 or hold_ns >= 5_000_000:
                self.emit('INGRESS_LOCK_TIMING', {
                    'section':section, 'identity':dict(identity or {}),
                    'lock_wait_started_ns':wait_started_ns,
                    'lock_acquired_ns':acquired_ns,
                    'lock_released_ns':released_ns,
                    'lock_wait_ns':wait_ns, 'lock_hold_ns':hold_ns,
                    'thread_name':threading.current_thread().name,
                    'thread_native_id':threading.get_native_id(),
                })

    def _record_receive_clock(self, steady_ns, ros_ns):
        if (type(steady_ns) is not int or steady_ns < 0
                or type(ros_ns) is not int or ros_ns < 0):
            self._fail('receive clock pair is incomplete')
        previous = self._receive_ros_by_steady.get(steady_ns)
        if previous is not None and previous != ros_ns:
            self._fail('receive steady timestamp maps to conflicting ROS clocks')
        self._receive_ros_by_steady[steady_ns] = ros_ns
        self._receive_ros_by_steady.move_to_end(steady_ns)
        while len(self._receive_ros_by_steady) > 8192:
            self._receive_ros_by_steady.popitem(last=False)

    def ros_time_at_receive(self, steady_ns):
        """Return the observed ROS clock paired with one exact receive time."""
        if type(steady_ns) is not int or steady_ns < 0:
            raise ValueError('receive steady timestamp is invalid')
        with self.lock:
            value = self._receive_ros_by_steady.get(steady_ns)
        if value is None:
            raise ValueError('paired ROS clock for source receive time is unavailable')
        return value

    def _fail(self, reason):
        with self.lock:
            self.fault = reason
            self._pose_mutation = None
            self._pause_transition = None
            self.pending_ack = None
            self._freeze_after_first_policy_admission = False
            self.admission_state = LocalTrainingSafetyInput.ADMISSION_INHIBITED
            self._admission_context_revision += 1
        self.emit('INGRESS_FAULT', {'reason': reason, 'steady_ns': self.now()})
        raise ValueError(reason)

    def _put(self, mapping, key, value, name, deferred_events=None):
        if key in mapping:
            self._fail('duplicate ' + name + ' source key')
        if len(mapping) >= self.CAPACITY:
            old, _ = mapping.popitem(last=False)
            event = ('INGRESS_BUFFER_EVICTED', {
                'buffer':name, 'stamp_ns':old, 'steady_ns':self.now()})
            if deferred_events is None:
                self.emit(*event)
            else:
                deferred_events.append(event)
        mapping[key] = value

    def _publish_reset_scan_view(self):
        """Chỉ gọi dưới ingress lock sau khi dữ liệu scan đã commit."""
        if self._scan_view_poisoned:
            return
        lifecycle = self.lifecycle
        self._reset_scan_view = ResetScanView(
            None if lifecycle is None else lifecycle_identity(lifecycle),
            -1 if lifecycle is None else stamp_ns(lifecycle.barrier_stamp),
            self.scan_reset_stamp_ns, tuple(self.scans.items()))

    def reset_scan_view_snapshot(self, *, on_transition=None):
        """Đọc ảnh bất biến; chỉ chờ lock khi producer đang chuyển trạng thái."""
        view = self._reset_scan_view
        if view is RESET_SCAN_VIEW_TRANSITION:
            if on_transition is not None:
                on_transition('started')
            with self.lock:
                if on_transition is not None:
                    on_transition('acquired')
                view = self._reset_scan_view
            if on_transition is not None:
                on_transition('released')
        return view if isinstance(view, ResetScanView) else None

    def is_reset_scan_view_current(self, view):
        return self._reset_scan_view is view

    def is_physics_retention_token_current(self, token):
        return self._physics_retention_token is token

    def _invalidate_physics_retention(self):
        """Vô hiệu cặp đã chụp trước khi xóa; caller giữ ingress lock."""
        self._physics_retention_token = object()

    @contextmanager
    def _scan_view_transition(self, *, repairs=False):
        """Không công bố scan cũ hoặc trạng thái dở dang khi mutation lỗi."""
        self._invalidate_physics_retention()
        self._reset_scan_view = RESET_SCAN_VIEW_TRANSITION
        try:
            yield
            if repairs:
                self._scan_view_poisoned = False
            self._publish_reset_scan_view()
        except BaseException:
            self._scan_view_poisoned = True
            self._reset_scan_view = RESET_SCAN_VIEW_TRANSITION
            raise

    def bind_lifecycle(self, msg: SafetyLifecycleState):
        if not isinstance(msg, SafetyLifecycleState) or msg.header.frame_id != 'b2_training_arena':
            self._fail('invalid actual lifecycle message')
        with self.lock:
            self._admission_context_revision += 1
            raw = copy.deepcopy(msg)
            old = self.lifecycle
            equivalent_w1_heartbeat = (
                self._w1_lifecycle_tracking and old is not None
                and self.fault is None and self.pending_ack is None
                and self.observation0_ack is None
                and self.admission_state == LocalTrainingSafetyInput.ADMISSION_INHIBITED
                and not self.admission_publication_enabled
                and raw.primary_state == old.primary_state == SafetyLifecycleState.PRIMARY_ACTIVE
                and raw.barrier_state == old.barrier_state == SafetyLifecycleState.BARRIER_NON_READY
                and raw.reason == old.reason == 'RESET_BARRIER'
                and raw.motion_permitted == old.motion_permitted is False
                and raw.header.frame_id == old.header.frame_id
                and lifecycle_identity(raw) == lifecycle_identity(old)
                and raw.sequence == old.sequence and raw.barrier_stamp == old.barrier_stamp)
            if self.lifecycle is not None:
                if raw.sequence < self.lifecycle.sequence:
                    self._fail('lifecycle source sequence regressed')
                if raw.sequence == self.lifecycle.sequence and (
                        lifecycle_identity(raw) != lifecycle_identity(self.lifecycle)
                        or raw.barrier_stamp != self.lifecycle.barrier_stamp
                        or raw.motion_permitted != self.lifecycle.motion_permitted
                        or raw.barrier_state != self.lifecycle.barrier_state):
                    self._fail('lifecycle same-sequence conflict')
            changed_identity = (self.lifecycle is not None and
                lifecycle_identity(raw) != lifecycle_identity(self.lifecycle))
            view_changed = (self.lifecycle is None or changed_identity or
                raw.barrier_stamp != self.lifecycle.barrier_stamp)
            transition = self._scan_view_transition(repairs=changed_identity) if view_changed else nullcontext()
            with transition:
                if changed_identity:
                    self.noisy_samples.clear(); self.scans.clear()
                    self._oracles.clear(); self._states.clear(); self.physics_pairs.clear()
                    self._clear_physics_pair_index()
                    self.safety_states.clear()
                    self.pending_ack = self.observation0_ack = None
                    self.admission_state = LocalTrainingSafetyInput.ADMISSION_INHIBITED
                    self.admission_publication_enabled = False
                    self._last_join_iteration = 0
                    self._pose_mutation = None
                    self._pause_transition = None
                    self._paused_pose_raw = None
                self.lifecycle_received_ns = self.now()
                ros_at_bind = self.ros_now()
                self._record_receive_clock(self.lifecycle_received_ns, ros_at_bind)
                self.lifecycle = raw
                if (equivalent_w1_heartbeat
                        and stamp_ns(raw.barrier_stamp) <= stamp_ns(old.header.stamp)
                        < stamp_ns(raw.header.stamp)
                        and 0 <= ros_at_bind - stamp_ns(raw.header.stamp)
                            <= self.profile['lifecycle_max_age_ms'] * 1_000_000):
                    self._w1_equivalent_lifecycle_count += 1

    def reset_noise(self, seed: int):
        """Gọi sau set-pose ACK; không sửa seed hoặc dữ liệu mẫu cũ."""
        p = self.profile
        noise = SimulatedOdometryNoiseConfig(p['position_bias_sigma_m'], p['yaw_bias_sigma_rad'],
            p['position_drift_sigma_m_per_tick'], p['yaw_drift_sigma_rad_per_tick'],
            p['linear_velocity_noise_sigma_mps'], p['yaw_rate_noise_sigma_radps'],
            p['noise_delay_samples'], p['noise_dropout_probability'])
        with self.lock, self._scan_view_transition(repairs=True):
            self._admission_context_revision += 1
            self.scan_reset_stamp_ns = self.ros_now()
            self.noise_port.reset(seed, noise)
            self._noise_ready = True
            self.noisy_samples.clear(); self.scans.clear()
            self._oracles.clear(); self._states.clear(); self.physics_pairs.clear()
            self._clear_physics_pair_index()
            self.safety_states.clear()
            self._last_join_iteration = 0
        self.emit('EMULATOR_RESET', {'seed': seed, 'steady_ns': self.now()})

    def reset_pairing_epoch_after_r07b_rollback(self, status, *, received_ns,
            rollback_observed, expected_fault_flags):
        """Clear only old-epoch oracle/status joins after a bound time-only rollback.

        This does not reset lifecycle, noise, Safety, receipts, or POLICY state.
        The caller supplies the actual decoded native status and the clock-jump
        facts captured by the runner; every binding is checked again here.
        """
        from mecanum_nav_rl_interfaces.msg import SimulationContactState
        if not isinstance(status, SimulationContactState):
            return None
        if (not isinstance(rollback_observed, dict)
                or type(rollback_observed.get('delta_ns')) is not int
                or rollback_observed['delta_ns'] >= 0
                or type(rollback_observed.get('request_started_ns')) is not int
                or type(rollback_observed.get('observed_steady_ns')) is not int
                or rollback_observed['observed_steady_ns'] < rollback_observed['request_started_ns']
                or type(received_ns) is not int
                or received_ns <= rollback_observed['observed_steady_ns']):
            return None
        stamp = stamp_ns(status.header.stamp)
        with self.lock:
            previous = self.backend_state
            if (previous is None
                    or previous.backend_instance_id != self.identity.backend_instance_id
                    or previous.session_id != self.identity.session_id
                    or previous.config_hash != self.identity.config_hash
                    or status.backend_instance_id != self.identity.backend_instance_id
                    or status.session_id != self.identity.session_id
                    or status.config_hash != self.identity.config_hash
                    or status.schema_version != status.SCHEMA_VERSION
                    or status.header.frame_id != 'b2_training_arena'
                    or type(status.status_sequence) is not int
                    or status.status_sequence <= previous.status_sequence
                    or type(status.physics_iteration) is not int
                    or status.physics_iteration <= 0
                    or status.physics_iteration >= previous.physics_iteration
                    or stamp >= stamp_ns(previous.header.stamp)
                    or status.fault_flags not in expected_fault_flags
                    or not status.local_zero_override
                    or not status.actuator_inhibited
                    or status.paused):
                return None
            before = {
                'oracle_buffer_count':len(self._oracles),
                'backend_buffer_count':len(self._states),
                'physics_pair_count':len(self.physics_pairs),
                'last_oracle_stamp_ns':self._last_gt_stamp,
                'last_join_iteration':self._last_join_iteration,
                'prior_backend_stamp_ns':stamp_ns(previous.header.stamp),
                'prior_backend_iteration':previous.physics_iteration,
            }
            self._invalidate_physics_retention()
            self._oracles.clear()
            self._states.clear()
            self.physics_pairs.clear()
            self._clear_physics_pair_index()
            self._last_gt_stamp, self._last_gt_bytes = -1, None
            self._last_join_iteration = 0
            return {
                **before,
                'status_sequence':status.status_sequence,
                'backend_instance_id':status.backend_instance_id,
                'session_id':status.session_id,
                'config_hash':status.config_hash,
                'physics_iteration':status.physics_iteration,
                'stamp_ns':stamp,
                'fault_flags':status.fault_flags,
                'received_ns':received_ns,
                'rollback_observed_ns':rollback_observed['observed_steady_ns'],
            }

    def _check_ack(self, ack, operation):
        if not isinstance(ack, BackendControlAck):
            raise TypeError('actual validated control ACK required')
        req, res = ack.request, ack.response
        if (type(ack.observed_steady_ns) is not int
                or not 0 <= ack.observed_steady_ns <= self.now()):
            self._fail('ACK receive timestamp invalid')
        # The native APPLIED stamp is an application fact; the client /clock
        # callback can trail the Physics iteration that produced this ACK.
        if (req.operation != operation or req.schema_version != req.SCHEMA_VERSION
                or res.schema_version != res.RESPONSE_SCHEMA_VERSION
                or res.result != res.RESULT_APPLIED or res.reason_code != res.REASON_NONE
                or req.request_sequence != res.request_sequence
                or req.session_id != self.identity.session_id or req.config_hash != self.identity.config_hash
                or req.asset_manifest_sha256 != self.identity.asset_manifest_sha256
                or req.coordinator_ingress_instance_id != self.identity.coordinator_ingress_instance_id
                or req.expected_backend_instance_id != self.identity.backend_instance_id
                or res.backend_instance_id != self.identity.backend_instance_id
                or res.applied_binding_revision != res.binding_revision
                or res.binding_revision != req.expected_binding_revision + 1
                or res.applied_physics_iteration == 0 or self.lifecycle is None):
            self._fail('ACK identity/schema/application fact mismatch')
        if lifecycle_identity(req) != lifecycle_identity(self.lifecycle) and operation != req.OP_BIND_PENDING_STEP:
            self._fail('ACK lifecycle differs from current source')
        return req, res

    def confirm_observation0(self, ack):
        with self.lock:
            req, _ = self._check_ack(ack, Control.Request.OP_CONFIRM_OBSERVATION0)
            if (req.selected_zero_final_publisher_instance_id != self.final_publisher_id
                    or req.selected_zero_final_publish_sequence == 0
                    or req.adjacent_boundary_final_publish_sequence <= req.selected_zero_final_publish_sequence):
                self._fail('observation0 publication proof identity missing')
            self.observation0_ack = ack
            self._admission_context_revision += 1

    def arm_pending(self, ack, *, publish_admission=True, freeze_after_first=False):
        if type(publish_admission) is not bool:
            raise TypeError('publish_admission must be bool')
        if type(freeze_after_first) is not bool:
            raise TypeError('freeze_after_first must be bool')
        with self.lock:
            if getattr(self, '_cleanup_started', False):
                raise RuntimeError('ingress đang dừng')
            req, res = self._check_ack(ack, Control.Request.OP_BIND_PENDING_STEP)
            if self.observation0_ack is None or not any(res.pending_admission_token):
                self._fail('pending admission lacks observation0/token')
            expected = policy_transition_identity(identity=lifecycle_identity(self.lifecycle),
                session_id=self.identity.session_id, source_instance_id=self.policy_source_id,
                source_sequence=req.pending_source_sequence, step_index=req.pending_step_index)
            if (req.pending_source_sequence != req.pending_step_index
                    or req.pending_transition_id != expected.transition_id
                    or stamp_ns(req.action_barrier_stamp) <= stamp_ns(self.lifecycle.barrier_stamp)):
                self._fail('pending step binding differs from B1 identity/barrier')
            self.pending_ack = ack
            self._admission_context_revision += 1
            self.admission_state = LocalTrainingSafetyInput.ADMISSION_POLICY_OPEN
            self.admission_publication_enabled = publish_admission
            self._freeze_after_first_policy_admission = publish_admission and freeze_after_first
            self.frozen_policy_admission_sequence = None

    def inhibit(self, *, zero_only=False):
        with self.lock:
            self._admission_context_revision += 1
            self.pending_ack = None
            self._freeze_after_first_policy_admission = False
            self.admission_state = (LocalTrainingSafetyInput.ADMISSION_ZERO_ONLY if zero_only
                                    else LocalTrainingSafetyInput.ADMISSION_INHIBITED)
            self.admission_publication_enabled = not getattr(self, '_cleanup_started', False)

    def pause_admission_publication(self):
        with self.lock:
            self._admission_context_revision += 1
            self.admission_publication_enabled = False

    def resume_admission_publication(self, *, expected_token=None,
            expected_sample_sequence=None, require_disabled=False):
        """Resume only the still-bound POLICY publication context atomically."""
        with self.lock:
            if (getattr(self, '_cleanup_started', False) or self.pending_ack is None
                    or self.admission_state != LocalTrainingSafetyInput.ADMISSION_POLICY_OPEN):
                self._fail('cannot resume admission publication without a bound pending POLICY step')
            if (expected_token is not None and bytes(
                    self.pending_ack.response.pending_admission_token) != bytes(expected_token)):
                raise RuntimeError('pending admission token changed before stream resume')
            if (expected_sample_sequence is not None and
                    self.last_published_sample_sequence != expected_sample_sequence):
                raise RuntimeError('last published admission sample changed before stream resume')
            if require_disabled and self.admission_publication_enabled:
                raise RuntimeError('admission publication was already resumed')
            self._admission_context_revision += 1
            self.admission_publication_enabled = True
            return self.pending_ack

    def resume_fixture_inhibited_admission(self):
        """Enable measurement refresh only for an unchanged inhibited fixture."""
        with self.lock:
            if (self.pending_ack is not None or
                    self.admission_state != LocalTrainingSafetyInput.ADMISSION_INHIBITED):
                raise RuntimeError(
                    'R09b fixture requires inhibited admission without a pending token')
            self._freeze_after_first_policy_admission = False
            self._admission_context_revision += 1
            self.admission_publication_enabled = True

    def on_ground_truth(self, msg, *, received_steady_ns=None):
        from nav_msgs.msg import Odometry
        if not isinstance(msg, Odometry):
            self._fail('oracle type mismatch')
        stamp = stamp_ns(msg.header.stamp)
        received = self.now() if received_steady_ns is None else received_steady_ns
        if type(received) is not int or received < 0:
            self._fail('oracle receive timestamp invalid')
        # CDR chỉ dựa vào message đầu vào; không giữ khóa state khi serialize.
        raw = serialize_message(msg)
        pair_evidence = []
        deferred_events = []
        deferred_publications = []
        lock_wait_started_ns = time.monotonic_ns()
        self.lock.acquire()
        lock_acquired_ns = time.monotonic_ns()
        timing_owner = getattr(self, '_producer_timing_owner', None)
        hold_timing = _producer_span_start(timing_owner)
        completed = False
        try:
            result = self._on_ground_truth(msg, pair_evidence, deferred_events,
                raw=raw, stamp=stamp, received=received,
                deferred_publications=deferred_publications)
            if pair_evidence:
                self._publish_r01a_reset_pair_window(pair_evidence[-1][1])
            completed = True
            return result
        finally:
            _producer_span_end(timing_owner, hold_timing, 'oracle_ingress_hold',
                               stamp_ns=stamp, received_ns=received)
            lock_released_ns = time.monotonic_ns()
            lock_hold_ns = lock_released_ns-lock_acquired_ns
            queue_state = {'pending_oracle_count':len(self._oracles),
                'pending_backend_count':len(self._states),
                'physics_pair_count':len(self.physics_pairs)}
            trace = getattr(self, '_reset_pair_trace_state', None)
            traced = trace is not None and trace['remaining_oracle_locks'] > 0
            if traced:
                trace['remaining_oracle_locks'] -= 1
            self.lock.release()
            if traced:
                post_started = time.monotonic_ns()
                post_cpu_started = time.thread_time_ns()
            notify_error = None
            if (pair_evidence and completed
                    and callable(self.physics_pair_ready_callback)):
                timing_owner = getattr(self, '_producer_timing_owner', None)
                timing_start = _producer_span_start(timing_owner)
                try:
                    self.physics_pair_ready_callback(pair_evidence[-1][1]['iteration'],
                        pair_evidence[-1][1]['stamp_ns'])
                except Exception as error:
                    notify_error = repr(error)
                finally:
                    _producer_span_end(timing_owner, timing_start, 'physics_wake_enqueue',
                        iteration=pair_evidence[-1][1]['iteration'], stamp_ns=pair_evidence[-1][1]['stamp_ns'])
            if traced:
                notify_done = time.monotonic_ns()
                notify_cpu_done = time.thread_time_ns()
            if notify_error is not None:
                for event, facts in deferred_events:
                    self.emit(event, facts)
                for event, facts in pair_evidence:
                    self.emit(event, facts)
                self._fail('physics pair notification failed: ' + notify_error)
            lock_wait_ns = lock_acquired_ns - lock_wait_started_ns
            if traced or lock_wait_ns >= 5_000_000 or lock_hold_ns >= 5_000_000:
                try:
                    self.emit('ORACLE_INGRESS_LOCK_WAIT', {
                        'lock_wait_ns':lock_wait_ns,
                        'lock_hold_ns':lock_hold_ns,
                        'lock_wait_started_ns':lock_wait_started_ns,
                        'lock_acquired_ns':lock_acquired_ns,
                        'lock_released_ns':lock_released_ns,
                        'received_steady_ns':received_steady_ns,
                        'source_stamp_ns':(stamp_ns(msg.header.stamp)
                            if hasattr(msg, 'header') and hasattr(msg.header, 'stamp') else None),
                        **queue_state,
                        'thread_name':threading.current_thread().name,
                        'thread_native_id':threading.get_native_id(),
                    })
                except BaseException:
                    pass
            if traced:
                lock_log_done = time.monotonic_ns()
                lock_log_cpu_done = time.thread_time_ns()
            for event, facts in deferred_events:
                self.emit(event, facts)
            if traced:
                deferred_done = time.monotonic_ns()
                deferred_cpu_done = time.thread_time_ns()
            self._flush_safety_publications(deferred_publications)
            if traced:
                flush_done = time.monotonic_ns()
                flush_cpu_done = time.thread_time_ns()
            for event, facts in pair_evidence:
                self.emit(event, facts)
            if traced and completed:
                pair_done = time.monotonic_ns()
                pair_cpu_done = time.thread_time_ns()
                pair = pair_evidence[0][1] if pair_evidence else {}
                self.emit('RESET_ORACLE_POST_LOCK_TIMING', {
                    'source_stamp_ns':stamp_ns(msg.header.stamp),
                    'received_steady_ns':received_steady_ns,
                    'iteration':pair.get('iteration'), 'oracle_sha256':pair.get('oracle_sha256'),
                    'post_start_ns':post_started, 'notify_done_ns':notify_done,
                    'lock_log_done_ns':lock_log_done, 'deferred_done_ns':deferred_done,
                    'flush_done_ns':flush_done, 'pair_done_ns':pair_done,
                    'post_cpu_start_ns':post_cpu_started, 'notify_cpu_done_ns':notify_cpu_done,
                    'lock_log_cpu_done_ns':lock_log_cpu_done, 'deferred_cpu_done_ns':deferred_cpu_done,
                    'flush_cpu_done_ns':flush_cpu_done, 'pair_cpu_done_ns':pair_cpu_done})

    def _on_ground_truth(self, msg, pair_evidence, deferred_events, *, raw,
            stamp, received, deferred_publications=None):
        with self.lock:
            # The DDS receive steady time may be backdated from MessageInfo
            # after executor queue delay. Pair it with the GroundTruth source
            # ROS stamp, not the later ROS clock sampled when its callback ran.
            received_ros = stamp
            if msg.header.frame_id != 'world' or msg.child_frame_id != 'base_link':
                self._fail('oracle frame mismatch')
            if stamp < self._last_gt_stamp:
                self._fail('oracle clock rollback')
            if stamp == self._last_gt_stamp:
                if raw != self._last_gt_bytes:
                    if self._pose_mutation is None and self._quarantine_pause_oracle(msg, raw, received):
                        return None
                    if self._pose_mutation is None:
                        self.emit('ORACLE_STAMP_CONFLICT', {'source_stamp_ns':stamp,
                            'received_ns':received, 'previous_cdr_hex':self._last_gt_bytes.hex(),
                            'current_cdr_hex':raw.hex(),
                            'backend_paused':None if self.backend_state is None else self.backend_state.paused,
                            'backend_iteration':None if self.backend_state is None else self.backend_state.physics_iteration})
                        self._fail('oracle same stamp changed bytes')
                    if raw != self._paused_pose_raw:
                        self.emit('RESET_PAUSED_ORACLE', {'source_stamp_ns': stamp,
                            'received_ns': received, 'native_pause_request_sequence': self._pose_mutation,
                            'message_cdr_hex': raw.hex()})
                        self._paused_pose_raw = raw
                return None  # Paused replay không tiến emulator hoặc refresh receive age.
            pose, twist = msg.pose.pose, msg.twist.twist
            roll, pitch, yaw = quaternion_rpy(pose.orientation)
            values = (pose.position.x, pose.position.y, pose.position.z, roll, pitch, yaw,
                      twist.linear.x, twist.linear.y, twist.linear.z,
                      twist.angular.x, twist.angular.y, twist.angular.z)
            if not all(math.isfinite(v) for v in values):
                self._fail('oracle non-finite pose/twist')
            self._pose_mutation = None
            if self._pause_transition is not None and self._pause_transition['confirmed']:
                self._pause_transition = None
            self._paused_pose_raw = None
            self._last_gt_stamp, self._last_gt_bytes = stamp, raw
            self._record_receive_clock(received, received_ros)
            oracle_fields = OracleJoinFields(
                msg.header.frame_id, msg.child_frame_id, stamp,
                (float(twist.linear.x), float(twist.linear.y), float(twist.angular.z)))
            self._put(self._oracles, stamp, (raw, received, oracle_fields), 'oracle', deferred_events)
            joined = self._join_physics(stamp)
            if joined is not None:
                pair_evidence.append(joined)
            if not self._noise_ready or self.lifecycle is None:
                return None
            timing_owner = getattr(self, '_producer_timing_owner', None)
            noise_timing = _producer_span_start(timing_owner)
            try:
                output = self.noise_port.accept_ground_truth(GroundTruthPortSample(
                    stamp, pose.position.x, pose.position.y, yaw,
                    twist.linear.x, twist.linear.y, twist.angular.z))
            finally:
                _producer_span_end(timing_owner, noise_timing, 'oracle_noise_accept', stamp_ns=stamp)
            sample = ReceivedNoisySample(output, received, lifecycle_identity(self.lifecycle))
            self._put(self.noisy_samples, stamp, sample, 'noisy', deferred_events)
            deferred_events.append(('SAMPLE_RECEIVED', {
                'stamp_ns': stamp, 'steady_ns': received,
                'sample_sequence': output.source_sequence, 'status': output.snapshot.status.value,
                'measurement': (None if output.snapshot.measurement is None else {
                    key: getattr(output.snapshot.measurement, key) for key in
                    ('x_m', 'y_m', 'yaw_rad', 'vx_mps', 'vy_mps', 'wz_radps')})}))
            if self.admission_publication_enabled:
                admission_timing = _producer_span_start(timing_owner)
                try:
                    self._publish_safety(sample, deferred_events, deferred_publications)
                finally:
                    _producer_span_end(timing_owner, admission_timing, 'oracle_admission_prepare', stamp_ns=stamp)
            return sample

    def _publish_safety(self, sample, deferred_events=None, deferred_publications=None):
        # Runner call sites may submit an already collected sample outside the
        # GroundTruth callback. Capture the complete admission context and
        # revision under the same state lock used by revoke/reset.
        own_events = deferred_events is None
        event_buffer = [] if own_events else deferred_events
        prepared = [] if deferred_publications is None else deferred_publications
        flush_after_release = deferred_publications is None
        with self.lock:
            result = self._prepare_admission_publication(
                sample, deferred_events=event_buffer,
                deferred_publications=prepared)
        if own_events:
            for event, facts in event_buffer:
                self.emit(event, facts)
        if flush_after_release:
            self._flush_safety_publications(prepared)
        return result

    def _prepare_admission_publication(self, sample, deferred_events=None,
            deferred_publications=None):
        emit_event = (self.emit if deferred_events is None else
            lambda event, facts: deferred_events.append((event, facts)))
        if self.fault or self.lifecycle is None:
            return
        pending = self.pending_ack
        source_ns = sample.output.snapshot.timestamp_ns
        if self.admission_state == LocalTrainingSafetyInput.ADMISSION_POLICY_OPEN:
            if pending is None or (sample.received_steady_ns <= pending.observed_steady_ns
                    or source_ns <= stamp_ns(pending.response.applied_sim_stamp)):
                emit_event('ADMISSION_SAMPLE_REJECTED', {'reason': 'sample not received/generated after ACK',
                    'stamp_ns': source_ns, 'received_ns': sample.received_steady_ns})
                return
        now_ros_ns, now_steady_ns = self.ros_now(), self.now()
        max_age_ns = self.profile['odometry_max_age_ms'] * 1_000_000
        try:
            validate_dual_clock_freshness(source_ros_ns=source_ns, now_ros_ns=now_ros_ns,
                receive_steady_ns=sample.received_steady_ns, now_steady_ns=now_steady_ns,
                max_age_ns=max_age_ns)
        except ValueError as error:
            non_fault_states = (LocalTrainingSafetyInput.ADMISSION_INHIBITED,
                LocalTrainingSafetyInput.ADMISSION_ZERO_ONLY,
                LocalTrainingSafetyInput.ADMISSION_POLICY_OPEN)
            if (str(error) == 'input exceeds ROS or local steady receive age'
                    and self.admission_state in non_fault_states):
                # A stale sample is never published to Safety, regardless of
                # whether the gate is closed or a POLICY slot is open. Drop it
                # without tearing down the executor so a later fresh sample
                # can satisfy the existing pending step before its deadline.
                # Native watchdog, B1 exact-cutoff checks, and step deadlines
                # remain authoritative; this does not extend or relax them.
                reason = ('stale dual-clock freshness while admission is open'
                    if self.admission_state == LocalTrainingSafetyInput.ADMISSION_POLICY_OPEN
                    else 'stale dual-clock freshness while admission is closed')
                emit_event('ADMISSION_SAMPLE_REJECTED', {
                    'reason':reason,
                    'admission_state':self.admission_state,
                    'source_ros_ns':source_ns, 'now_ros_ns':now_ros_ns,
                    'ros_age_ns':now_ros_ns-source_ns,
                    'received_steady_ns':sample.received_steady_ns,
                    'now_steady_ns':now_steady_ns,
                    'steady_age_ns':now_steady_ns-sample.received_steady_ns,
                    'max_age_ns':max_age_ns})
                return
            raise
        msg = LocalTrainingSafetyInput()
        msg.schema_version = msg.SCHEMA_VERSION
        msg.header.frame_id = 'base_link'
        msg.header.stamp.sec, msg.header.stamp.nanosec = divmod(source_ns, 10**9)
        msg.session_id, msg.config_hash = self.identity.session_id, self.identity.config_hash
        msg.ingress_instance_id = self.identity.coordinator_ingress_instance_id
        self._sample_sequence += 1; msg.sample_sequence = self._sample_sequence
        (msg.episode_generation, msg.reset_epoch, msg.runtime_generation) = (
            sample.lifecycle.episode_generation, sample.lifecycle.reset_epoch, sample.lifecycle.runtime_generation)
        status = sample.output.snapshot.status
        msg.odometry_status = {SimulatedOdometryStatus.VALID: msg.ODOM_VALID,
            SimulatedOdometryStatus.DELAYED: msg.ODOM_DELAYED, SimulatedOdometryStatus.DROPPED: msg.ODOM_DROPPED}[status]
        measurement = sample.output.snapshot.measurement
        msg.measured_twist = [] if measurement is None else [measurement.vx_mps, measurement.vy_mps, measurement.wz_radps]
        msg.admission_state = self.admission_state
        if pending is not None:
            proof = self.observation0_ack.request
            msg.admission_token = pending.response.pending_admission_token
            msg.observation0_cutoff = proof.observation0_cutoff
            msg.observation0_final_publisher_instance_id = proof.selected_zero_final_publisher_instance_id
            msg.observation0_final_publish_sequence = proof.selected_zero_final_publish_sequence
        if deferred_publications is not None:
            deferred_publications.append((msg, lifecycle_identity(sample.lifecycle),
                sample.received_steady_ns, pending is not None,
                self._admission_context_revision))

    def _flush_safety_publications(self, publications, *, allow_paused=False, deadline_ns=None):
        published = []
        for msg, lifecycle, received_ns, had_pending, prepared_revision in publications:
            # Serialize and write producer evidence without holding the state
            # lock. A slow evidence sink therefore cannot hold revocation.
            # Revalidate after the sink returns and linearize the final publish
            # under the same lock used by fault/inhibit/lifecycle/reset writers.
            pending_at_build = None
            if had_pending:
                with self.lock:
                    pending_at_build = self.pending_ack
            attempt_id = f"{lifecycle}:{prepared_revision}:{msg.sample_sequence}"
            timing_owner = getattr(self, '_producer_timing_owner', None)
            built_facts = {
                'publication_attempt_id':attempt_id,
                'sample_sequence':msg.sample_sequence,
                'source_ros_ns':stamp_ns(msg.header.stamp),
                'sample_received_ns':received_ns,
                'ack_observed_ns':pending_at_build.observed_steady_ns
                    if pending_at_build else None,
                'steady_ns':self.now()}
            timing_start = _producer_span_start(timing_owner)
            try:
                built_facts['message_cdr_hex'] = serialize_message(msg).hex()
            finally:
                _producer_span_end(timing_owner, timing_start, 'admission_cdr',
                    sample_sequence=int(msg.sample_sequence))
            self.emit('ADMISSION_BUILT', built_facts)
            stale_facts = None
            suppressed_facts = None
            frozen_facts = None
            decision_start = _producer_span_start(timing_owner)
            with self._timed_ingress_lock('admission_publication', {
                    'sample_sequence':int(msg.sample_sequence),
                    'source_stamp_ns':stamp_ns(msg.header.stamp)}):
                context_valid = not (getattr(self, '_cleanup_started', False)
                    or self.fault or self.lifecycle is None
                    or lifecycle_identity(self.lifecycle) != lifecycle
                    or self._admission_context_revision != prepared_revision
                    or (not self.admission_publication_enabled and not allow_paused)
                    or (allow_paused and self.admission_publication_enabled)
                    or (deadline_ns is not None and self.now() >= deadline_ns)
                    or msg.admission_state != self.admission_state
                    or (had_pending and (self.pending_ack is None
                        or bytes(self.pending_ack.response.pending_admission_token)
                            != bytes(msg.admission_token)
                        or self.observation0_ack is None
                        or self.observation0_ack.request.selected_zero_final_publish_sequence
                            != msg.observation0_final_publish_sequence)))
                if not context_valid:
                    suppressed_facts = {
                        'publication_attempt_id':attempt_id,
                        'sample_sequence':msg.sample_sequence,
                        'reason':'admission context changed before publication'}
                else:
                    pending = self.pending_ack if had_pending else None
                    now_ros_ns, now_steady_ns = self.ros_now(), self.now()
                    max_age_ns = self.profile['odometry_max_age_ms'] * 1_000_000
                    try:
                        validate_dual_clock_freshness(
                            source_ros_ns=stamp_ns(msg.header.stamp),
                            now_ros_ns=now_ros_ns,
                            receive_steady_ns=received_ns,
                            now_steady_ns=now_steady_ns,
                            max_age_ns=max_age_ns)
                    except ValueError as error:
                        if str(error) != 'input exceeds ROS or local steady receive age':
                            raise
                        stale_facts = {
                            'publication_attempt_id':attempt_id,
                            'reason':'sample became stale while waiting for Safety publication',
                            'admission_state':self.admission_state,
                            'source_ros_ns':stamp_ns(msg.header.stamp),
                            'now_ros_ns':now_ros_ns,
                            'ros_age_ns':now_ros_ns-stamp_ns(msg.header.stamp),
                            'received_steady_ns':received_ns,
                            'now_steady_ns':now_steady_ns,
                            'steady_age_ns':now_steady_ns-received_ns,
                            'max_age_ns':max_age_ns}
                    if stale_facts is None:
                        # Publication begins here while holding the same lock
                        # as revoke/reset. A completed revoke cannot be followed
                        # by an older message escaping this linearization point.
                        self.publish(msg)
                        published.append(msg.sample_sequence)
                        self.last_published_admission_state = msg.admission_state
                        self.last_published_sample_sequence = msg.sample_sequence
                        if (msg.admission_state ==
                                LocalTrainingSafetyInput.ADMISSION_POLICY_OPEN
                                and self._freeze_after_first_policy_admission):
                            self.admission_publication_enabled = False
                            self._freeze_after_first_policy_admission = False
                            self.frozen_policy_admission_sequence = msg.sample_sequence
                            frozen_facts = {
                                'sample_sequence':msg.sample_sequence,
                                'source_ros_ns':stamp_ns(msg.header.stamp),
                                'ack_observed_ns':pending.observed_steady_ns,
                                'steady_ns':self.now(),
                                'lifecycle':lifecycle}
            if decision_start is not None:
                _producer_span_end(timing_owner, decision_start, 'admission_decision',
                    sample_sequence=int(msg.sample_sequence),
                    outcome=('suppressed' if suppressed_facts is not None else
                        'stale' if stale_facts is not None else 'published'))
            if suppressed_facts is not None:
                self.emit('ADMISSION_PUBLICATION_SUPPRESSED', suppressed_facts)
            if stale_facts is not None:
                self.emit('ADMISSION_SAMPLE_REJECTED', stale_facts)
            if suppressed_facts is None and stale_facts is None:
                self.emit('ADMISSION_PUBLISHED', {
                    'publication_attempt_id':attempt_id,
                    'sample_sequence':msg.sample_sequence,
                    'steady_ns':self.now()})
                if frozen_facts is not None:
                    self.emit('ADMISSION_PUBLICATION_FROZEN', frozen_facts)
        return published

    def _publish_safety_message(self, msg, sample, pending, emit_event):
        self._flush_safety_publications([(
            msg, lifecycle_identity(sample.lifecycle), sample.received_steady_ns,
            pending is not None, self._admission_context_revision)])

    def on_backend(self, msg, *, received_steady_ns=None):
        pair_evidence = []
        deferred_events = []
        completed = False
        try:
            result = self._on_backend(msg, pair_evidence, deferred_events,
                received_steady_ns=received_steady_ns)
            callback = self.r08_selected_application_callback
            if callback is not None:
                callback(msg)
            completed = True
            return result
        finally:
            notify_error = None
            if (pair_evidence and completed
                    and callable(self.physics_pair_ready_callback)):
                try:
                    self.physics_pair_ready_callback(pair_evidence[-1][1]['iteration'],
                        pair_evidence[-1][1]['stamp_ns'])
                except Exception as error:
                    notify_error = repr(error)
            for event, facts in deferred_events:
                self.emit(event, facts)
            for event, facts in pair_evidence:
                self.emit(event, facts)
            if notify_error is not None:
                self._fail('physics pair notification failed: ' + notify_error)

    def _on_backend(self, msg, pair_evidence, deferred_events, *,
            received_steady_ns=None):
        if not isinstance(msg, SimulationContactState):
            self._fail('backend state type mismatch')
        lock_identity = {'status_sequence':int(msg.status_sequence),
            'physics_iteration':int(msg.physics_iteration),
            'stamp_ns':stamp_ns(msg.header.stamp)}
        # CDR chỉ đọc message đầu vào; giữ mọi xác thực/state dưới khóa.
        raw = serialize_message(msg)
        with self._timed_ingress_lock('backend_status', lock_identity):
            received = self.now() if received_steady_ns is None else received_steady_ns
            if type(received) is not int or received < 0 or received > self.now():
                self._fail('backend receive timestamp is invalid')
            received_ros = stamp_ns(msg.header.stamp)
            self._record_receive_clock(received, received_ros)
            if (msg.schema_version != msg.SCHEMA_VERSION or msg.session_id != self.identity.session_id
                    or msg.config_hash != self.identity.config_hash
                    or msg.backend_instance_id != self.identity.backend_instance_id
                    or msg.header.frame_id != 'b2_training_arena' or msg.status_sequence == 0):
                self._fail('backend source identity/schema mismatch')
            if self.backend_state is not None and msg.status_sequence <= self.backend_state.status_sequence:
                if raw != self._last_status_bytes or msg.status_sequence != self.backend_state.status_sequence:
                    self._fail('backend status sequence conflict/replay')
                return
            self.backend_state, self.backend_received_ns, self._last_status_bytes = copy.deepcopy(msg), received, raw
            self._record_application(msg, raw, received, deferred_events)
            stamp = stamp_ns(msg.header.stamp)
            if msg.paused:
                return
            if self.lifecycle is not None and lifecycle_identity(msg) != lifecycle_identity(self.lifecycle):
                self.emit('BACKEND_OLD_CONTEXT', {'status_sequence': msg.status_sequence, 'steady_ns': received})
                return
            if stamp in self._states:
                previous_raw, previous_received = self._states[stamp]
                previous = deserialize_message(previous_raw, SimulationContactState)
                deferred_events.append(('PHYSICS_STATUS_DUPLICATE', {
                    'status_sequence':int(msg.status_sequence),
                    'physics_iteration':int(msg.physics_iteration),
                    'stamp_ns':int(stamp),
                    'received_steady_ns':int(received),
                    'status_sequence_previous':int(previous.status_sequence),
                    'physics_iteration_previous':int(previous.physics_iteration),
                    'stamp_ns_previous':int(stamp_ns(previous.header.stamp)),
                    'received_steady_ns_previous':int(previous_received),
                    'identity':[int(msg.episode_generation),int(msg.reset_epoch),int(msg.runtime_generation)],
                    'fault_flags':int(msg.fault_flags),
                    'local_zero_override':bool(msg.local_zero_override),
                    'actuator_inhibited':bool(msg.actuator_inhibited),
                    'applied_receipt_valid':bool(msg.applied_receipt_valid),
                    'applied_final_publish_sequence':int(msg.applied_final_publish_sequence),
                    'status_sha256':hashlib.sha256(raw).hexdigest(),
                    'status_sha256_previous':hashlib.sha256(previous_raw).hexdigest(),
                    'disposition':'fail_closed_exact_physics_join_duplicate',
                }))
                self._fail('unpaused status duplicate physics stamp')
            self._put(self._states, stamp, (raw, received), 'backend', deferred_events)
            joined = self._join_physics(stamp)
            if joined is not None:
                pair_evidence.append(joined)
                if self.r08_selected_application_callback is None:
                    self._publish_r01a_reset_pair_window(joined[1])

    def _publish_r01a_reset_pair_window(self, facts):
        """Công bố cặp đã ghép thành công dưới khóa, giữ tối đa 16 tham chiếu."""
        if (not self._r01a_reset_pair_window_enabled
                or not isinstance(self._reset_scan_view, ResetScanView)):
            return
        pair = self.physics_pair_for_iteration(facts['iteration'])
        if pair is None or pair.stamp_ns != facts['stamp_ns']:
            return
        token = self._physics_retention_token
        previous = self._r01a_reset_pair_window
        pairs = previous[1] if previous is not None and previous[0] is token else ()
        self._r01a_reset_pair_window = (token, (pairs + (pair,))[-16:])

    def _join_physics(self, stamp):
        timing_owner = getattr(self, '_producer_timing_owner', None)
        join_timing = _producer_span_start(timing_owner)
        try:
            return self._join_physics_timed(stamp)
        finally:
            _producer_span_end(timing_owner, join_timing, 'physics_join_total', stamp_ns=stamp)

    def _join_physics_timed(self, stamp):
        from rclpy.serialization import deserialize_message
        if stamp not in self._oracles or stamp not in self._states:
            return
        oracle, oracle_received, oracle_fields = self._oracles.pop(stamp)
        backend, backend_received = self._states.pop(stamp)
        timing_owner = getattr(self, '_producer_timing_owner', None)
        status_timing = _producer_span_start(timing_owner)
        try:
            status = deserialize_message(backend, SimulationContactState)
        finally:
            _producer_span_end(timing_owner, status_timing, 'physics_status_deserialize', stamp_ns=stamp)
        if status.physics_iteration == 0 or (self._last_join_iteration
                and status.physics_iteration != self._last_join_iteration + 1):
            self.emit('PHYSICS_ITERATION_JOIN_GAP', {
                'expected_iteration': (None if not self._last_join_iteration
                    else int(self._last_join_iteration + 1)),
                'last_joined_iteration': int(self._last_join_iteration),
                'received_iteration': int(status.physics_iteration),
                'status_sequence': int(status.status_sequence),
                'stamp_ns': int(stamp),
                'oracle_received_steady_ns': int(oracle_received),
                'backend_received_steady_ns': int(backend_received),
                'pending_oracle_stamps_ns': [int(value) for value in self._oracles],
                'pending_backend_stamps_ns': [int(value) for value in self._states],
                'steady_ns': int(self.now()),
            })
            self._fail('physics iteration missing or gap at exact oracle/status join')
        self._last_join_iteration = status.physics_iteration
        pair = TrustedPhysicsPair(stamp, status.physics_iteration, oracle, backend,
                                  oracle_received, backend_received)
        timing_owner = getattr(self, '_producer_timing_owner', None)
        timing_start = _producer_span_start(timing_owner)
        try:
            self._retain_physics_pair(pair)
        finally:
            _producer_span_end(timing_owner, timing_start, 'physics_retain',
                iteration=int(pair.iteration), stamp_ns=int(stamp))
        wake_probe = getattr(self, '_physics_wake_probe', None)
        if wake_probe is not None:
            wake_probe.record('retained', int(pair.iteration), int(stamp))
        trace = getattr(self, '_reset_pair_trace_state', None)
        retained_ns = None
        if trace is not None and trace['remaining'] > 0:
            trace['remaining'] -= 1
            retained_ns = time.monotonic_ns()
        evidence_timing = _producer_span_start(timing_owner)
        try:
            return ('PHYSICS_PAIR', {
                'iteration': pair.iteration, 'stamp_ns': stamp,
                'reset_trace_retained_steady_ns': retained_ns,
                'oracle_received_ns': oracle_received, 'backend_received_ns': backend_received,
                'oracle_sha256': hashlib.sha256(oracle).hexdigest(),
                'backend_sha256': hashlib.sha256(backend).hexdigest(),
                'oracle_frame_id': oracle_fields.frame_id,
                'oracle_child_frame_id': oracle_fields.child_frame_id,
                'oracle_stamp_ns': oracle_fields.stamp_ns,
                'body_twist': list(oracle_fields.body_twist),
                'backend_schema_version': int(status.schema_version),
                'backend_frame_id': status.header.frame_id,
                'backend_stamp_ns': stamp_ns(status.header.stamp),
                'physics_iteration': int(status.physics_iteration),
                'session_id': status.session_id, 'config_hash': status.config_hash,
                'backend_instance_id': int(status.backend_instance_id),
                'identity': [int(status.episode_generation), int(status.reset_epoch),
                    int(status.runtime_generation)],
                'status_sequence': int(status.status_sequence),
                'applied_receipt_valid': bool(status.applied_receipt_valid),
                'applied_final_publisher_instance_id': int(
                    status.applied_final_publisher_instance_id),
                'applied_final_publish_sequence': int(status.applied_final_publish_sequence),
                'applied_physics_iteration': int(status.applied_physics_iteration),
                'applied_sim_stamp_ns': stamp_ns(status.applied_sim_stamp),
                'actuator_inhibited': bool(status.actuator_inhibited),
                'local_zero_override': bool(status.local_zero_override),
                'paused': bool(status.paused), 'contact_active': bool(status.contact_active),
                'fault_flags': int(status.fault_flags),
            })

        finally:
            _producer_span_end(timing_owner, evidence_timing, 'physics_pair_evidence_build',
                               iteration=int(pair.iteration), stamp_ns=int(stamp))

    def _retain_physics_pair(self, pair):
        """Retain a bounded pair and its exact-stamp index in lockstep."""
        stamp = pair.stamp_ns
        indexed = getattr(self, '_physics_pairs_by_stamp', None)
        if not isinstance(indexed, dict):
            indexed = self._physics_pairs_by_stamp = {}
        iteration_index = getattr(self, '_physics_pairs_by_iteration', None)
        if not isinstance(iteration_index, dict):
            iteration_index = self._physics_pairs_by_iteration = {}
        if stamp in indexed:
            self._fail('duplicate joined physics pair source stamp')
        if pair.iteration in iteration_index:
            self._fail('duplicate joined physics pair iteration')
        capacity = self.physics_pairs.maxlen
        if capacity is not None and len(self.physics_pairs) >= capacity:
            self._invalidate_physics_retention()
            expired = self.physics_pairs.popleft()
            indexed.pop(expired.stamp_ns, None)
            iteration_index.pop(expired.iteration, None)
        self.physics_pairs.append(pair)
        indexed[stamp] = pair
        iteration_index[pair.iteration] = pair

    def _clear_physics_pair_index(self):
        indexed = getattr(self, '_physics_pairs_by_stamp', None)
        if isinstance(indexed, dict):
            indexed.clear()
        iteration_index = getattr(self, '_physics_pairs_by_iteration', None)
        if isinstance(iteration_index, dict):
            iteration_index.clear()

    def physics_pairs_at(self, stamp):
        """Return pairs at one exact stamp without scanning production history."""
        indexed = getattr(self, '_physics_pairs_by_stamp', None)
        if isinstance(indexed, dict) and len(indexed) == len(self.physics_pairs):
            pair = indexed.get(stamp)
            return () if pair is None else (pair,)
        # Compatibility for narrow offline fixtures that replace the deque
        # directly; production callbacks keep the index and deque in lockstep.
        return tuple(pair for pair in self.physics_pairs if pair.stamp_ns == stamp)

    def physics_pair_for_iteration(self, iteration):
        """Return one retained pair by its exact contiguous physics iteration."""
        indexed = getattr(self, '_physics_pairs_by_iteration', None)
        if isinstance(indexed, dict) and len(indexed) == len(self.physics_pairs):
            return indexed.get(iteration)
        # Compatibility for isolated fixtures that directly replace the deque.
        return next((pair for pair in self.physics_pairs
                     if pair.iteration == iteration), None)

    def snapshot_for_b1_commit(self):
        """Copy callback-owned containers briefly so B1 can compute without blocking ingress."""
        with self.lock:
            snapshot = copy.copy(self)
            snapshot.lock = threading.RLock()
            for name, value in self.__dict__.items():
                if isinstance(value, (dict, OrderedDict, deque, list, set)):
                    setattr(snapshot, name, copy.copy(value))
            return snapshot

    def on_scan(self, msg):
        from sensor_msgs.msg import LaserScan
        from mecanum_nav_rl.runtime_safety.safety_supervisor_node import scan_values_valid
        if not isinstance(msg, LaserScan) or not scan_values_valid(msg) or msg.header.frame_id != 'lidar_frame':
            self._fail('scan invalid values/frame/type')
        p = self.profile
        if (len(msg.ranges) != p['lidar_beam_count']
                or abs(msg.range_min - p['lidar_min_range_m']) > 1e-6
                or abs(msg.range_max - p['lidar_max_range_m']) > 1e-6
                or abs(msg.angle_min - p['scan_angle_min_rad']) > 1e-6
                or abs(msg.angle_max - p['scan_angle_max_rad']) > 1e-6):
            self._fail('scan metadata differs from pinned source profile')
        with self._timed_ingress_lock('scan', {'stamp_ns':stamp_ns(msg.header.stamp)}):
            stamp = stamp_ns(msg.header.stamp)
            raw = serialize_message(msg)
            if stamp in self.scans:
                if raw != self.scans[stamp].message_bytes:
                    self._fail('scan same stamp changed bytes')
                return  # Exact replay không làm mới receive age.
            received = self.now()
            self._record_receive_clock(received, self.ros_now())
            previous_view = self._reset_scan_view
            previous_token = self._physics_retention_token
            previous_window = self._r01a_reset_pair_window
            can_rebase = (self._r01a_reset_pair_window_enabled
                and not self._scan_view_poisoned
                and isinstance(previous_view, ResetScanView)
                and previous_view.lifecycle_identity is not None
                and previous_window is not None and previous_window[0] is previous_token)
            with self._scan_view_transition():
                transition_token = self._physics_retention_token
                self._put(self.scans, stamp, ReceivedScan(stamp, received, raw), 'scan')
            current_view = self._reset_scan_view
            if (can_rebase and self._physics_retention_token is transition_token
                    and self._r01a_reset_pair_window is previous_window
                    and isinstance(current_view, ResetScanView)
                    and (current_view.lifecycle_identity, current_view.barrier_ns,
                         current_view.scan_reset_stamp_ns) ==
                        (previous_view.lifecycle_identity, previous_view.barrier_ns,
                         previous_view.scan_reset_stamp_ns)):
                by_iteration = self._physics_pairs_by_iteration
                by_stamp = self._physics_pairs_by_stamp
                if (len(by_iteration) == len(self.physics_pairs) == len(by_stamp)
                        and all(by_iteration.get(pair.iteration) is pair
                                and by_stamp.get(pair.stamp_ns) is pair
                                for pair in previous_window[1])):
                    self._r01a_reset_pair_window = (transition_token, previous_window[1])

    def on_receipt(self, msg, *, received_ns=None, nonblocking=False):
        if not isinstance(msg, FinalIssuedCommandReceipt):
            self._fail('receipt generated type mismatch')
        # API object cũ chỉ có bản mã hóa cục bộ, không có wire DDS.
        return self._accept_receipt(msg, serialize_message(msg),
            received_ns=received_ns, nonblocking=nonblocking)

    def _on_receipt_wire(self, msg, wire, *, received_ns, nonblocking=False):
        """Kiểm bản giải mã trong FIFO, chỉ dùng dữ liệu từ chính wire gốc."""
        if type(wire) is not bytes or not wire or type(received_ns) is not int:
            self._fail('receipt DDS wire or receive timestamp missing')
        try:
            decoded = deserialize_message(wire, FinalIssuedCommandReceipt)
        except Exception:
            self._fail('receipt DDS wire invalid')
        if type(msg) is not FinalIssuedCommandReceipt or decoded != msg:
            self._fail('receipt DDS wire and message mismatch')
        return self._accept_receipt(decoded, wire,
            received_ns=received_ns, nonblocking=nonblocking)

    def _accept_receipt(self, msg, raw, *, received_ns, nonblocking):
        deferred_events = []
        lock_identity = {'final_publish_sequence':int(msg.final_publish_sequence),
            'source':int(msg.source), 'source_sequence':int(msg.sequence),
            'step_index':int(msg.step_index),
            'transition_id':str(msg.transition_id)}
        with self._timed_ingress_lock('receipt', lock_identity, nonblocking=nonblocking) as acquired:
            if nonblocking and not acquired:
                return RECEIPT_INGRESS_BUSY
            if msg.final_publish_sequence in self._receipt_bytes:
                if self._receipt_bytes[msg.final_publish_sequence] != raw:
                    self._fail('receipt same publication key changed bytes')
                return
            if (msg.final_publisher_instance_id != self.final_publisher_id or msg.header.frame_id != 'base_link'
                    or msg.final_publish_sequence <= self._last_receipt_sequence
                    or self.lifecycle is None or lifecycle_identity(msg) != lifecycle_identity(self.lifecycle)):
                self._fail('receipt publication source/order/context mismatch')
            published_ns = stamp_ns(msg.header.stamp)
            if published_ns < self._last_receipt_stamp_ns or published_ns > self.ros_now():
                self._fail('receipt source timestamp rollback or future')
            if received_ns is None:
                received_ns = self.now()
            if type(received_ns) is not int or received_ns > self.now():
                self._fail('receipt receive timestamp is invalid')
            self._record_receive_clock(received_ns, published_ns)
            is_policy = msg.source == msg.SOURCE_POLICY
            if msg.source not in (msg.SOURCE_POLICY, msg.SOURCE_SAFE_STOP):
                self._fail('receipt source not allowed in LOCAL_TRAINING')
            source = self.policy_source_id if is_policy else self.safe_stop_source_id
            values = (msg.final_command.linear.x, msg.final_command.linear.y, msg.final_command.angular.z)
            if (msg.source_instance_id != source or msg.sequence == 0
                    or not all(math.isfinite(v) for v in values)
                    or any((msg.final_command.linear.z, msg.final_command.angular.x, msg.final_command.angular.y))):
                self._fail('receipt source identity/twist invalid')
            expected = (policy_transition_identity(identity=lifecycle_identity(self.lifecycle),
                session_id=self.identity.session_id, source_instance_id=source,
                source_sequence=msg.sequence, step_index=msg.sequence).transition_id if is_policy else '')
            if (msg.transition_id != expected or msg.step_index != (msg.sequence if is_policy else 0)
                    or (not is_policy and any(values))):
                self._fail('receipt B1 transition identity or SAFE_STOP values mismatch')
            previous_sequence = self._last_receipt_sequence
            if previous_sequence > 0 and msg.final_publish_sequence > previous_sequence + 1:
                deferred_events.append(('RECEIPT_COALESCED_GAP', {
                    'previous_sequence': previous_sequence,
                    'accepted_sequence': msg.final_publish_sequence,
                    'missing_count': msg.final_publish_sequence - previous_sequence - 1,
                    'publisher_instance_id': msg.final_publisher_instance_id,
                    'steady_ns': self.now()}))
            self._retire_unjoinable_applications(
                accepted_receipt_sequence=msg.final_publish_sequence,
                publisher_instance_id=msg.final_publisher_instance_id,
                deferred_events=deferred_events)
            receipt = IssuedCommandReceiptView(stamp_ns(msg.header.stamp), msg.final_publisher_instance_id,
                msg.final_publish_sequence, ReceiptSource.POLICY if is_policy else ReceiptSource.SAFE_STOP,
                source, msg.sequence, msg.step_index, msg.transition_id, lifecycle_identity(self.lifecycle),
                self.identity.session_id, self.identity.config_hash, values, received_ns, 'base_link', True)
            revoked_pending_admission = (not is_policy and self.pending_ack is not None
                and self.admission_state == LocalTrainingSafetyInput.ADMISSION_POLICY_OPEN)
            if revoked_pending_admission:
                # Native SAFE_STOP receipt acceptance revokes the currently
                # bound POLICY admission token. Mirror that one-way transition
                # locally before publishing another Safety input; otherwise a
                # later fresh noisy sample can make Safety reselect the same
                # candidate with a token that native has already revoked.
                # Keep pending_ack for the in-flight B1 transaction identity;
                # the next inhibited input carries no POLICY permission.
                self.admission_state = LocalTrainingSafetyInput.ADMISSION_INHIBITED
                self.admission_publication_enabled = True
            self._last_receipt_sequence = msg.final_publish_sequence
            self._last_receipt_stamp_ns = published_ns
            self._receipt_bytes[msg.final_publish_sequence] = raw
            if len(self._receipt_bytes) > 128:
                self._receipt_bytes.popitem(last=False)
            self.receipts.append(receipt)
            self._receipt_views[msg.final_publish_sequence] = receipt
            if len(self._receipt_views) > 128:
                self._receipt_views.popitem(last=False)
            if msg.final_publish_sequence in self._unresolved_applications:
                pending = self._unresolved_applications.pop(msg.final_publish_sequence)
                self._resolve_application(receipt, *pending, deferred_events=deferred_events)
            deferred_events.append(('RECEIPT_RECEIVED', {'receipt_key': receipt.receipt_key,
                'received_ns': receipt.received_steady_ns, 'accepted_ns': self.now(),
                'message_cdr_hex': raw.hex()}))
            if revoked_pending_admission:
                deferred_events.append(('POLICY_ADMISSION_REVOKED_BY_SAFE_STOP', {
                    'receipt_key': receipt.receipt_key,
                    'pending_step_index': self.pending_ack.request.pending_step_index,
                    'pending_transition_id': self.pending_ack.request.pending_transition_id,
                    'steady_ns': self.now()}))
        for event, facts in deferred_events:
            self.emit(event, facts)
        return receipt

    def _retire_unjoinable_applications(self, *, accepted_receipt_sequence, publisher_instance_id,
            deferred_events=None):
        """Close native applications whose exact receipt is now unobservable.

        A later monotonic receipt proves that any still-unmatched lower key can
        no longer arrive through this ordered ingress. Keep the native status
        bytes and record the missing join explicitly, but do not create an
        application fact or let impossible joins fill the bounded pending map.
        B1 still requires the exact accepted receipt and native application.
        """
        stale_keys = [key for key in self._unresolved_applications
                      if key < accepted_receipt_sequence]
        for key in stale_keys:
            raw, received = self._unresolved_applications.pop(key)
            status_bytes = bytes(raw)
            event = ('NATIVE_APPLICATION_UNJOINABLE_RECEIPT_COALESCED', {
                'unmatched_final_publish_sequence': key,
                'accepted_receipt_sequence': accepted_receipt_sequence,
                'publisher_instance_id': publisher_instance_id,
                'status_received_ns': received,
                'retired_steady_ns': self.now(),
                'reason': 'monotonic receipt sequence advanced beyond application key',
                'counted_as_joined': False,
                'status_cdr_sha256': hashlib.sha256(status_bytes).hexdigest(),
                'status_cdr_hex': status_bytes.hex(),
            })
            if deferred_events is None:
                self.emit(*event)
            else:
                deferred_events.append(event)

    def bind_safety_publisher_gid(self, gid):
        """Pin endpoint DDS thực sau khi runner kiểm đúng một Safety publisher."""
        raw = bytes(gid)
        if not raw or not any(raw):
            self._fail('Safety publisher GID missing')
        with self.lock:
            if self._safety_publisher_gid is not None and raw != self._safety_publisher_gid:
                self._fail('Safety publisher endpoint changed')
            self._safety_publisher_gid = raw
            self.emit('SAFETY_ENDPOINT_BOUND', {'publisher_gid_hex': raw.hex(), 'steady_ns': self.now()})

    def publish_safety_state(self, msg, *, publish, source_instance_id):
        """Giữ biên nhận DDS sau publish thật và ghi nhận provenance."""
        started_ns = time.monotonic_ns()
        prepared = self._prepare_safety_publication(msg, source_instance_id=source_instance_id)
        preparation_completed_ns = time.monotonic_ns()
        with self._safety_publication_lock:
            publication_lock_started_ns = time.monotonic_ns()
            publish(msg)
            publish_completed_ns = time.monotonic_ns()
            event_facts, lock_timing = self._record_safety_publication(
                msg, source_instance_id=source_instance_id, prepared=prepared)
            publication_lock_completed_ns = time.monotonic_ns()
        completed_ns = time.monotonic_ns()
        if completed_ns - started_ns >= 5_000_000:
            try:
                self.emit('SAFETY_STATE_PUBLICATION_SERIALIZATION_HOLD', {
                    'serialization_work_ns':preparation_completed_ns-started_ns,
                    'publication_lock_hold_ns':publication_lock_completed_ns-publication_lock_started_ns,
                    'publish_duration_ns':publish_completed_ns-publication_lock_started_ns,
                    'total_duration_ns':completed_ns-started_ns,
                    'started_ns':started_ns,
                    'publication_lock_started_ns':publication_lock_started_ns,
                    'publish_started_ns':publication_lock_started_ns,
                    'completed_ns':completed_ns,
                    'shared_ingress_lock_held_during_publish':False,
                    'thread_name':threading.current_thread().name,
                    'thread_native_id':threading.get_native_id(),
                })
            except BaseException:
                pass
        if lock_timing is not None:
            self.emit('INGRESS_LOCK_TIMING', lock_timing)
        self.emit('SAFETY_PUBLICATION_BOUND', event_facts)

    def _prepare_safety_publication(self, msg, *, source_instance_id):
        from mecanum_nav_rl_interfaces.msg import SafetyState
        import hashlib
        if (not isinstance(msg, SafetyState) or self._safety_publisher_gid is None
                or source_instance_id != self.safe_stop_source_id or msg.header.frame_id != 'base_link'):
            self._fail('Safety publication producer identity/frame mismatch')
        # CDR/semantic serialization and hashing can take tens of milliseconds
        # under load. Prepare it before either shared ingress or callback lock.
        raw, semantic = serialize_message(msg), safety_payload_bytes(msg)
        return {
            'semantic':semantic,
            'semantic_digest':hashlib.sha256(semantic).hexdigest(),
            'raw_digest':hashlib.sha256(raw).hexdigest(),
            'raw_hex':raw.hex(),
        }

    def _record_safety_publication(self, msg, *, source_instance_id, prepared):
        digest = prepared['semantic_digest']
        publisher_gid = self._safety_publisher_gid
        published_ns = self.now()
        identity = {'source_instance_id':int(source_instance_id),
            'stamp_ns':stamp_ns(msg.header.stamp)}
        wait_started_ns = time.monotonic_ns()
        self.lock.acquire()
        acquired_ns = time.monotonic_ns()
        try:
            if digest not in self._safety_publications:
                self._safety_publications[digest] = (prepared['semantic'], published_ns)
            if len(self._safety_publications) > 128:
                self._safety_publications.popitem(last=False)
            registered_ns = self._safety_publications[digest][1]
        finally:
            released_ns = time.monotonic_ns()
            self.lock.release()
        wait_ns, hold_ns = acquired_ns-wait_started_ns, released_ns-acquired_ns
        lock_timing = None
        if wait_ns >= 5_000_000 or hold_ns >= 5_000_000:
            lock_timing = {
                'section':'safety_publication_registration','identity':identity,
                'lock_wait_started_ns':wait_started_ns,'lock_acquired_ns':acquired_ns,
                'lock_released_ns':released_ns,'lock_wait_ns':wait_ns,'lock_hold_ns':hold_ns,
                'thread_name':threading.current_thread().name,
                'thread_native_id':threading.get_native_id(),
            }
        event_facts = {'semantic_payload_sha256': digest,
            'payload_encoding':'SafetyState full fields canonical JSON/v1',
            'payload_sha256':prepared['raw_digest'],'message_cdr_hex':prepared['raw_hex'],
            'source_instance_id': source_instance_id, 'publisher_gid_hex': publisher_gid.hex(),
            'published_ns':registered_ns}
        return event_facts, lock_timing

    def register_safety_publication(self, msg, *, source_instance_id):
        """Biên producer nội bộ sau publish thật; không dùng metadata GID không có ở Jazzy."""
        prepared = self._prepare_safety_publication(msg, source_instance_id=source_instance_id)
        event_facts, lock_timing = self._record_safety_publication(
            msg, source_instance_id=source_instance_id, prepared=prepared)
        if lock_timing is not None:
            self.emit('INGRESS_LOCK_TIMING', lock_timing)
        self.emit('SAFETY_PUBLICATION_BOUND', event_facts)

    def on_safety_state(self, msg, *, r01a_cdr_snapshot=False):
        from mecanum_nav_rl_interfaces.msg import SafetyState
        import hashlib
        # Serialize the DDS callback against its producer receipt, without
        # holding the shared physics-ingress lock across a potentially blocking
        # publisher call.
        with self._safety_publication_lock:
            if not isinstance(msg, SafetyState):
                self._fail('Safety state generated type mismatch')
            # Chuẩn bị bytes và snapshot đầu trước khi lấy khóa physics.
            raw, semantic = serialize_message(msg), safety_payload_bytes(msg)
            digest = hashlib.sha256(semantic).hexdigest()
            if (r01a_cdr_snapshot and type(msg) is SafetyState
                    and '\x00' not in msg.header.frame_id
                    and all('\x00' not in reason for reason in msg.intervention_reasons)):
                snapshot = deserialize_message(raw, SafetyState)
                history_snapshot = deserialize_message(raw, SafetyState)
                if snapshot != msg or history_snapshot != msg:
                    raise ValueError('SafetyState CDR snapshot does not match source')
            else:
                snapshot = copy.deepcopy(msg)
                history_snapshot = copy.deepcopy(msg)
            payload_sha256, raw_hex = hashlib.sha256(raw).hexdigest(), raw.hex()
            with self._timed_ingress_lock('safety_state', {
                    'stamp_ns':stamp_ns(msg.header.stamp)}):
                publication = self._safety_publications.get(digest)
                if publication is None or publication[0] != semantic:
                    self._fail('Safety state has no matching actual producer publication')
                if digest == self._last_safety_payload:
                    return  # DDS replay không làm mới receive time.
                self.safety_state, self.safety_received_ns = snapshot, self.now()
                self._record_receive_clock(self.safety_received_ns, self.ros_now())
                self.safety_states.append((stamp_ns(msg.header.stamp),
                                           self.safety_received_ns,
                                           history_snapshot))
                self._last_safety_payload = digest
                event_facts = {'semantic_payload_sha256': digest,
                    'payload_encoding':'SafetyState full fields canonical JSON/v1',
                    'payload_sha256':payload_sha256,'message_cdr_hex':raw_hex,
                    'published_ns': publication[1], 'received_ns': self.safety_received_ns}
        # Evidence output can perform filesystem or serialization work. Keep
        # it outside both ingress and producer-serialization locks so a slow
        # sink cannot delay physics callbacks or the next Safety publication.
        self.emit('SAFETY_STATE_RECEIVED', event_facts)

    def _record_application(self, status, raw, received, deferred_events=None):
        if not status.applied_receipt_valid:
            if any((status.applied_final_publisher_instance_id, status.applied_final_publish_sequence,
                    status.applied_physics_iteration, stamp_ns(status.applied_sim_stamp))):
                self._fail('invalid native application carries nonzero proof fields')
            return
        key = status.applied_final_publish_sequence
        if (status.local_zero_override or status.applied_final_publisher_instance_id != self.final_publisher_id
                or key == 0 or status.applied_physics_iteration != status.physics_iteration
                or stamp_ns(status.applied_sim_stamp) != stamp_ns(status.header.stamp)):
            self._fail('native application identity/timestamp/override mismatch')
        if key <= self._last_applied_sequence or key in self._application_bytes:
            self._fail('same publication key applied more than once')
        self._last_applied_sequence = key
        self._application_bytes[key] = raw
        self._application_received_ns[key] = received
        if len(self._application_bytes) > 128:
            expired, _ = self._application_bytes.popitem(last=False)
            self._application_received_ns.pop(expired, None)
        if key in self._receipt_views:
            self._resolve_application(self._receipt_views[key], raw, received,
                deferred_events=deferred_events)
        else:
            if len(self._unresolved_applications) >= self.CAPACITY:
                self._fail('native application waiting for receipt overflow')
            self._unresolved_applications[key] = (raw, received)

    def _resolve_application(self, receipt, raw, received, *, deferred_events=None):
        from rclpy.serialization import deserialize_message
        status = deserialize_message(raw, SimulationContactState)
        if (lifecycle_identity(status) != receipt.lifecycle
                or stamp_ns(status.applied_sim_stamp) < receipt.publish_stamp_ns):
            self._fail('native application does not join actual receipt context/stamp')
        notify_application = getattr(self, 'application_ready_callback', None)
        if callable(notify_application):
            probe_start = getattr(self.lock, 'begin_application_notify', None)
            probe_end = getattr(self.lock, 'end_application_notify', None)
            started = probe_start() if callable(probe_start) and callable(probe_end) else None
            success = False
            try:
                notify_application(receipt.final_publish_sequence, received)
                success = True
            finally:
                if started is not None:
                    probe_end(started, publisher_id=receipt.final_publisher_instance_id,
                        sequence=receipt.final_publish_sequence, received_ns=received, success=success)
        data = {'source_instance_id': receipt.source_instance_id, 'source_sequence': receipt.source_sequence,
            'step_index': receipt.step_index, 'transition_id': receipt.transition_id,
            'publisher_instance_id': receipt.final_publisher_instance_id,
            'publish_sequence': receipt.final_publish_sequence,
            'identity': [receipt.lifecycle.episode_generation, receipt.lifecycle.reset_epoch, receipt.lifecycle.runtime_generation],
            'iteration': status.applied_physics_iteration, 'stamp_ns': stamp_ns(status.applied_sim_stamp),
            'status_received_ns': received, 'steady_ns': self.now(), 'status_cdr_hex': raw.hex()}
        events = [('NATIVE_APPLICATION_JOINED', data)]
        if receipt.source is ReceiptSource.POLICY:
            events.append(('policy_backend_applied', data))
        if deferred_events is None:
            for event, facts in events:
                self.emit(event, facts)
        else:
            deferred_events.extend(events)

    def application_for_receipt(self, receipt, *, nonblocking=False):
        """Return retained exact native application evidence for one receipt key.

        ``backend_state`` is a latest-value view and can advance past a valid
        SAFE_STOP application before an asyncio waiter runs. This lookup uses
        the immutable receipt-keyed CDR captured by ``_record_application``;
        it does not infer application from a later watermark.
        """
        from rclpy.serialization import deserialize_message
        from mecanum_nav_rl_interfaces.msg import FinalIssuedCommandReceipt, SimulationContactState
        from mecanum_nav_rl.core.issued_command_cutoff import ReceiptSource

        expected_view = expected_raw = None
        if isinstance(receipt, FinalIssuedCommandReceipt):
            # FinalPublicationView deserializes the exact retained CDR. Join
            # that generated message to the immutable scalar view by fields;
            # reserializing can change CDR padding and is not source evidence.
            key = receipt.final_publish_sequence
            if nonblocking:
                if not self.lock.acquire(blocking=False):
                    return None
                try:
                    retained_view = self._receipt_views.get(key)
                    retained_raw = self._receipt_bytes.get(key)
                finally:
                    self.lock.release()
            else:
                with self.lock:
                    retained_view = self._receipt_views.get(key)
                    retained_raw = self._receipt_bytes.get(key)
            if retained_raw is None or retained_view is None:
                return None
            source = {FinalIssuedCommandReceipt.SOURCE_POLICY: ReceiptSource.POLICY,
                FinalIssuedCommandReceipt.SOURCE_SAFE_STOP: ReceiptSource.SAFE_STOP}.get(
                    receipt.source)
            try:
                identity = lifecycle_identity(receipt)
                values = (receipt.final_command.linear.x, receipt.final_command.linear.y,
                    receipt.final_command.angular.z)
                matches = (stamp_ns(receipt.header.stamp) == retained_view.publish_stamp_ns
                    and receipt.final_publisher_instance_id == retained_view.final_publisher_instance_id
                    and receipt.final_publish_sequence == retained_view.final_publish_sequence
                    and source is retained_view.source
                    and receipt.source_instance_id == retained_view.source_instance_id
                    and receipt.sequence == retained_view.source_sequence
                    and receipt.step_index == retained_view.step_index
                    and receipt.transition_id == retained_view.transition_id
                    and identity == retained_view.lifecycle
                    and receipt.header.frame_id == retained_view.frame_id
                    and values == retained_view.final_command
                    and receipt.final_command.linear.z == 0.0
                    and receipt.final_command.angular.x == 0.0
                    and receipt.final_command.angular.y == 0.0)
            except (AttributeError, TypeError, ValueError):
                return None
            if not matches:
                return None
            expected_view, expected_raw = retained_view, retained_raw
            receipt = retained_view
        elif not isinstance(receipt, IssuedCommandReceiptView):
            return None
        if nonblocking:
            if not self.lock.acquire(blocking=False):
                return None
            try:
                if (expected_view is not None and
                        (self._receipt_views.get(receipt.final_publish_sequence) is not expected_view
                         or self._receipt_bytes.get(receipt.final_publish_sequence) != expected_raw)):
                    return None
                raw = self._application_bytes.get(receipt.final_publish_sequence)
                received = self._application_received_ns.get(receipt.final_publish_sequence)
                lifecycle = self.lifecycle
            finally:
                self.lock.release()
        else:
            with self.lock:
                raw = self._application_bytes.get(receipt.final_publish_sequence)
                received = self._application_received_ns.get(receipt.final_publish_sequence)
                lifecycle = self.lifecycle
        if raw is None or type(received) is not int or lifecycle is None:
            return None
        state = deserialize_message(raw, SimulationContactState)
        receipt_stamp = receipt.publish_stamp_ns
        state_stamp = stamp_ns(state.header.stamp)
        applied_stamp = stamp_ns(state.applied_sim_stamp)
        if (receipt.source is not ReceiptSource.SAFE_STOP
                or receipt.final_publisher_instance_id != self.final_publisher_id
                or receipt.source_instance_id != self.safe_stop_source_id
                or receipt.step_index != 0 or receipt.transition_id != ''
                or any(receipt.final_command)
                or receipt.lifecycle != lifecycle_identity(lifecycle)
                or receipt.session_id != self.identity.session_id
                or receipt.ingress_config_hash != self.identity.config_hash
                or state.session_id != self.identity.session_id
                or state.config_hash != self.identity.config_hash
                or state.backend_instance_id != self.identity.backend_instance_id
                or lifecycle_identity(state) != receipt.lifecycle
                or not state.applied_receipt_valid or state.local_zero_override
                or state.fault_flags != 0 or state.paused
                or state.applied_final_publisher_instance_id != self.final_publisher_id
                or state.applied_final_publish_sequence != receipt.final_publish_sequence
                or state.applied_physics_iteration == 0
                or state.applied_physics_iteration != state.physics_iteration
                or applied_stamp != state_stamp or applied_stamp < receipt_stamp):
            return None
        return {'state': state, 'received_ns': received}

    def policy_application_for_receipt(self, receipt):
        """Return exact native application evidence for a POLICY publication.

        This stays separate from ``application_for_receipt``, which proves a
        SAFE_STOP zero application for reset and cleanup paths. R02g must also
        drain the last POLICY output before testing its close routes; that
        lookup joins the POLICY receipt and retained native status bytes
        without weakening the SAFE_STOP validator.
        """
        from rclpy.serialization import deserialize_message
        from mecanum_nav_rl_interfaces.msg import FinalIssuedCommandReceipt, SimulationContactState
        from mecanum_nav_rl.core.issued_command_cutoff import ReceiptSource

        if not isinstance(receipt, FinalIssuedCommandReceipt):
            return None
        key = receipt.final_publish_sequence
        with self.lock:
            retained_view = self._receipt_views.get(key)
            retained_raw = self._receipt_bytes.get(key)
        if retained_raw is None or retained_view is None:
            return None
        try:
            identity = lifecycle_identity(receipt)
            values = (receipt.final_command.linear.x, receipt.final_command.linear.y,
                receipt.final_command.angular.z)
            matches = (stamp_ns(receipt.header.stamp) == retained_view.publish_stamp_ns
                and receipt.final_publisher_instance_id == retained_view.final_publisher_instance_id
                and receipt.final_publish_sequence == retained_view.final_publish_sequence
                and receipt.source == FinalIssuedCommandReceipt.SOURCE_POLICY
                and retained_view.source is ReceiptSource.POLICY
                and receipt.source_instance_id == retained_view.source_instance_id
                and receipt.sequence == retained_view.source_sequence
                and receipt.step_index == retained_view.step_index
                and receipt.transition_id == retained_view.transition_id
                and identity == retained_view.lifecycle
                and receipt.header.frame_id == retained_view.frame_id
                and values == retained_view.final_command
                and receipt.final_command.linear.z == 0.0
                and receipt.final_command.angular.x == 0.0
                and receipt.final_command.angular.y == 0.0)
        except (AttributeError, TypeError, ValueError):
            return None
        if (not matches or receipt.source_instance_id != self.policy_source_id
                or receipt.step_index <= 0 or not receipt.transition_id
                or receipt.header.frame_id != 'base_link'):
            return None
        with self.lock:
            raw = self._application_bytes.get(key)
            received = self._application_received_ns.get(key)
            lifecycle = self.lifecycle
        if raw is None or type(received) is not int or lifecycle is None:
            return None
        state = deserialize_message(raw, SimulationContactState)
        receipt_stamp = retained_view.publish_stamp_ns
        state_stamp = stamp_ns(state.header.stamp)
        applied_stamp = stamp_ns(state.applied_sim_stamp)
        if (lifecycle_identity(state) != retained_view.lifecycle
                or retained_view.lifecycle != lifecycle_identity(lifecycle)
                or retained_view.session_id != self.identity.session_id
                or retained_view.ingress_config_hash != self.identity.config_hash
                or state.session_id != self.identity.session_id
                or state.config_hash != self.identity.config_hash
                or state.backend_instance_id != self.identity.backend_instance_id
                or not state.applied_receipt_valid or state.local_zero_override
                or state.fault_flags != 0 or state.paused
                or state.applied_final_publisher_instance_id != receipt.final_publisher_instance_id
                or state.applied_final_publish_sequence != key
                or state.applied_physics_iteration == 0
                or state.applied_physics_iteration != state.physics_iteration
                or applied_stamp != state_stamp or applied_stamp < receipt_stamp):
            return None
        return {'state': state, 'received_ns': received}

    def receipt_for_publication_sequence(self, sequence):
        """Return the exact immutable ingress receipt view for a publication key."""
        with self.lock:
            return self._receipt_views.get(sequence)

    def begin_pause_transition(self, *, final_sequence, deadline_ns):
        """Khoanh vùng oracle cùng stamp, chỉ trong giao dịch pause đang chờ ACK."""
        with self.lock:
            life = self.lifecycle
            if (self.fault or self._pause_transition is not None or life is None
                    or life.barrier_state != life.BARRIER_NON_READY or life.motion_permitted
                    or self.pending_ack is not None or self.admission_publication_enabled
                    or type(final_sequence) is not int or final_sequence <= 0
                    or type(deadline_ns) is not int or deadline_ns <= self.now()):
                self._fail('pause transition lacks inhibited fence context')
            self._pause_transition = {'fence': final_sequence, 'deadline_ns': deadline_ns,
                'lifecycle': lifecycle_identity(life), 'quarantined': None, 'confirmed': False}

    def _quarantine_pause_oracle(self, msg, raw, received):
        from rclpy.serialization import deserialize_message
        from nav_msgs.msg import Odometry
        pending = self._pause_transition
        if pending is None:
            return False
        if self.lifecycle is None or lifecycle_identity(self.lifecycle) != pending['lifecycle']:
            return False
        # A paused world can publish a final same-stamp zero-twist oracle after
        # the pause ACK deadline. Quarantine that raw replay while the exact
        # pause transaction is still pending; it must never refresh a sample
        # or make the expired transaction successful. Confirmation remains
        # deadline-bound in confirm_pause_transition().
        if not pending['confirmed'] and received >= pending['deadline_ns']:
            state = self.backend_state
            if state is None or not state.paused:
                return False
        previous = deserialize_message(self._last_gt_bytes, Odometry)
        values = (msg.twist.twist.linear.x, msg.twist.twist.linear.y, msg.twist.twist.linear.z,
                  msg.twist.twist.angular.x, msg.twist.twist.angular.y, msg.twist.twist.angular.z)
        if (message_to_ordereddict(msg.pose) != message_to_ordereddict(previous.pose)
                or list(msg.twist.covariance) != list(previous.twist.covariance)
                or any(v != 0.0 for v in values)):
            return False
        old = pending['quarantined']
        if old is not None and message_to_ordereddict(deserialize_message(old['raw'], Odometry)) != message_to_ordereddict(msg):
            return False
        pending['quarantined'] = {'stamp': stamp_ns(msg.header.stamp), 'raw': raw, 'received_ns': received}
        self.emit('PAUSE_ORACLE_QUARANTINED', {'source_stamp_ns': stamp_ns(msg.header.stamp),
            'received_ns': received, 'previous_cdr_hex': self._last_gt_bytes.hex(), 'current_cdr_hex': raw.hex()})
        return True

    def confirm_pause_transition(self, ack):
        """Chỉ giải tỏa sau ACK APPLIED đã bind fence; không tạo mẫu hoặc refresh tuổi."""
        with self.lock:
            pending = self._pause_transition
            req, res = self._check_ack(ack, Control.Request.OP_PREPARE_RESET_PAUSE)
            if (pending is None or pending['confirmed'] or self.now() >= pending['deadline_ns']
                    or lifecycle_identity(self.lifecycle) != pending['lifecycle']
                    or req.final_publisher_instance_id != self.final_publisher_id
                    or req.pause_fence_final_publish_sequence != pending['fence']
                    or req.lifecycle_sequence != self.lifecycle.sequence
                    or req.barrier_stamp != self.lifecycle.barrier_stamp
                    or not 0 < req.pause_enter_budget_ms <= 100):
                self._fail('pause transition ACK does not match pinned fence')
            sample = pending['quarantined']
            if sample is not None and stamp_ns(res.applied_sim_stamp) != sample['stamp']:
                self._fail('pause transition oracle does not match applied stamp')
            pending['confirmed'] = True
            self.emit('PAUSE_ORACLE_CONFIRMED', {'request_sequence': req.request_sequence,
                'applied_stamp_ns': stamp_ns(res.applied_sim_stamp), 'quarantined': sample is not None,
                'steady_ns': self.now()})

    def begin_pose_mutation(self, ack):
        """Chỉ cho raw oracle cùng paused stamp trong đúng reset native đã APPLIED.

        Không tạo noisy sample, iteration hoặc stamp mới cho dữ liệu này. Sau
        clock advance đầu tiên permit hết hiệu lực; rollback vẫn luôn fault.
        """
        with self.lock:
            req, res = self._check_ack(ack, Control.Request.OP_PREPARE_RESET_PAUSE)
            state = self.backend_state
            if (self._pose_mutation is not None or self.lifecycle.barrier_state != self.lifecycle.BARRIER_NON_READY
                    or self.lifecycle.motion_permitted or state is None or not state.paused
                    or not state.actuator_inhibited or state.fault_flags
                    or lifecycle_identity(state) != lifecycle_identity(self.lifecycle)
                    or req.final_publisher_instance_id != self.final_publisher_id
                    or req.pause_fence_final_publish_sequence == 0 or not 0 < req.pause_enter_budget_ms <= 100
                    or req.lifecycle_sequence != self.lifecycle.sequence
                    or req.barrier_stamp != self.lifecycle.barrier_stamp):
                self._fail('pose mutation has no matching paused/inhibited native ownership')
            self._pose_mutation = req.request_sequence
            self._paused_pose_raw = None
            self.emit('RESET_POSE_MUTATION_ARMED', {'native_pause_request_sequence': req.request_sequence,
                'pause_ack_observed_ns': ack.observed_steady_ns, 'steady_ns': self.now()})
