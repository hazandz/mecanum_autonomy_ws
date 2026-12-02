"""Opt-in, diagnostic-only observer for backend heartbeat timestamps.

Imports in this module do not initialize ROS or load the native writer. Those
side effects occur only after an explicit supervisor start request.
"""
from __future__ import annotations

import argparse
import asyncio
import ctypes
import hashlib
import importlib.util
import json
import os
import stat
import sys
import threading
import time
from collections.abc import Mapping
from pathlib import Path
from types import SimpleNamespace

HEARTBEAT_THRESHOLD_NS = 1_000_000_000
TRACE_CAPACITY = 524288
HEADER_SIZE = 320
RECORD_SIZE = 96
TRACE_DATA_KIND = 2
EVENT_CALLBACK_ENTRY = 6
EVENT_STATUS_VALIDATION = 7
EVENT_HEARTBEAT_CHECK = 8
EVENT_SEQUENCE_RESULT = 9
EVENT_STATUS_BASELINE = 10
SEQUENCE_DUPLICATE = 1
SEQUENCE_OUT_OF_ORDER = 2
WORKER_MODULE = (
    'mecanum_nav_bringup.local_training_heartbeat_trace_observer'
)
WORKER_FRAME_PREFIX = 'HBTRACE_CONTROL '
WORKER_MAX_FRAME_BYTES = 4096


def clock_context():
    """Fingerprint monotonic boot and time-namespace context."""
    from pathlib import Path

    boot_id = Path('/proc/sys/kernel/random/boot_id').read_text().strip()
    namespace = os.stat('/proc/self/ns/time')
    offsets = Path('/proc/self/timens_offsets').read_text()
    material = (
        f'{boot_id}|{namespace.st_dev}|{namespace.st_ino}|{offsets}'
    ).encode('ascii')
    return {
        'clock': 'CLOCK_MONOTONIC',
        'provenance': hashlib.sha256(material).hexdigest(),
        'boot_id': boot_id,
        'time_namespace_device': namespace.st_dev,
        'time_namespace_inode': namespace.st_ino,
        'time_namespace_offsets': offsets,
        'clock_resolution_ns': int(
            time.clock_getres(time.CLOCK_MONOTONIC) * 1_000_000_000
        ),
        'clock_error_bound_ns': None,
    }


def prepare_trace_pair(directory, *, collection_id):
    """Prepare two exclusive no-follow files in an existing 0700 directory."""
    directory = Path(directory)
    if (
        not directory.is_absolute()
        or directory.resolve(strict=True) != directory.absolute()
    ):
        raise ValueError('trace directory path must not traverse symlinks')
    info = directory.stat(follow_symlinks=False)
    if (
        not stat.S_ISDIR(info.st_mode)
        or info.st_uid != os.geteuid()
        or stat.S_IMODE(info.st_mode) != 0o700
    ):
        raise ValueError('trace directory must be an owned 0700 directory')
    if not collection_id or len(collection_id.encode('ascii')) > 36:
        raise ValueError('collection id must be 1..36 ASCII bytes')
    files = []
    for role in ('backend', 'observer'):
        path = directory / f'{role}.hbtrace'
        fd = os.open(
            path, os.O_CREAT | os.O_EXCL | os.O_RDWR | os.O_NOFOLLOW
            | os.O_CLOEXEC, 0o600,
        )
        try:
            os.fchmod(fd, 0o600)
            trace_size = HEADER_SIZE + TRACE_CAPACITY * RECORD_SIZE
            os.ftruncate(fd, trace_size)
            # The native producer and observer append through shared mmap while
            # Gazebo is running. Reserve every backing block now so a sparse
            # file's first-touch allocation cannot stall a runtime callback.
            os.posix_fallocate(fd, 0, trace_size)
            info = os.fstat(fd)
            if (
                not stat.S_ISREG(info.st_mode)
                or info.st_uid != os.geteuid()
                or stat.S_IMODE(info.st_mode) != 0o600
                or info.st_nlink != 1
            ):
                raise ValueError('trace file identity or mode invalid')
            files.append({
                'role': role, 'path': str(path), 'device': info.st_dev,
                'inode': info.st_ino, 'size': info.st_size,
            })
        finally:
            os.close(fd)
    return tuple(files)


def _load_api(library_path):
    library = ctypes.CDLL(str(Path(library_path).resolve(strict=True)))
    writer = ctypes.c_void_p
    library.hbtrace_open_path.argtypes = [
        ctypes.c_char_p, ctypes.c_uint64, ctypes.c_uint64, ctypes.c_uint32,
        ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint64, ctypes.c_char_p,
        ctypes.c_char_p, ctypes.c_char_p, ctypes.c_char_p, ctypes.c_char_p,
    ]
    library.hbtrace_open_path.restype = writer
    library.hbtrace_append.argtypes = [
        writer, ctypes.c_uint32, ctypes.c_uint64, ctypes.c_uint64,
        ctypes.POINTER(ctypes.c_ubyte), ctypes.c_size_t,
    ]
    library.hbtrace_append.restype = ctypes.c_int
    library.hbtrace_close.argtypes = [writer]
    library.hbtrace_close.restype = None
    library.hbtrace_clock_monotonic_ns.argtypes = []
    library.hbtrace_clock_monotonic_ns.restype = ctypes.c_uint64
    return library


def measure_clock_domain_certificate(
    library_path, *, sample_count=8, api_loader=_load_api,
    python_clock_ns=None,
):
    """Check C/Python clock agreement without claiming an error bound."""
    if type(sample_count) is not int or not 3 <= sample_count <= 32:
        raise ValueError('clock certificate sample count must be 3..32')
    path = Path(library_path).resolve(strict=True)
    binary_sha256 = hashlib.sha256(path.read_bytes()).hexdigest()
    api = api_loader(path)
    python_clock_ns = python_clock_ns or (
        lambda: time.clock_gettime_ns(time.CLOCK_MONOTONIC)
    )
    samples = []
    for _ in range(sample_count):
        before = python_clock_ns()
        native = int(api.hbtrace_clock_monotonic_ns())
        after = python_clock_ns()
        if (type(before) is not int or type(after) is not int
                or before < 0 or after < before
                or native < before or native > after):
            raise ValueError('native clock sample is outside Python bracket')
        samples.append({
            'python_before_ns': before, 'native_ns': native,
            'python_after_ns': after,
        })
    context = clock_context()
    return {
        'schema_id': 'b2_clock_domain_check/v1',
        'clock': 'CLOCK_MONOTONIC', 'provenance': context['provenance'],
        'boot_id': context['boot_id'],
        'time_namespace_device': context['time_namespace_device'],
        'time_namespace_inode': context['time_namespace_inode'],
        'time_namespace_offsets': context['time_namespace_offsets'],
        'source': 'hbtrace_clock_monotonic_ns',
        'method': 'python_bracket_around_native_read',
        'binary_sha256': binary_sha256, 'samples': samples,
        'observed_max_bracket_width_ns': max(
            item['python_after_ns'] - item['python_before_ns']
            for item in samples
        ),
    }


def _load_ros_observer_types():
    """Import ROS types after the explicit start request, without initializing ROS."""
    from rclpy.context import Context
    from rclpy.executors import SingleThreadedExecutor
    from rclpy.node import Node
    from mecanum_nav_rl_interfaces.msg import SimulationContactState
    return Context, SingleThreadedExecutor, Node, SimulationContactState


class LocalTrainingHeartbeatTraceObserver:
    """Own one optional rclpy subscription and one observer trace writer."""

    def __init__(
        self, *, plan, trace_file, collection_id, clock_provenance,
        library_path, api_loader=_load_api, ready_timeout_s=1.0,
    ):
        """Bind the plan and lazy native API loader for an opt-in observer."""
        self.plan = plan
        self.trace_file = dict(trace_file)
        self.collection_id = collection_id
        self.clock_provenance = clock_provenance
        self.library_path = library_path
        self.api_loader = api_loader
        self.ready_timeout_s = ready_timeout_s
        self._lock = threading.Lock()
        self._ready = threading.Event()
        self._thread = None
        self._stop = threading.Event()
        self._api = None
        self._writer = None
        self._writer_was_opened = False
        self._end_written = False
        self._handle_closed = False
        self._writer_closed = False
        self._context = None
        self._node = None
        self._executor = None
        self._timer = None
        self._backend_id = None
        self._readiness_backend_id = None
        self._ros_domain_id = None
        self._last_accepted_ns = None
        self._last_accepted_sequence = None
        self._expired_recorded = False
        self._errors = []
        self._started = False
        self._joined = False
        self._startup_succeeded = False
        self._startup_phase = 'thread_start'
        self._ros_types = None

    def start(self):
        """Load the pinned native API and start an isolated executor thread."""
        if self._started:
            raise RuntimeError('heartbeat observer already started')
        self._started = True
        environment = getattr(self.plan, 'environment', None)
        domain = environment.get('ROS_DOMAIN_ID') if isinstance(
            environment, Mapping,
        ) else None
        try:
            if (not isinstance(domain, str) or not domain.isascii()
                    or not domain.isdecimal()):
                raise ValueError('ROS_DOMAIN_ID is missing or invalid')
            self._ros_domain_id = int(domain)
            if not 0 <= self._ros_domain_id <= 232:
                raise ValueError('ROS_DOMAIN_ID is outside supported range')
        except (ValueError, TypeError) as error:
            self._append_error(f'launch_domain:{error}')
            self._ready.set()
            self._joined = True
            return False
        try:
            self._api = self.api_loader(self.library_path)
        except BaseException as error:
            self._append_error(f'native_library:{type(error).__name__}')
            self._ready.set()
            self._joined = True
            return False
        try:
            self._ros_types = _load_ros_observer_types()
        except BaseException as error:
            self._append_error(f'observer_import:{type(error).__name__}')
            self._ready.set()
            self._joined = True
            return False
        self._thread = threading.Thread(
            target=self._thread_main, name='b2-heartbeat-trace', daemon=False,
        )
        self._thread.start()
        if not self._ready.wait(max(0.0, self.ready_timeout_s)):
            self._append_error('observer_startup_timeout')
            self._append_error(f'observer_startup_phase:{self._startup_phase}')
            self._stop.set()
            if self._context is not None and self._context.ok():
                try:
                    self._context.shutdown()
                except BaseException as error:
                    self._append_error(
                        f'observer_startup_stop:{type(error).__name__}'
                    )
            self._thread.join(max(0.0, self.ready_timeout_s))
            if not self._thread.is_alive():
                self._joined = True
            else:
                self._append_error('observer_thread_residue_unknown')
            return False
        if not self._startup_succeeded or not self._thread.is_alive():
            self.stop(timeout_s=max(0.0, self.ready_timeout_s))
            return False
        return True

    def _thread_main(self):
        try:
            self._startup_phase = 'imports'
            Context, SingleThreadedExecutor, Node, SimulationContactState = (
                self._ros_types or _load_ros_observer_types())

            self._startup_phase = 'context_create'
            self._context = Context()
            self._startup_phase = 'context_init'
            self._context.init(args=None, domain_id=self._ros_domain_id)
            self._startup_phase = 'node_create'
            self._node = Node(
                'b2_heartbeat_trace_observer', context=self._context,
            )
            self._startup_phase = 'executor_create'
            self._executor = SingleThreadedExecutor(context=self._context)
            self._executor.add_node(self._node)
            self._startup_phase = 'subscription_create'
            self._node.create_subscription(
                SimulationContactState,
                '/mecanum/local_training/backend_state',
                self._on_status, 50,
            )
            self._startup_phase = 'timer_create'
            self._timer = self._node.create_timer(0.05, self._check_heartbeat)
            self._startup_phase = 'ready'
            self._startup_succeeded = True
            self._ready.set()
            while not self._stop.is_set() and self._context.ok():
                self._executor.spin_once(timeout_sec=0.05)
        except BaseException as error:
            if not self._ready.is_set():
                self._startup_succeeded = False
            self._append_error(f'observer_loop:{type(error).__name__}')
            self._ready.set()
        finally:
            try:
                self._close_writer()
            except BaseException as error:
                self._append_error(
                    f'trace_writer_close:{type(error).__name__}'
                )
            if self._executor is not None:
                try:
                    self._executor.shutdown(timeout_sec=0.1)
                except BaseException as error:
                    self._append_error(
                        f'executor_shutdown:{type(error).__name__}'
                    )
            if self._node is not None:
                try:
                    self._node.destroy_node()
                except BaseException as error:
                    self._append_error(f'node_destroy:{type(error).__name__}')
            if self._context is not None and self._context.ok():
                try:
                    self._context.shutdown()
                except BaseException as error:
                    self._append_error(
                        f'context_shutdown:{type(error).__name__}'
                    )

    def _append_error(self, message):
        with self._lock:
            if len(self._errors) < 32:
                self._errors.append(str(message)[:160])

    def _clock(self):
        if self._api is None:
            return 0
        return int(self._api.hbtrace_clock_monotonic_ns())

    def _open_writer(self, backend_id, begin_timestamp_ns):
        entry = self.trace_file
        self._writer = self._api.hbtrace_open_path(
            entry['path'].encode(), entry['device'], entry['inode'],
            TRACE_CAPACITY, self.collection_id.encode(),
            self.plan.session_id.encode(), backend_id,
            self.plan.config_hash.encode(), b'b2_training_arena',
            b'CLOCK_MONOTONIC', b'observer', self.clock_provenance.encode(),
        )
        if not self._writer:
            self._append_error('observer_trace_open_failed')
            return False
        self._writer_was_opened = True
        if self._api.hbtrace_append(
                self._writer, 1, begin_timestamp_ns, 0, None, 0) != 1:
            self._append_error('observer_trace_begin_failed')
            self._close_writer()
            return False
        return True

    def _append_event(self, event_code, timestamp, sequence, flags=0):
        if not self._writer:
            return False
        payload = (ctypes.c_ubyte * 2)(event_code, flags)
        if self._api.hbtrace_append(
                self._writer, TRACE_DATA_KIND, timestamp, sequence,
                payload, len(payload)) != 1:
            self._append_error('observer_trace_append_failed_or_overflow')
            return False
        return True

    def _on_status(self, message):
        session = str(message.session_id)
        if session != self.plan.session_id:
            return
        backend_id = int(message.backend_instance_id)
        sequence = int(message.status_sequence)
        if (
            str(message.config_hash) != self.plan.config_hash
            or str(message.header.frame_id) != 'b2_training_arena'
            or backend_id <= 0
            or sequence <= 0
        ):
            self._append_error('status_binding_or_clock_invalid')
            return
        if self._readiness_backend_id is None:
            self._append_error('readiness_backend_binding_pending')
            return
        if backend_id != self._readiness_backend_id:
            self._append_error('readiness_backend_instance_mismatch')
            return
        callback_ns = self._clock()
        if callback_ns <= 0:
            self._append_error('status_binding_or_clock_invalid')
            return
        if self._backend_id is None:
            if not self._open_writer(backend_id, callback_ns):
                return
            self._backend_id = backend_id
        elif backend_id != self._backend_id:
            self._append_error('backend_instance_changed_within_session')
            return

        if self._last_accepted_ns is not None and not self._expired_recorded:
            gap = callback_ns - self._last_accepted_ns
            if gap > HEARTBEAT_THRESHOLD_NS:
                self._append_event(EVENT_HEARTBEAT_CHECK, callback_ns,
                                   self._last_accepted_sequence or sequence, 1)
                self._expired_recorded = True
        self._append_event(EVENT_CALLBACK_ENTRY, callback_ns, sequence)
        accepted = (
            bool(message.paused) and bool(message.actuator_inhibited)
            and int(message.fault_flags) == 0
            and not bool(message.applied_receipt_valid)
        )
        validation_ns = self._clock()
        flags = 1 if accepted else 0
        self._append_event(
            EVENT_STATUS_VALIDATION, validation_ns, sequence, flags,
        )
        baseline_used = False
        if accepted:
            if self._last_accepted_sequence is not None:
                if sequence == self._last_accepted_sequence:
                    self._append_event(
                        EVENT_SEQUENCE_RESULT, validation_ns, sequence,
                        SEQUENCE_DUPLICATE,
                    )
                    self._append_error('status_sequence_duplicate')
                    self._append_event(
                        EVENT_STATUS_BASELINE, validation_ns, sequence, 0,
                    )
                    return
                if sequence < self._last_accepted_sequence:
                    self._append_event(
                        EVENT_SEQUENCE_RESULT, validation_ns, sequence,
                        SEQUENCE_OUT_OF_ORDER,
                    )
                    self._append_error('status_sequence_out_of_order')
                    self._append_event(
                        EVENT_STATUS_BASELINE, validation_ns, sequence, 0,
                    )
                    return
            self._last_accepted_ns = callback_ns
            self._last_accepted_sequence = sequence
            self._expired_recorded = False
            baseline_used = True
        self._append_event(
            EVENT_STATUS_BASELINE, validation_ns, sequence,
            1 if baseline_used else 0,
        )

    def bind_readiness_backend(self, status):
        """Bind observer records to the independently accepted readiness."""
        if not isinstance(status, dict):
            self._append_error('readiness_backend_binding_missing')
            return False
        backend_id = status.get('backend_instance_id')
        if (type(backend_id) is not int or backend_id <= 0
                or status.get('session_id') != self.plan.session_id
                or status.get('config_hash') != self.plan.config_hash
                or status.get('world_id') != 'b2_training_arena'):
            self._append_error('readiness_backend_binding_invalid')
            return False
        if (self._readiness_backend_id is not None
                and self._readiness_backend_id != backend_id):
            self._append_error('readiness_backend_instance_changed')
            return False
        if self._backend_id is not None and self._backend_id != backend_id:
            self._append_error('readiness_backend_instance_mismatch')
            return False
        self._readiness_backend_id = backend_id
        return True

    def _check_heartbeat(self):
        if (self._writer is None or self._last_accepted_ns is None
                or self._expired_recorded):
            return
        now = self._clock()
        if now <= 0:
            self._append_error('heartbeat_clock_invalid')
            return
        if now - self._last_accepted_ns > HEARTBEAT_THRESHOLD_NS:
            self._append_event(
                EVENT_HEARTBEAT_CHECK, now,
                self._last_accepted_sequence or 0, 1,
            )
            self._expired_recorded = True

    def _close_writer(self):
        writer, self._writer = self._writer, None
        if writer:
            try:
                closed = self._api.hbtrace_append(
                    writer, 3, self._clock(), 0, None, 0,
                )
                self._end_written = closed == 1
                if not self._end_written:
                    self._append_error('observer_trace_end_failed_or_overflow')
            except BaseException:
                self._append_error('observer_trace_end_write_failed')
            try:
                self._api.hbtrace_close(writer)
            except BaseException:
                self._append_error('observer_trace_handle_close_failed')
            else:
                self._handle_closed = True
        else:
            self._handle_closed = True
        self._writer_closed = self._end_written and self._handle_closed

    def stop(self, timeout_s=2.0):
        """Stop and boundedly join the owned executor thread."""
        if self._thread is None:
            self._joined = True
            self._handle_closed = self._writer is None
            self._writer_closed = self._end_written and self._handle_closed
            return True
        self._stop.set()
        if self._context is not None and self._context.ok():
            try:
                self._context.shutdown()
            except BaseException as error:
                self._append_error(f'context_stop:{type(error).__name__}')
        self._thread.join(timeout_s)
        if self._thread.is_alive():
            self._append_error('observer_thread_residue_unknown')
            return False
        self._joined = True
        return True

    async def stop_async(self, timeout_s=2.0):
        """Signal the executor and join without blocking the owner loop."""
        if self._thread is None:
            self._joined = True
            self._handle_closed = self._writer is None
            self._writer_closed = self._end_written and self._handle_closed
            return True
        self._stop.set()
        deadline = time.monotonic() + max(0.0, timeout_s)
        while self._thread.is_alive():
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                self._append_error('observer_thread_residue_unknown')
                return False
            await asyncio.sleep(min(0.01, remaining))
        self._thread.join(0)
        self._joined = True
        return True

    def snapshot(self):
        """Return a bounded snapshot of observer identity and errors."""
        with self._lock:
            return {
                'backend_instance_id': self._backend_id,
                'readiness_backend_instance_id': self._readiness_backend_id,
                'ready': self._startup_succeeded and bool(
                    self._thread is not None and self._thread.is_alive()
                ) and not any(
                    error.startswith(('observer_loop:', 'native_library:'))
                    for error in self._errors
                ),
                'thread_alive': bool(
                    self._thread is not None and self._thread.is_alive()
                ),
                'joined': self._joined and not bool(
                    self._thread is not None and self._thread.is_alive()
                ),
                'errors': tuple(self._errors),
                'writer_opened': self._writer_was_opened,
                'end_written': self._end_written,
                'handle_closed': self._handle_closed,
                'writer_closed': self._writer_closed,
            }


def _worker_write(message):
    """Write one bounded control frame, separate from trace bytes."""
    encoded = json.dumps(
        message, sort_keys=True, separators=(',', ':'),
    ).encode('utf-8')
    if len(encoded) > WORKER_MAX_FRAME_BYTES:
        raise ValueError('observer control frame exceeds limit')
    sys.stdout.buffer.write(
        WORKER_FRAME_PREFIX.encode('ascii') + encoded + b'\n'
    )
    sys.stdout.buffer.flush()


def _worker_read():
    """Read one bounded parent command from the private stdin pipe."""
    raw = sys.stdin.buffer.readline(WORKER_MAX_FRAME_BYTES + 1)
    if not raw or len(raw) > WORKER_MAX_FRAME_BYTES or not raw.endswith(b'\n'):
        raise ValueError('observer control command missing or oversized')
    value = json.loads(raw)
    if not isinstance(value, dict):
        raise ValueError('observer control command must be an object')
    return value


def _observer_worker_main():
    """Serve the parent protocol inside the isolated observer process."""
    nonce = os.environ.get('MECANUM_B2_HEARTBEAT_WORKER_NONCE', '')
    module = importlib.util.find_spec(WORKER_MODULE)
    module_path = (
        str(Path(module.origin).resolve(strict=True)) if module else ''
    )
    _worker_write({
        'kind': 'hello', 'nonce': nonce, 'module_path': module_path,
        'executable': str(Path(sys.executable).resolve(strict=True)),
        'prefix': str(Path(sys.prefix).resolve(strict=True)),
    })
    command = _worker_read()
    if command.get('kind') != 'start' or command.get('nonce') != nonce:
        _worker_write({'kind': 'error', 'code': 'start_binding_invalid'})
        return 2
    fields = command.get('fields')
    if not isinstance(fields, dict) or set(fields) != {
        'session_id', 'config_hash', 'domain_id', 'collection_id',
        'clock_provenance', 'trace_file', 'library_path',
    }:
        _worker_write({'kind': 'error', 'code': 'start_fields_invalid'})
        return 2
    plan = SimpleNamespace(
        session_id=fields['session_id'], config_hash=fields['config_hash'],
        environment={'ROS_DOMAIN_ID': str(fields['domain_id'])},
    )
    observer = LocalTrainingHeartbeatTraceObserver(
        plan=plan, trace_file=fields['trace_file'],
        collection_id=fields['collection_id'],
        clock_provenance=fields['clock_provenance'],
        library_path=fields['library_path'],
    )
    started = observer.start()
    try:
        clock_certificate = measure_clock_domain_certificate(
            fields['library_path'],
        ) if started is True else None
    except BaseException:
        clock_certificate = None
    _worker_write({
        'kind': 'started', 'nonce': nonce, 'started': started is True,
        'snapshot': observer.snapshot(),
        'clock_domain_certificate': clock_certificate,
    })
    if started is not True:
        return 3
    while True:
        command = _worker_read()
        if command.get('nonce') != nonce:
            _worker_write({'kind': 'error', 'code': 'command_nonce_invalid'})
            return 2
        if command.get('kind') == 'snapshot':
            _worker_write({
                'kind': 'snapshot', 'nonce': nonce,
                'snapshot': observer.snapshot(),
            })
            continue
        if command.get('kind') == 'bind':
            accepted = observer.bind_readiness_backend(command.get('status'))
            _worker_write({
                'kind': 'bound', 'nonce': nonce,
                'accepted': accepted is True,
                'snapshot': observer.snapshot(),
            })
            continue
        if command.get('kind') == 'stop':
            timeout_s = command.get('timeout_s')
            if (isinstance(timeout_s, bool)
                    or not isinstance(timeout_s, (int, float))
                    or not 0 <= timeout_s <= 2.0):
                _worker_write({
                    'kind': 'error', 'code': 'stop_timeout_invalid',
                })
                return 2
            stopped = asyncio.run(observer.stop_async(float(timeout_s)))
            snapshot = observer.snapshot()
            _worker_write({
                'kind': 'stopped', 'nonce': nonce,
                'joined': stopped is True,
                'end_written': snapshot.get('end_written') is True,
                'handle_closed': snapshot.get('handle_closed') is True,
                'writer_closed': snapshot.get('writer_closed') is True,
                'snapshot': snapshot,
            })
            return 0 if (
                stopped and snapshot.get('end_written') is True
                and snapshot.get('handle_closed') is True
                and snapshot.get('writer_closed') is True
            ) else 4
        _worker_write({'kind': 'error', 'code': 'command_kind_invalid'})
        return 2


def main(argv=None):
    """Private subprocess entry point; importing the module stays inert."""
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument('--worker', action='store_true')
    args = parser.parse_args(argv)
    if not args.worker:
        return 2
    try:
        return _observer_worker_main()
    except BaseException as error:
        try:
            _worker_write({
                'kind': 'error', 'code': type(error).__name__,
                'detail': str(error)[:256],
            })
        except BaseException:
            pass
        return 5


if __name__ == '__main__':
    raise SystemExit(main())
