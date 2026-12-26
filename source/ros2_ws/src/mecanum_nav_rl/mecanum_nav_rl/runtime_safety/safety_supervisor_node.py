"""Selector Safety theo mode: NAV2_BASELINE và LOCAL_TRAINING tách đầu vào."""
from __future__ import annotations

from geometry_msgs.msg import Twist
import math
from nav_msgs.msg import Odometry
import rclpy
from pathlib import Path
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, HistoryPolicy, QoSProfile, ReliabilityPolicy
from sensor_msgs.msg import LaserScan
import threading
import time
import sys
from tf2_ros import Buffer, TransformListener
from mecanum_nav_rl_interfaces.msg import CommandEnvelope, SafetyLifecycleState, SafetyState

from mecanum_nav_rl.runtime_safety.safety_contract import (
    BarrierState, SafetyInputs, SafetyLifecycleCore, SafetyPolicy, SafetySupervisorCore,
)


SAFETY_CALLBACK_QUEUE_SNAPSHOT_THRESHOLD_NS = 50_000_000
SAFETY_INPUT_QUEUE_SNAPSHOT_THRESHOLD_NS = 100_000_000


def reserve_safety_callback_queue_snapshot(owner, *, delay_ns, limit=3,
        threshold_ns=SAFETY_CALLBACK_QUEUE_SNAPSHOT_THRESHOLD_NS,
        counter_attribute='_safety_callback_queue_snapshots'):
    """Bound thread snapshots for unusually delayed Safety-critical inputs."""
    if type(delay_ns) is not int or delay_ns < 0:
        return False
    if type(threshold_ns) is not int or threshold_ns < 0:
        raise ValueError('Safety callback snapshot threshold must be nonnegative')
    if type(limit) is not int or limit < 0:
        raise ValueError('Safety callback snapshot limit must be nonnegative')
    if delay_ns < threshold_ns:
        return False
    if (not isinstance(counter_attribute, str)
            or not counter_attribute.startswith('_safety_callback_queue_snapshots')):
        raise ValueError('Safety callback snapshot counter attribute is invalid')
    count = getattr(owner, counter_attribute, 0)
    if type(count) is not int or count < 0:
        raise ValueError('Safety callback snapshot count is invalid')
    if count >= limit:
        return False
    setattr(owner, counter_attribute, count + 1)
    return True


def safety_thread_snapshot():
    """Capture bounded scheduler, CPU and Python-stack facts for live threads."""
    frames = sys._current_frames()
    threads = []
    for thread in sorted(threading.enumerate(),
            key=lambda item: (item.native_id or 0, item.name)):
        record = {'native_id':thread.native_id, 'ident':thread.ident,
            'name':thread.name, 'daemon':thread.daemon,
            'thread_cpu_ns':None, 'thread_cpu_error':None, 'python_stack':[]}
        try:
            if thread.ident is not None:
                record['thread_cpu_ns'] = time.clock_gettime_ns(
                    time.pthread_getcpuclockid(thread.ident))
        except (OSError, ValueError) as error:
            record['thread_cpu_error'] = repr(error)
        frame = frames.get(thread.ident)
        while frame is not None:
            record['python_stack'].append({'file':frame.f_code.co_filename,
                'function':frame.f_code.co_name, 'line':frame.f_lineno})
            frame = frame.f_back
        threads.append(record)
    scheduler = {}
    for name, path in (('process_schedstat','/proc/self/schedstat'),
            ('cpu_pressure','/proc/pressure/cpu')):
        try:
            scheduler[name] = Path(path).read_text().strip()
        except OSError as error:
            scheduler[name] = {'error':repr(error)}
    return {'captured_steady_ns':time.monotonic_ns(),
        'captured_system_ns':time.time_ns(), 'scheduler':scheduler,
        'threads':threads}


def schedule_safety_thread_snapshot(owner, *, delay_ns, facts, emit, limit=3,
        threshold_ns=SAFETY_CALLBACK_QUEUE_SNAPSHOT_THRESHOLD_NS,
        counter_attribute='_safety_callback_queue_snapshots'):
    """Capture a bounded queue-delay snapshot off the Safety callback thread."""
    if not reserve_safety_callback_queue_snapshot(owner, delay_ns=delay_ns,
            limit=limit, threshold_ns=threshold_ns,
            counter_attribute=counter_attribute):
        return False
    trigger = dict(facts)

    def capture():
        try:
            emit('SAFETY_CALLBACK_QUEUE_DELAY_SNAPSHOT', {
                **trigger, **safety_thread_snapshot()})
        except BaseException:
            # Diagnostic delivery cannot replace Safety validation.
            pass

    try:
        threading.Thread(target=capture,
            name='local-training-safety-queue-snapshot', daemon=True).start()
    except BaseException:
        # Thread creation is diagnostic-only; the caller continues normally.
        pass
    return True


def scan_values_valid(msg: LaserScan) -> bool:
    """+Inf là no-return; metadata, NaN và -Inf vẫn fail closed."""
    metadata = (msg.range_min, msg.range_max, msg.angle_min, msg.angle_increment)
    return (bool(msg.ranges) and all(math.isfinite(value) for value in metadata)
            and 0.0 <= msg.range_min < msg.range_max and msg.angle_increment != 0.0
            and all((math.isfinite(value) and msg.range_min <= value <= msg.range_max)
                    or value == math.inf for value in msg.ranges))


class _MeasuredAdapterRLock:
    """Record slow lock acquisition and ownership time without changing locking."""

    def __init__(self, lock, *, emit, threshold_ns=5_000_000):
        self._lock = lock
        self._emit = emit
        self._threshold_ns = threshold_ns
        self._owner_lock = threading.Lock()
        self._owner = None
        self._owner_started_ns = None
        self._owner_caller = None
        self._owner_thread_name = None
        self._owner_native_id = None
        self._local = threading.local()

    def __enter__(self):
        self.acquire(caller=sys._getframe(1).f_code.co_name)
        return self

    def acquire(self, blocking=True, *, caller=None):
        started_ns = time.monotonic_ns()
        thread_cpu_started_ns = time.thread_time_ns()
        if not blocking and not self._lock.acquire(False):
            return False
        if caller is None:
            caller = sys._getframe(1).f_code.co_name
        with self._owner_lock:
            holder = (None if self._owner is None else {
                'caller': self._owner_caller,
                'thread_name': self._owner_thread_name,
                'thread_native_id': self._owner_native_id,
                'started_ns': self._owner_started_ns,
            })
        if blocking:
            self._lock.acquire()
        completed_ns = time.monotonic_ns()
        wait_ns = completed_ns - started_ns
        depth = getattr(self._local, 'depth', 0)
        if depth == 0:
            self._local.pending_waits = None
            self._local.wait_dropped = 0
            with self._owner_lock:
                self._owner = threading.get_ident()
                self._owner_started_ns = completed_ns
                self._owner_caller = caller
                self._owner_thread_name = threading.current_thread().name
                self._owner_native_id = threading.get_native_id()
        self._local.depth = depth + 1
        if wait_ns >= self._threshold_ns:
            try:
                facts = {
                    'caller': caller, 'started_ns': started_ns,
                    'completed_ns': completed_ns, 'wait_ns': wait_ns,
                    'thread_cpu_ns':time.thread_time_ns()-thread_cpu_started_ns,
                    'thread_name':threading.current_thread().name,
                    'thread_native_id':threading.get_native_id(),
                    'holder_at_wait':holder,
                }
                pending = self._local.pending_waits
                if pending is None:
                    pending = self._local.pending_waits = []
                if len(pending) < 128:
                    pending.append(facts)
                else:
                    self._local.wait_dropped += 1
            except BaseException:
                # Diagnostic delivery cannot change the Safety decision path.
                pass
        return True

    def release(self):
        self.__exit__(None, None, None)

    def __exit__(self, exc_type, exc_value, traceback):
        depth = getattr(self._local, 'depth', 1) - 1
        self._local.depth = depth
        hold = None
        if depth == 0:
            completed_ns = time.monotonic_ns()
            with self._owner_lock:
                if self._owner != threading.get_ident():
                    self._lock.release()
                    raise RuntimeError('SAFETY_ADAPTER_LOCK_OWNER_MISMATCH')
                hold = {
                    'caller': self._owner_caller,
                    'started_ns': self._owner_started_ns,
                    'completed_ns': completed_ns,
                    'hold_ns': completed_ns - self._owner_started_ns,
                    'thread_name': self._owner_thread_name,
                    'thread_native_id': self._owner_native_id,
                }
                self._owner = self._owner_started_ns = self._owner_caller = None
                self._owner_thread_name = self._owner_native_id = None
        self._lock.release()
        if depth == 0:
            pending = self._local.pending_waits
            dropped = self._local.wait_dropped
            self._local.pending_waits = None
            self._local.wait_dropped = 0
            for facts in pending or ():
                try:
                    self._emit('SAFETY_ADAPTER_LOCK_WAIT', facts)
                except BaseException:
                    pass
            if dropped:
                try:
                    self._emit('SAFETY_ADAPTER_LOCK_WAIT_DROPPED', {'count':dropped})
                except BaseException:
                    pass
        if hold is not None and hold['hold_ns'] >= self._threshold_ns:
            try:
                self._emit('SAFETY_ADAPTER_LOCK_HOLD', hold)
            except BaseException:
                pass
        return False


class LatestSafetyStateWriter:
    """Publish the newest SafetyState without blocking the command timer."""

    def __init__(self, publish, *, emit, on_error, slow_ns=20_000_000):
        self._publish = publish
        self._emit = emit
        self._on_error = on_error
        self._slow_ns = slow_ns
        self._condition = threading.Condition()
        self._pending = None
        self._stopping = False
        self._coalesced = 0
        self._thread = threading.Thread(
            target=self._run, name='local-training-safety-state-writer', daemon=True)
        self._thread.start()

    def submit(self, message):
        # LocalTrainingSafetyAdapter hands off a newly constructed state and
        # does not mutate it after this call. Transfer that message directly;
        # deep-copying ROS messages here can itself block the 20 ms Safety tick.
        queued_ns = time.monotonic_ns()
        lock_wait_started_ns = queued_ns
        with self._condition:
            lock_acquired_ns = time.monotonic_ns()
            if self._stopping:
                raise RuntimeError('SafetyState writer is stopping')
            if self._pending is not None:
                self._coalesced += 1
            self._pending = (message, queued_ns, self._coalesced)
            self._condition.notify()
        completed_ns = time.monotonic_ns()
        lock_wait_ns = lock_acquired_ns - lock_wait_started_ns
        if lock_wait_ns >= 5_000_000:
            import threading
            self._emit('SAFETY_STATE_SUBMIT_LOCK_WAIT', {
                'queued_ns':queued_ns, 'lock_acquired_ns':lock_acquired_ns,
                'completed_ns':completed_ns, 'lock_wait_ns':lock_wait_ns,
                'submit_wall_ns':completed_ns-queued_ns,
                'thread_name':threading.current_thread().name,
                'thread_native_id':threading.get_native_id(),
                'state_status_sequence':getattr(message, 'status_sequence', None),
            })

    def _run(self):
        while True:
            with self._condition:
                self._condition.wait_for(
                    lambda: self._pending is not None or self._stopping)
                if self._pending is None and self._stopping:
                    return
                message, queued_ns, coalesced = self._pending
                self._pending = None
            started_ns = time.monotonic_ns()
            cpu_started_ns = time.thread_time_ns()
            try:
                self._publish(message)
            except BaseException as error:
                self._on_error(error)
                return
            completed_ns = time.monotonic_ns()
            wall_ns = completed_ns - started_ns
            cpu_ns = time.thread_time_ns() - cpu_started_ns
            if wall_ns >= self._slow_ns:
                stamp = getattr(getattr(message, 'header', None), 'stamp', None)
                stamp_value_ns = (stamp.sec * 1_000_000_000 + stamp.nanosec
                    if stamp is not None else None)
                try:
                    self._emit('SAFETY_STATE_PUBLISH_SLOW', {
                        'queued_ns':queued_ns, 'started_ns':started_ns,
                        'completed_ns':completed_ns,
                        'queue_delay_ns':started_ns - queued_ns,
                        'publish_wall_ns':wall_ns,
                        'publish_thread_cpu_ns':cpu_ns,
                        'coalesced_pending_states_total':coalesced,
                        'state_stamp_ns':stamp_value_ns,
                    })
                except BaseException as error:
                    self._on_error(error)
                    return

    def close(self, timeout_s=0.05):
        with self._condition:
            self._stopping = True
            self._condition.notify_all()
        self._thread.join(timeout_s)


class SafetySupervisorNode(Node):
    _POLICY_NAMES = (
        "freshness_ns.command_ttl", "freshness_ns.scan_max_age",
        "freshness_ns.filtered_odometry_max_age", "freshness_ns.lifecycle_barrier_max_age",
        "limits.velocity", "limits.acceleration", "limits.jerk",
    )

    def __init__(self, *, local_training_context=None, evidence_sink=None,
                 _steady_now_ns=None, _queue_delay_snapshot=False, **node_options) -> None:
        if type(_queue_delay_snapshot) is not bool:
            raise TypeError('_queue_delay_snapshot must be bool')
        self._queue_delay_snapshot = _queue_delay_snapshot
        super().__init__("safety_supervisor", **node_options)
        if self.get_parameter("use_sim_time").value is not True:
            raise ValueError("SIM_EVAL_USE_SIM_TIME_MUST_BE_TRUE")
        self.declare_parameter('navigation_mode', 'NAV2_BASELINE')
        mode = self.get_parameter('navigation_mode').value
        if mode not in ('NAV2_BASELINE', 'LOCAL_TRAINING'):
            raise ValueError('unsupported SafetySupervisor mode')
        if mode == 'LOCAL_TRAINING':
            from rclpy.clock import Clock, ClockType
            from rclpy.callback_groups import MutuallyExclusiveCallbackGroup
            from mecanum_nav_rl_interfaces.msg import LocalTrainingSafetyInput, SimulationContactState
            import time
            self._tf_buffer = Buffer()
            self._tf_listener = TransformListener(self._tf_buffer, self)
            reliable = QoSProfile(history=HistoryPolicy.KEEP_LAST, depth=10,
                reliability=ReliabilityPolicy.RELIABLE, durability=DurabilityPolicy.VOLATILE)
            sensor = QoSProfile(history=HistoryPolicy.KEEP_LAST, depth=5,
                reliability=ReliabilityPolicy.BEST_EFFORT, durability=DurabilityPolicy.VOLATILE)
            backend = QoSProfile(history=HistoryPolicy.KEEP_LAST, depth=50,
                reliability=ReliabilityPolicy.RELIABLE, durability=DurabilityPolicy.VOLATILE)
            self._accepted_pub = self.create_publisher(
                CommandEnvelope, "/mecanum/safety_accepted_cmd", reliable)
            self._state_pub = self.create_publisher(SafetyState, '/mecanum/safety_state', reliable)
            self.local_training = LocalTrainingSafetyAdapter(self, local_training_context, emit=evidence_sink)
            self.local_training.lock = _MeasuredAdapterRLock(
                self.local_training.lock, emit=self.local_training.emit)
            def state_writer_failed(error):
                with self.local_training.lock:
                    self.local_training.fault = 'SAFETY_STATE_PUBLISH'
                self.local_training.emit('SAFETY_STATE_PUBLISH_FAILED', {
                    'error':repr(error), 'steady_ns':time.monotonic_ns()})
            self._local_training_state_writer = LatestSafetyStateWriter(
                self._state_pub.publish, emit=self.local_training.emit,
                on_error=state_writer_failed)
            self.local_training.publish_state = self._local_training_state_writer.submit
            self._local_training_steady_now_ns = _steady_now_ns or time.monotonic_ns
            self._local_training_last_timer_ns = None
            self._local_training_last_callback_wall_ns = None
            self._local_training_last_callback_cpu_ns = None
            self._local_training_last_tick_phase_timing = None
            self._local_training_callback_stats_lock = threading.Lock()
            self._local_training_callback_stats = {}
            # Admission và candidate phải tới Safety trong cửa sổ watchdog
            # sau bind. Tách khỏi hàng callback telemetry tần số cao; adapter
            # vẫn khóa cập nhật và chọn lệnh theo cùng contract.
            self._local_training_policy_input_group = MutuallyExclusiveCallbackGroup()
            for message_type, topic, callback, qos in (
                # rclpy's executor walks ready subscriptions in creation order.
                # Keep the admission-bearing Safety input ahead of a POLICY
                # candidate when both are ready in this mutually-exclusive
                # group, so command delivery cannot consume its watchdog window.
                (LocalTrainingSafetyInput, '/mecanum/local_training/safety_input', self.local_training.on_safety_input, reliable),
                (CommandEnvelope, '/mecanum/cmd_policy', self.local_training.on_command, reliable),
                (LaserScan, '/scan', self.local_training.on_scan, sensor),
                (SafetyLifecycleState, '/mecanum/safety_lifecycle_state', self.local_training.on_lifecycle, reliable),
                (SimulationContactState, '/mecanum/local_training/backend_state', self.local_training.on_backend, backend),
            ):
                group = (self._local_training_policy_input_group
                         if message_type in (CommandEnvelope, LocalTrainingSafetyInput)
                         else None)
                self.create_subscription(message_type, topic,
                    self._profile_local_training_callback(topic, callback), qos,
                    callback_group=group)
            period_ns = int(local_training_context['profile']['safety_period_ms']) * 1_000_000
            if period_ns <= 0 or period_ns % 2:
                raise ValueError('LOCAL_TRAINING Safety period must be a positive even nanosecond value')

            # The native actuator watchdog is measured on steady time, while
            # ROS timers follow the simulated clock. Under headless/loaded
            # Gazebo, simulation time can advance slower than wall time, so a
            # ROS-time Safety timer can miss the 100 ms steady receipt window.
            # Drive this LOCAL_TRAINING loop from steady time. Start the
            # periodic phase one complete period after construction. With the
            # current 100 ms scan and 20 ms Safety cadence, this keeps a tick
            # from being phase-locked 10 ms before every scan cutoff, where
            # native application can occur only after that cutoff. The runner
            # still requires exact native application at the selected cutoff;
            # this scheduling phase never relaxes that proof.
            # Receipt freshness and command limits keep their existing clocks.
            steady_clock = Clock(clock_type=ClockType.STEADY_TIME)
            self._local_training_period_ns = period_ns
            self._local_training_steady_clock = steady_clock
            # Run the steady Safety cadence on its own thread. A steady ROS
            # timer still depends on executor worker availability; runtime
            # evidence showed a 45 ms executor callback gap that let the
            # native 100 ms receipt watchdog expire after a scan-cutoff
            # deferral. The adapter lock serializes this thread with input
            # callbacks, and tick retains every existing freshness and cutoff
            # check.
            self._local_training_timer_stop = threading.Event()
            self._local_training_timer_thread = None
            self._local_training_cutoff_retry_lock = threading.Lock()
            self._local_training_cutoff_retry_boundaries = set()
            self._local_training_cutoff_retry_threads = set()
            self._local_training_phase_started_ns = self._local_training_steady_now_ns()
            self._local_training_phase_timer = self.create_timer(
                period_ns / 1_000_000_000,
                self._start_local_training_periodic_timer,
                clock=steady_clock)
            return
        for name in self._POLICY_NAMES:
            self.declare_parameter(name)
        self.declare_parameter("sim_estop_release_authorized", False)
        self._policy = SafetyPolicy.from_mapping({
            "freshness_ns": {
                "command_ttl": self.get_parameter("freshness_ns.command_ttl").value,
                "scan_max_age": self.get_parameter("freshness_ns.scan_max_age").value,
                "filtered_odometry_max_age": self.get_parameter("freshness_ns.filtered_odometry_max_age").value,
                "lifecycle_barrier_max_age": self.get_parameter("freshness_ns.lifecycle_barrier_max_age").value,
            },
            "limits": {
                "velocity": self.get_parameter("limits.velocity").value,
                "acceleration": self.get_parameter("limits.acceleration").value,
                "jerk": self.get_parameter("limits.jerk").value,
            },
        })
        estop_parameter = self.get_parameter("sim_estop_release_authorized").value
        if type(estop_parameter) is not bool:
            raise ValueError("SIM_ESTOP_RELEASE_AUTHORIZATION_MUST_BE_BOOLEAN")
        self._sim_estop_release_authorized = estop_parameter
        self._core = SafetySupervisorCore(self._policy)
        self._command: Twist | None = None
        self._command_stamp_ns = 0
        self._scan_stamp_ns = 0
        self._scan_finite = False
        self._scan_frame_valid = False
        self._odom_stamp_ns = 0
        self._odom_finite = False
        self._odom_frame_valid = False
        self._barrier: SafetyLifecycleState | None = None
        self._source_sequence = 0
        self._tf_buffer = Buffer()
        self._tf_listener = TransformListener(self._tf_buffer, self)
        reliable_volatile = QoSProfile(
            history=HistoryPolicy.KEEP_LAST, depth=10,
            reliability=ReliabilityPolicy.RELIABLE,
            durability=DurabilityPolicy.VOLATILE,
        )
        sensor_data_qos = QoSProfile(
            history=HistoryPolicy.KEEP_LAST, depth=10,
            reliability=ReliabilityPolicy.BEST_EFFORT,
            durability=DurabilityPolicy.VOLATILE,
        )
        self._accepted_pub = self.create_publisher(
            CommandEnvelope, "/mecanum/safety_accepted_cmd", reliable_volatile
        )
        self._state_pub = self.create_publisher(SafetyState, "/mecanum/safety_state", reliable_volatile)
        self.create_subscription(Twist, "/mecanum/nav2_candidate_cmd", self._on_command, reliable_volatile)
        self.create_subscription(LaserScan, "/scan", self._on_scan, sensor_data_qos)
        self.create_subscription(Odometry, "/odometry/filtered", self._on_odometry, reliable_volatile)
        self.create_subscription(SafetyLifecycleState, "/mecanum/safety_lifecycle_state", self._on_barrier, reliable_volatile)
        self.create_timer(0.05, self._evaluate_and_publish)

    def _profile_local_training_callback(self, topic, callback):
        """Record only slow Safety input callbacks; preserve callback result/errors."""
        def measured(message, message_info):
            started_ns = time.monotonic_ns()
            thread_started_ns = time.thread_time_ns()
            # Preserve middleware receive/source timestamps for the two
            # watchdog-critical inputs. This separates DDS delivery from the
            # time the executor begins their callbacks without changing the
            # adapter validation or scheduling policy.
            if topic in ('/mecanum/local_training/safety_input', '/mecanum/cmd_policy'):
                callback_system_ns = time.time_ns()
                if isinstance(message_info, dict):
                    received_system_ns = message_info.get('received_timestamp')
                    source_system_ns = message_info.get('source_timestamp')
                    publication_sequence = message_info.get('publication_sequence_number')
                else:
                    received_system_ns = getattr(message_info, 'received_timestamp', None)
                    source_system_ns = getattr(message_info, 'source_timestamp', None)
                    publication_sequence = getattr(message_info, 'publication_sequence_number', None)
                queue_delay_ns = (callback_system_ns - received_system_ns
                                  if type(received_system_ns) is int and received_system_ns > 0
                                  else None)
                facts = {
                    'topic': topic,
                    'callback_started_steady_ns': started_ns,
                    'callback_started_system_ns': callback_system_ns,
                    'rmw_received_system_ns': received_system_ns,
                    'rmw_source_system_ns': source_system_ns,
                    'rmw_to_callback_delay_ns': queue_delay_ns,
                    'rmw_publication_sequence_number': publication_sequence,
                }
                for field in ('sample_sequence', 'sequence'):
                    value = getattr(message, field, None)
                    if type(value) is int:
                        facts[field] = value
                if self._queue_delay_snapshot and topic in (
                        '/mecanum/local_training/safety_input', '/mecanum/cmd_policy'):
                    policy_command = topic == '/mecanum/cmd_policy'
                    snapshot_facts = {
                        'topic':topic,
                        'queue_delay_ns':queue_delay_ns,
                        'callback_started_steady_ns':started_ns,
                        'callback_started_system_ns':callback_system_ns,
                        'rmw_received_system_ns':received_system_ns,
                        'rmw_source_system_ns':source_system_ns,
                        'publication_sequence_number':publication_sequence,
                        'sample_sequence':getattr(message, 'sample_sequence', None),
                        'sequence':getattr(message, 'sequence', None),
                        'callback_thread_name':threading.current_thread().name,
                        'callback_thread_native_id':threading.get_native_id(),
                    }
                    if policy_command:
                        for field in ('step_index','transition_id','episode_generation',
                                'reset_epoch','runtime_generation','source_instance_id'):
                            value = getattr(message, field, None)
                            if isinstance(value, (str, int)):
                                snapshot_facts[field] = value
                    schedule_safety_thread_snapshot(self,
                        delay_ns=queue_delay_ns, facts=snapshot_facts,
                        emit=self.local_training.emit,
                        limit=2 if policy_command else 3,
                        threshold_ns=(20_000_000 if policy_command else
                            SAFETY_INPUT_QUEUE_SNAPSHOT_THRESHOLD_NS),
                        counter_attribute=('_safety_callback_queue_snapshots_policy'
                            if policy_command else '_safety_callback_queue_snapshots_safety_input'))
                try:
                    self.local_training.emit('SAFETY_CRITICAL_CALLBACK_INGRESS', facts)
                except BaseException:
                    # Diagnostic delivery must not replace callback behavior.
                    pass
            try:
                return callback(message)
            finally:
                completed_ns = time.monotonic_ns()
                thread_cpu_ns = time.thread_time_ns() - thread_started_ns
                wall_ns = completed_ns - started_ns
                lock = getattr(self, '_local_training_callback_stats_lock', None)
                stats = getattr(self, '_local_training_callback_stats', None)
                if lock is not None and stats is not None:
                    with lock:
                        item = stats.setdefault(topic, {'count': 0, 'wall_ns': 0,
                            'thread_cpu_ns': 0, 'max_wall_ns': 0, 'max_thread_cpu_ns': 0})
                        item['count'] += 1
                        item['wall_ns'] += wall_ns
                        item['thread_cpu_ns'] += thread_cpu_ns
                        item['max_wall_ns'] = max(item['max_wall_ns'], wall_ns)
                        item['max_thread_cpu_ns'] = max(item['max_thread_cpu_ns'], thread_cpu_ns)
                if max(wall_ns, thread_cpu_ns) > 5_000_000:
                    facts = {'topic':topic, 'thread_name':threading.current_thread().name,
                        'thread_native_id':threading.get_native_id(),
                        'started_ns':started_ns, 'completed_ns':completed_ns,
                        'wall_ns':wall_ns, 'thread_cpu_ns':thread_cpu_ns,
                        'threshold_ns':5_000_000}
                    if hasattr(message, 'ranges'):
                        facts['range_count'] = len(message.ranges)
                    try:
                        self.local_training.emit('SAFETY_INPUT_CALLBACK_SLOW', facts)
                    except BaseException:
                        # Diagnostic delivery must not replace callback behavior.
                        pass
        return measured

    def _take_local_training_callback_stats(self):
        """Return bounded per-topic callback work since the previous Safety tick."""
        lock = getattr(self, '_local_training_callback_stats_lock', None)
        stats = getattr(self, '_local_training_callback_stats', None)
        if lock is None or stats is None:
            return {}
        with lock:
            snapshot = {topic: dict(values) for topic, values in stats.items()}
            stats.clear()
        return snapshot

    def _tick_local_training_steady(self) -> None:
        """Record timer lateness without changing watchdog or Safety decisions."""
        import time
        now_ns = self._local_training_steady_now_ns()
        self._local_training_last_callback_entry_ns = now_ns
        previous_ns = self._local_training_last_timer_ns
        self._local_training_last_timer_ns = now_ns
        if previous_ns is not None:
            gap_ns = now_ns - previous_ns
            period_ns = self.local_training.safety_period_ns
            if gap_ns > 2 * period_ns:
                self.local_training.emit('SAFETY_TIMER_OVERRUN', {
                    'clock': 'steady', 'previous_tick_ns': previous_ns,
                    'current_tick_ns': now_ns, 'gap_ns': gap_ns,
                    'period_ns': period_ns,
                    'previous_callback_wall_ns': self._local_training_last_callback_wall_ns,
                    'previous_callback_cpu_ns': self._local_training_last_callback_cpu_ns,
                    'missed_periods_lower_bound': max(1, gap_ns // period_ns - 1),
                    'subscription_callback_work_since_previous_tick':
                        self._take_local_training_callback_stats(),
                })
            else:
                self._take_local_training_callback_stats()
        callback_started_ns = self._local_training_steady_now_ns()
        callback_cpu_started_ns = time.thread_time_ns()
        self.local_training.tick()
        callback_cpu_ns = time.thread_time_ns() - callback_cpu_started_ns
        callback_wall_ns = self._local_training_steady_now_ns() - callback_started_ns
        self._local_training_last_callback_wall_ns = callback_wall_ns
        self._local_training_last_callback_cpu_ns = callback_cpu_ns
        if callback_wall_ns > self.local_training.safety_period_ns:
            self.local_training.emit('SAFETY_TIMER_CALLBACK_SLOW', {
                'clock': 'steady', 'started_ns': callback_started_ns,
                'completed_ns': callback_started_ns + callback_wall_ns,
                'callback_wall_ns': callback_wall_ns,
                'callback_thread_cpu_ns': callback_cpu_ns,
                'period_ns': self.local_training.safety_period_ns,
                'tick_phase_timing': getattr(
                    self.local_training, 'last_tick_phase_timing', None),
            })

    def _start_local_training_periodic_timer(self) -> None:
        """Start the independent steady Safety driver after one phase period."""
        phase_timer = self._local_training_phase_timer
        if phase_timer is None or self._local_training_timer_thread is not None:
            return
        self.destroy_timer(phase_timer)
        self._local_training_phase_timer = None
        now_steady_ns = self._local_training_steady_now_ns()
        self._local_training_timer_thread = threading.Thread(
            target=self._run_local_training_steady_timer,
            name='local-training-safety-periodic-tick', daemon=True)
        self._local_training_timer_thread.start()
        self.local_training.emit('SAFETY_TIMER_PHASE_STARTED', {
            'initial_offset_ns': self._local_training_period_ns,
            'actual_initial_delay_ns': now_steady_ns - self._local_training_phase_started_ns,
            'period_ns': self._local_training_period_ns,
            'started_ros_ns': self.get_clock().now().nanoseconds,
            'started_steady_ns': now_steady_ns,
            'clock': 'steady', 'driver': 'dedicated_thread',
        })

    def _run_local_training_steady_timer(self) -> None:
        """Run production Safety ticks independently of executor scheduling."""
        stop = self._local_training_timer_stop
        period_ns = self._local_training_period_ns
        deadline_ns = self._local_training_steady_now_ns() + period_ns
        while not stop.is_set():
            remaining_ns = deadline_ns - self._local_training_steady_now_ns()
            if stop.wait(max(0, remaining_ns) / 1_000_000_000):
                return
            previous_deferred_boundary = getattr(
                self.local_training, '_last_deferred_scan_cutoff_ns', None)
            self._tick_local_training_steady()
            deferred_boundary = getattr(
                self.local_training, '_last_deferred_scan_cutoff_ns', None)
            if (type(deferred_boundary) is int
                    and deferred_boundary > 0
                    and deferred_boundary != previous_deferred_boundary):
                self._schedule_local_training_cutoff_retry(deferred_boundary)
            now_ns = self._local_training_steady_now_ns()
            deadline_ns += period_ns
            # Do not burst missed callbacks. Record the actual gap in the
            # existing watchdog telemetry and resume one period from now.
            if deadline_ns <= now_ns:
                deadline_ns = now_ns + period_ns

    def _schedule_local_training_cutoff_retry(self, boundary_ns: int) -> bool:
        """Queue one independent Safety tick immediately after a deferred scan edge."""
        if type(boundary_ns) is not int or boundary_ns <= 0:
            raise ValueError('Safety cutoff retry requires a positive boundary')
        with self._local_training_cutoff_retry_lock:
            if (self._local_training_timer_stop.is_set()
                    or boundary_ns in self._local_training_cutoff_retry_boundaries):
                return False
            self._local_training_cutoff_retry_boundaries.add(boundary_ns)
            thread = threading.Thread(
                target=self._run_local_training_cutoff_retry,
                args=(boundary_ns,),
                name='local-training-safety-cutoff-retry', daemon=True)
            self._local_training_cutoff_retry_threads.add(thread)
        self.local_training.emit('SAFETY_POST_CUTOFF_RETRY_SCHEDULED', {
            'boundary_ns':boundary_ns, 'steady_ns':self._local_training_steady_now_ns(),
            'driver':'one_shot_steady_thread'})
        try:
            thread.start()
        except BaseException as error:
            with self._local_training_cutoff_retry_lock:
                self._local_training_cutoff_retry_threads.discard(thread)
            self.local_training.fail('SAFETY_POST_CUTOFF_RETRY_START')
            self.local_training.emit('SAFETY_POST_CUTOFF_RETRY_FAILED', {
                'boundary_ns':boundary_ns, 'stage':'thread_start',
                'error':repr(error), 'steady_ns':self._local_training_steady_now_ns()})
            raise
        return True

    def _run_local_training_cutoff_retry(self, boundary_ns: int) -> None:
        """Run the ordinary Safety selector once ROS time is strictly past its cutoff."""
        thread = threading.current_thread()
        stop = self._local_training_timer_stop
        started_ns = self._local_training_steady_now_ns()
        try:
            while not stop.is_set():
                ros_ns = self.get_clock().now().nanoseconds
                if ros_ns > boundary_ns:
                    break
                if stop.wait(0.001):
                    return
            if stop.is_set():
                return
            adapter = self.local_training
            with adapter.lock:
                before_ros_ns = adapter.last_tick_ros_ns
                if before_ros_ns is not None and before_ros_ns > boundary_ns:
                    adapter.emit('SAFETY_POST_CUTOFF_RETRY', {
                        'boundary_ns':boundary_ns, 'crossed_ros_ns':ros_ns,
                        'retry_performed':False, 'retry_suppressed_by_tick':True,
                        'tick_before_retry_ros_ns':before_ros_ns,
                        'tick_after_retry_ros_ns':before_ros_ns,
                        'steady_ns':self._local_training_steady_now_ns()})
                    return
                # Keep the selector's own lock, freshness, limiter, lifecycle,
                # cutoff and command publication checks as the only decision path.
                self._tick_local_training_steady()
                after_ros_ns = adapter.last_tick_ros_ns
                adapter.emit('SAFETY_POST_CUTOFF_RETRY', {
                    'boundary_ns':boundary_ns, 'crossed_ros_ns':ros_ns,
                    'retry_performed':True,
                    'retry_suppressed_by_tick':False,
                    'tick_before_retry_ros_ns':before_ros_ns,
                    'tick_after_retry_ros_ns':after_ros_ns,
                    'steady_ns':self._local_training_steady_now_ns()})
        except BaseException as error:
            self.local_training.fail('SAFETY_POST_CUTOFF_RETRY')
            self.local_training.emit('SAFETY_POST_CUTOFF_RETRY_FAILED', {
                'boundary_ns':boundary_ns, 'stage':'tick', 'error':repr(error),
                'steady_ns':self._local_training_steady_now_ns()})
        finally:
            with self._local_training_cutoff_retry_lock:
                self._local_training_cutoff_retry_threads.discard(thread)

    def _stop_local_training_periodic_timer(self) -> None:
        stop = getattr(self, '_local_training_timer_stop', None)
        if stop is not None:
            stop.set()
        thread = getattr(self, '_local_training_timer_thread', None)
        if thread is not None:
            thread.join(0.1)
        retry_lock = getattr(self, '_local_training_cutoff_retry_lock', None)
        if retry_lock is not None:
            with retry_lock:
                retries = tuple(getattr(
                    self, '_local_training_cutoff_retry_threads', ()))
            deadline_ns = time.monotonic_ns() + 100_000_000
            for retry in retries:
                if retry is threading.current_thread():
                    continue
                retry.join(max(0, deadline_ns - time.monotonic_ns()) / 1_000_000_000)
            pending = [retry.name for retry in retries if retry.is_alive()]
            self.local_training.emit('SAFETY_CUTOFF_RETRY_THREADS_REAPED', {
                'joined_count':len(retries) - len(pending), 'pending':pending,
                'steady_ns':self._local_training_steady_now_ns()})
            if pending:
                raise RuntimeError('LOCAL_TRAINING Safety cutoff retry thread did not stop')

    def _start_local_training_liveness_monitor(self):
        """Capture executor stacks once if the steady timer stops progressing."""
        import sys
        stop = threading.Event()
        self._local_training_liveness_stop = stop

        def monitor():
            while not stop.wait(0.01):
                observed_ns = time.monotonic_ns()
                last_ns = getattr(self, '_local_training_last_callback_entry_ns', observed_ns)
                gap_ns = observed_ns - last_ns
                if gap_ns < 70_000_000:
                    continue
                # Chỉ đọc metadata của tám frame gần nhất, không tải source.
                capture_started_ns = time.monotonic_ns()
                frames = sys._current_frames()
                stacks = []
                for thread in threading.enumerate():
                    frame = frames.get(thread.ident)
                    if frame is None:
                        continue
                    stack = []
                    while frame is not None and len(stack) < 8:
                        stack.append({'file':frame.f_code.co_filename,
                            'line':frame.f_lineno, 'function':frame.f_code.co_name})
                        frame = frame.f_back
                    stack.reverse()
                    stacks.append({'thread_name':thread.name,
                        'native_id':thread.native_id, 'stack':stack})
                capture_completed_ns = time.monotonic_ns()
                try:
                    self.local_training.emit('SAFETY_TIMER_LIVENESS_GAP', {
                        'last_callback_entry_ns':last_ns,
                        'observed_ns':observed_ns, 'gap_ns':gap_ns,
                        'capture_started_ns':capture_started_ns,
                        'capture_completed_ns':capture_completed_ns,
                        'stack_frame_limit':8,
                        'ros_ns':self.get_clock().now().nanoseconds,
                        'executor_threads':stacks})
                except BaseException:
                    pass
                return

        thread = threading.Thread(target=monitor,
            name='local-training-safety-liveness-monitor', daemon=True)
        self._local_training_liveness_thread = thread
        thread.start()

    def _stop_local_training_liveness_monitor(self):
        stop = getattr(self, '_local_training_liveness_stop', None)
        if stop is not None:
            stop.set()
        thread = getattr(self, '_local_training_liveness_thread', None)
        if thread is not None:
            thread.join(0.1)

    def _on_command(self, msg: Twist) -> None:
        self._command = msg
        self._command_stamp_ns = self.get_clock().now().nanoseconds

    def _on_scan(self, msg: LaserScan) -> None:
        self._scan_stamp_ns = self._stamp(msg.header.stamp)
        self._scan_frame_valid = msg.header.frame_id == "lidar_frame"
        self._scan_finite = scan_values_valid(msg)

    def _on_odometry(self, msg: Odometry) -> None:
        self._odom_stamp_ns = self._stamp(msg.header.stamp)
        self._odom_frame_valid = msg.header.frame_id == "odom" and msg.child_frame_id == "base_link"
        values = [msg.twist.twist.linear.x, msg.twist.twist.linear.y, msg.twist.twist.angular.z,
                  *msg.pose.covariance, *msg.twist.covariance]
        self._odom_finite = len(msg.pose.covariance) == 36 and len(msg.twist.covariance) == 36 and all(math.isfinite(value) for value in values)

    def _on_barrier(self, msg: SafetyLifecycleState) -> None:
        self._barrier = msg

    @staticmethod
    def _stamp(stamp: object) -> int:
        return int(stamp.sec) * 1_000_000_000 + int(stamp.nanosec)

    def _evaluate_and_publish(self) -> None:
        now = self.get_clock().now().nanoseconds
        command = self._command or Twist()
        barrier_msg = self._barrier
        barrier_ns = self._stamp(barrier_msg.barrier_stamp) if barrier_msg is not None else 0
        barrier = BarrierState.READY if barrier_msg is not None and (
            barrier_msg.barrier_state == SafetyLifecycleState.BARRIER_READY and barrier_msg.motion_permitted
        ) else BarrierState.NON_READY
        try:
            tf_valid = bool(self._tf_buffer.can_transform("odom", "base_link", rclpy.time.Time())) and self._odom_frame_valid
            localization_valid = bool(self._tf_buffer.can_transform("map", "odom", rclpy.time.Time()))
        except Exception:
            tf_valid = localization_valid = False
        result = self._core.evaluate(SafetyInputs(
            now, self._command_stamp_ns, self._scan_stamp_ns, self._odom_stamp_ns,
            barrier_ns, barrier, tf_valid, localization_valid,
            self._sim_estop_release_authorized,
            (command.linear.x, command.linear.y, command.angular.z),
            self._scan_finite, self._odom_finite,
            self._scan_frame_valid, self._odom_frame_valid,
        ))
        output = Twist()
        output.linear.x, output.linear.y, output.angular.z = result.command
        envelope = CommandEnvelope()
        envelope.header.stamp = self.get_clock().now().to_msg()
        envelope.header.frame_id = "base_link"
        envelope.source = CommandEnvelope.SOURCE_NAV2 if result.accepted else CommandEnvelope.SOURCE_SAFE_STOP
        self._source_sequence += 1
        envelope.sequence = self._source_sequence
        envelope.episode_generation = barrier_msg.episode_generation if barrier_msg is not None else 0
        envelope.reset_epoch = barrier_msg.reset_epoch if barrier_msg is not None else 0
        envelope.runtime_generation = barrier_msg.runtime_generation if barrier_msg is not None else 0
        import os
        envelope.source_instance_id = os.getpid()
        envelope.twist = output
        self._accepted_pub.publish(envelope)
        state = SafetyState()
        state.header = envelope.header
        state.state = SafetyState.STATE_NORMAL if result.accepted else SafetyState.STATE_STOPPED
        state.reset_epoch = envelope.reset_epoch
        state.runtime_generation = envelope.runtime_generation
        state.active_command_source = envelope.source
        state.command_valid = result.accepted
        state.scan_fresh = (self._scan_frame_valid and self._scan_stamp_ns > 0
                            and 0 <= now - self._scan_stamp_ns <= self._policy.scan_max_age_ns)
        state.odom_fresh = self._odom_frame_valid and self._odom_stamp_ns > 0
        state.tf_valid = tf_valid
        state.localization_valid = localization_valid
        state.motion_permitted = result.accepted
        state.estop_active = "SIM_ESTOP_ACTIVE" in result.reasons
        state.intervention_reasons = list(result.reasons)
        state.raw_command = command
        state.limited_command = output
        state.final_command = output
        self._state_pub.publish(state)


def main(args: list[str] | None = None) -> None:
    rclpy.init(args=args)
    node = SafetySupervisorNode()
    executor = None
    try:
        if node.get_parameter('navigation_mode').value == 'LOCAL_TRAINING':
            from rclpy.executors import MultiThreadedExecutor
            # Two TransformListener subscriptions use a ReentrantCallbackGroup.
            # Reserve a worker for the steady Safety timer in addition to the
            # local-training input group and TF callbacks, so TF traffic cannot
            # occupy both workers and starve the 20 ms watchdog-feeding loop.
            executor = MultiThreadedExecutor(num_threads=4)
            node._start_local_training_liveness_monitor()
            executor.add_node(node)
            executor.spin()
        else:
            rclpy.spin(node)
    finally:
        stop_monitor = getattr(node, '_stop_local_training_liveness_monitor', None)
        if stop_monitor is not None:
            stop_monitor()
        stop_safety_timer = getattr(node, '_stop_local_training_periodic_timer', None)
        if stop_safety_timer is not None:
            stop_safety_timer()
        state_writer = getattr(node, '_local_training_state_writer', None)
        if state_writer is not None:
            state_writer.close()
        if executor is not None:
            executor.shutdown()
        node.destroy_node()
        rclpy.shutdown()


class LocalTrainingSafetyAdapter:
    """Selector LOCAL_TRAINING không dùng GT, map/odom TF hoặc Nav2 giả.

    Context đến từ runner đã pin config/asset. Callback giữ bytes và receive
    time gốc; tick không tạo POLICY issuance mới và không làm mới TTL.
    """

    def __init__(self, node, context, *, now_steady_ns=None, emit=None):
        import copy
        import threading
        import time
        from mecanum_nav_rl.safety.command_safety_core import MotionLimits, VelocityCommand
        if not isinstance(context, dict):
            raise ValueError('LOCAL_TRAINING requires verified runner context')
        self.node, self.context = node, copy.deepcopy(context)
        self.now = now_steady_ns or time.monotonic_ns
        if not callable(emit):
            raise ValueError('LOCAL_TRAINING Safety requires evidence sink')
        self.emit = emit
        for key in ('session_id', 'config_hash', 'ingress_instance_id', 'backend_instance_id',
                    'policy_source_instance_id', 'safe_stop_source_instance_id', 'profile', 'sensor',
                    'sim_estop_release_authorized'):
            if key not in self.context:
                raise ValueError('missing LOCAL_TRAINING Safety context: ' + key)
        digest = self.context['config_hash']
        if (not isinstance(digest, str) or len(digest) != 64
                or any(c not in '0123456789abcdef' for c in digest)
                or not isinstance(context['session_id'], str) or not context['session_id']
                or any(type(context[k]) is not int or not 0 < context[k] < 2**64 for k in
                       ('ingress_instance_id', 'backend_instance_id',
                        'policy_source_instance_id', 'safe_stop_source_instance_id'))
                or context['policy_source_instance_id'] == context['safe_stop_source_instance_id']):
            raise ValueError('invalid LOCAL_TRAINING Safety context')
        p = self.context['profile']
        safety_period_ms = p['safety_period_ms']
        if type(safety_period_ms) is not int or safety_period_ms <= 0:
            raise ValueError('LOCAL_TRAINING requires a positive pinned Safety period')
        self.safety_period_ns = safety_period_ms * 1_000_000
        physics_step_s = p['physics_step_s']
        if (type(physics_step_s) not in (int, float) or not math.isfinite(physics_step_s)
                or physics_step_s <= 0):
            raise ValueError('LOCAL_TRAINING requires a positive pinned physics step')
        self.physics_step_ns = round(physics_step_s * 1_000_000_000)
        if (self.physics_step_ns <= 0
                or abs(self.physics_step_ns - physics_step_s * 1_000_000_000) > 1e-6):
            raise ValueError('LOCAL_TRAINING physics step must map to integer nanoseconds')
        scan_rate_hz = p['lidar_rate_hz']
        if (type(scan_rate_hz) not in (int, float) or not math.isfinite(scan_rate_hz)
                or scan_rate_hz <= 0):
            raise ValueError('LOCAL_TRAINING requires a finite positive pinned lidar rate')
        scan_period_ns = round(1_000_000_000 / scan_rate_hz)
        if scan_period_ns <= 0 or abs(scan_period_ns * scan_rate_hz - 1_000_000_000) > 1e-6:
            raise ValueError('LOCAL_TRAINING lidar rate must map to an integer nanosecond period')
        self.scan_period_ns = scan_period_ns
        self.limits = MotionLimits(p['max_vx_mps'], p['max_vy_mps'], p['max_wz_radps'],
            p['max_accel_xy_mps2'], p['max_accel_xy_mps2'], p['max_accel_yaw_radps2'],
            p['max_jerk_xy_mps3'], p['max_jerk_xy_mps3'], p['max_jerk_yaw_radps3'])
        self.lock = threading.RLock()
        self.command = self.scan = self.noisy = self.life = self.status = None
        self._pending_safety_input = None
        self._pending_safety_input_deadline_ns = None
        self.command_bytes = None
        self.command_received = self.scan_received = self.noisy_received = 0
        self.life_received = self.status_received = 0
        self.noisy_bytes = self.status_bytes = None
        # The B2.3 worker may be waiting for the exact post-ACK command/input
        # pair. Wake that asyncio loop on the real callback instead of making
        # it discover the pair through a polling sleep. The selector and all
        # freshness/identity checks remain in tick().
        self.policy_input_notifier = None
        self.previous_velocity = self.previous_acceleration = VelocityCommand(0., 0., 0.)
        self.last_tick_ns = None
        self.last_tick_ros_ns = None
        self._last_scheduled_tick_ns = None
        self._last_scheduled_tick_ros_ns = None
        self.fault = None
        self.stream_enabled = True
        self.policy_hold = True
        self.safe_stop_sequence = 0
        self._reset_scan_boundary_stamp_ns = None
        self._reset_boundary_suppressed_stamp_ns = None
        self._last_deferred_scan_cutoff_ns = None
        self.publish_state = None
        self.last_output = None
        self.last_tick_phase_timing = None
        self.expected_extrinsic = (tuple(self.context['sensor']['extrinsic_xyz_m']),
                                   tuple(self.context['sensor']['extrinsic_rpy_rad']))
        if self.expected_extrinsic[1] != (0., 0., 0.):
            raise ValueError('LOCAL_TRAINING sensor rotation not supported by pinned profile')

    @staticmethod
    def identity(msg):
        return msg.episode_generation, msg.reset_epoch, msg.runtime_generation

    @staticmethod
    def _identity_is_forward(current, candidate):
        return (current is None or
                (all(new >= old for old, new in zip(current, candidate))
                 and any(new > old for old, new in zip(current, candidate))))

    @staticmethod
    def _identity_is_behind(current, candidate):
        return (current is not None
                and all(new <= old for old, new in zip(current, candidate))
                and any(new < old for old, new in zip(current, candidate)))

    @staticmethod
    def _safety_input_stamp_ns(message):
        stamp = message.header.stamp
        if (type(stamp.sec) is not int or type(stamp.nanosec) is not int
                or stamp.sec < 0 or not 0 <= stamp.nanosec < 1_000_000_000):
            return None
        return stamp.sec * 1_000_000_000 + stamp.nanosec

    def _discard_stale_safety_input(self, *, current_identity, input_identity,
                                    sample_sequence, received_ns, source_stamp_ns, stage):
        self.emit('SAFETY_INPUT_STALE_CONTEXT_DISCARDED', {
            'current_identity': list(current_identity),
            'input_identity': list(input_identity),
            'sample_sequence': sample_sequence,
            'received_ns': received_ns,
            'stage': stage,
            'source_stamp_ns': source_stamp_ns,
            'ros_ns': self.node.get_clock().now().nanoseconds,
            'steady_ns': self.now(),
        })

    def _accept_safety_input(self, snapshot, raw, received_ns):
        if self.noisy is not None and snapshot.sample_sequence <= self.noisy.sample_sequence:
            if snapshot.sample_sequence != self.noisy.sample_sequence or raw != self.noisy_bytes:
                self.fail('SAFETY_INPUT_REPLAY_OR_CONFLICT')
            return
        self.noisy, self.noisy_bytes = snapshot, raw
        self.noisy_received = received_ns
        self._notify_policy_input_waiter()

    def _notify_policy_input_waiter(self):
        notify = self.policy_input_notifier
        if callable(notify):
            notify()

    @staticmethod
    def stamp(value):
        if not 0 <= value.nanosec < 1_000_000_000:
            raise ValueError('invalid ROS stamp')
        return value.sec * 1_000_000_000 + value.nanosec

    def fail(self, reason):
        self.fault = reason
        self.emit('SAFETY_INPUT_REJECTED', {'reason': reason, 'steady_ns': self.now()})

    def on_lifecycle(self, msg):
        import copy
        with self.lock:
            if msg.header.frame_id != 'b2_training_arena':
                self.fail('LIFECYCLE_FRAME'); return
            if self.life is not None:
                if msg.sequence < self.life.sequence:
                    self.fail('LIFECYCLE_SEQUENCE_REGRESSION'); return
                if msg.sequence == self.life.sequence and (
                        self.identity(msg) != self.identity(self.life)
                        or msg.barrier_stamp != self.life.barrier_stamp
                        or msg.barrier_state != self.life.barrier_state
                        or msg.motion_permitted != self.life.motion_permitted):
                    self.fail('LIFECYCLE_SAME_SEQUENCE_CONFLICT'); return
                if self.identity(msg) != self.identity(self.life):
                    self.command = self.noisy = None
                    self.command_bytes = self.noisy_bytes = None
            self.life = copy.deepcopy(msg)
            self.life_received = self.now()
            pending = self._pending_safety_input
            if pending is not None:
                pending_msg, pending_raw, pending_received_ns = pending
                pending_identity = self.identity(pending_msg)
                current_identity = self.identity(self.life)
                if pending_identity == current_identity:
                    self._pending_safety_input = None
                    self._pending_safety_input_deadline_ns = None
                    self._accept_safety_input(pending_msg, pending_raw, pending_received_ns)
                    self.emit('SAFETY_INPUT_BOUND_TO_LIFECYCLE', {
                        'identity': list(current_identity),
                        'sample_sequence': pending_msg.sample_sequence,
                        'received_ns': pending_received_ns,
                        'steady_ns': self.now()})
                elif self._identity_is_behind(current_identity, pending_identity):
                    self._pending_safety_input = None
                    self._pending_safety_input_deadline_ns = None
                    self._discard_stale_safety_input(
                        current_identity=current_identity,
                        input_identity=pending_identity,
                        sample_sequence=pending_msg.sample_sequence,
                        received_ns=pending_received_ns,
                        source_stamp_ns=self._safety_input_stamp_ns(pending_msg),
                        stage='lifecycle_advanced_past_pending_input')
                elif not self._identity_is_forward(current_identity, pending_identity):
                    self._pending_safety_input = None
                    self._pending_safety_input_deadline_ns = None
                    self.fail('SAFETY_INPUT_IDENTITY')

    def on_command(self, msg):
        import copy
        from rclpy.serialization import serialize_message
        with self.lock:
            values = (msg.twist.linear.x, msg.twist.linear.y, msg.twist.angular.z)
            if (msg.source != msg.SOURCE_POLICY
                    or msg.source_instance_id != self.context['policy_source_instance_id']
                    or msg.sequence == 0 or msg.header.frame_id != 'base_link'
                    or self.life is None or self.identity(msg) != self.identity(self.life)
                    or any((msg.twist.linear.z, msg.twist.angular.x, msg.twist.angular.y))
                    or not all(math.isfinite(v) for v in values)
                    or self.stamp(msg.header.stamp) <= self.stamp(self.life.barrier_stamp)):
                self.fail('POLICY_IDENTITY_OR_VALUES'); return
            raw = serialize_message(msg)
            if self.command is not None:
                if msg.sequence == self.command.sequence:
                    if raw != self.command_bytes:
                        self.fail('POLICY_SAME_KEY_CONFLICT')
                    return
                if msg.sequence != self.command.sequence + 1:
                    self.fail('POLICY_SEQUENCE_GAP_OR_REPLAY'); return
            elif msg.sequence != 1:
                self.fail('POLICY_FIRST_SEQUENCE_NOT_ONE'); return
            self.command, self.command_bytes = copy.deepcopy(msg), raw
            self.command_received = self.now()
            self._notify_policy_input_waiter()

    def on_scan(self, msg):
        import copy
        from mecanum_nav_rl.simulation.local_training_io import validate_dual_clock_freshness
        received_ns = self.now()
        with self.lock:
            # Giữ invalid sample để tick đóng motion; không tái dùng scan cũ.
            self.scan, self.scan_received = copy.deepcopy(msg), received_ns
            immediate_stop = False
            source_stamp_ns = None
            try:
                source_stamp_ns = self.stamp(msg.header.stamp)
                validate_dual_clock_freshness(
                    source_ros_ns=source_stamp_ns,
                    now_ros_ns=self.node.get_clock().now().nanoseconds,
                    receive_steady_ns=received_ns,
                    now_steady_ns=self.now(),
                    max_age_ns=self.context['profile']['scan_max_age_ms'] * 1_000_000,
                )
            except ValueError:
                # An out-of-order/stale scan can arrive between periodic
                # Safety ticks. Select the existing fail-closed output now so
                # a previously accepted POLICY envelope is not left active
                # until the next timer callback.
                immediate_stop = True
                self.emit('SAFETY_STALE_SCAN_IMMEDIATE_EVALUATION', {
                    'source_stamp_ns': source_stamp_ns,
                    'received_steady_ns': received_ns,
                    'scan_max_age_ns': self.context['profile']['scan_max_age_ms'] * 1_000_000,
                })
        if immediate_stop:
            self.tick()

    def on_safety_input(self, msg):
        import copy
        from rclpy.serialization import serialize_message
        received_ns = self.now()
        identity = self.identity(msg)
        if (msg.schema_version != msg.SCHEMA_VERSION or msg.SCHEMA_VERSION != 2
                or msg.session_id != self.context['session_id']
                or msg.config_hash != self.context['config_hash']
                or msg.ingress_instance_id != self.context['ingress_instance_id']
                or msg.header.frame_id != 'base_link' or msg.sample_sequence == 0
                or any(value <= 0 for value in identity)):
            with self.lock:
                self.fail('SAFETY_INPUT_IDENTITY')
                return
        # Giữ thời điểm nhận ban đầu; không giữ khóa Safety khi chụp input.
        raw = serialize_message(msg)
        snapshot = copy.deepcopy(msg)
        with self.lock:
            current_identity = self.identity(self.life) if self.life is not None else None
            if current_identity == identity:
                pending = self._pending_safety_input
                if pending is not None:
                    pending_msg = pending[0]
                    if self.identity(pending_msg) == identity:
                        if msg.sample_sequence <= pending_msg.sample_sequence:
                            if msg.sample_sequence != pending_msg.sample_sequence or raw != pending[1]:
                                self.fail('SAFETY_INPUT_REPLAY_OR_CONFLICT')
                            return
                        self._pending_safety_input = None
                        self._pending_safety_input_deadline_ns = None
                    elif self._identity_is_forward(current_identity, self.identity(pending_msg)):
                        # A newer context is already queued; an older input cannot clear its hold.
                        return
                self._accept_safety_input(snapshot, raw, received_ns)
                return
            if self._identity_is_forward(current_identity, identity):
                pending = self._pending_safety_input
                if pending is not None:
                    pending_msg, pending_raw, _pending_received_ns = pending
                    pending_identity = self.identity(pending_msg)
                    if pending_identity == identity:
                        if msg.sample_sequence <= pending_msg.sample_sequence:
                            if msg.sample_sequence != pending_msg.sample_sequence or raw != pending_raw:
                                self.fail('SAFETY_INPUT_REPLAY_OR_CONFLICT')
                            return
                    elif not self._identity_is_forward(pending_identity, identity):
                        self.fail('SAFETY_INPUT_IDENTITY'); return
                self._pending_safety_input = (snapshot, raw, received_ns)
                self._pending_safety_input_deadline_ns = received_ns + 2 * self.safety_period_ns
                self.emit('SAFETY_INPUT_DEFERRED_FOR_LIFECYCLE', {
                    'current_identity': list(current_identity) if current_identity is not None else None,
                    'input_identity': list(identity), 'sample_sequence': msg.sample_sequence,
                    'received_ns': received_ns,
                    'deadline_ns': self._pending_safety_input_deadline_ns})
                return
            if self._identity_is_behind(current_identity, identity):
                self._discard_stale_safety_input(
                    current_identity=current_identity,
                    input_identity=identity,
                    sample_sequence=msg.sample_sequence,
                    received_ns=received_ns,
                    source_stamp_ns=self._safety_input_stamp_ns(snapshot),
                    stage='callback_arrived_after_lifecycle_advance')
                return
            self.fail('SAFETY_INPUT_IDENTITY')

    def on_backend(self, msg):
        import copy
        from rclpy.serialization import serialize_message
        received_ns = self.now()
        if (msg.schema_version != msg.SCHEMA_VERSION
                or msg.session_id != self.context['session_id']
                or msg.config_hash != self.context['config_hash']
                or msg.backend_instance_id != self.context['backend_instance_id']
                or msg.header.frame_id != 'b2_training_arena' or msg.status_sequence == 0):
            with self.lock:
                self.fail('BACKEND_IDENTITY'); return
        # ROS message serialization/copy can occasionally take long enough to
        # starve the steady Safety timer. Prepare the immutable callback
        # snapshot before taking the adapter lock; the receive time stays at
        # callback entry so this work cannot make an old backend status appear
        # fresher than it was. The lock below only compares and publishes the
        # completed snapshot to the concurrent Safety tick.
        raw = serialize_message(msg)
        snapshot = copy.deepcopy(msg)
        with self.lock:
            if self.status is not None and msg.status_sequence <= self.status.status_sequence:
                if msg.status_sequence != self.status.status_sequence or raw != self.status_bytes:
                    self.fail('BACKEND_REPLAY_OR_CONFLICT')
                return
            self.status, self.status_bytes = snapshot, raw
            self.status_received = received_ns

    def set_stream_enabled(self, enabled):
        if type(enabled) is not bool:
            raise TypeError('stream state must be boolean')
        with self.lock:
            if enabled and getattr(self, '_cleanup_started', False):
                raise RuntimeError('Safety đang dừng')
            self.stream_enabled = enabled
            if not enabled:
                self.policy_hold = True

    def try_disable_stream(self):
        """Đóng stream dưới cùng khóa Safety, hoặc trả về ngay khi khóa bận."""
        if not self.lock.acquire(False):
            return False
        try:
            self.stream_enabled = False
            self.policy_hold = True
            return True
        finally:
            self.lock.release()

    def arm_reset_scan_boundary(self, stamp_ns):
        """Skip one repeated SAFE_STOP at a proven reset scan cutoff."""
        if type(stamp_ns) is not int or stamp_ns <= 0:
            raise ValueError('reset scan boundary must be a positive ROS timestamp')
        with self.lock:
            if not self.policy_hold or self._reset_scan_boundary_stamp_ns is not None:
                raise RuntimeError('reset scan boundary suppression is not admissible')
            self._reset_scan_boundary_stamp_ns = stamp_ns
            self._reset_boundary_suppressed_stamp_ns = None

    def cancel_reset_scan_boundary(self, stamp_ns):
        with self.lock:
            if self._reset_scan_boundary_stamp_ns == stamp_ns:
                self._reset_scan_boundary_stamp_ns = None

    def set_policy_hold(self, hold):
        if type(hold) is not bool:
            raise TypeError('policy hold must be boolean')
        with self.lock:
            if not hold and getattr(self, '_cleanup_started', False):
                raise RuntimeError('Safety đang dừng')
            self.policy_hold = hold

    def _reasons(self, ros_ns, steady_ns):
        from mecanum_nav_rl.simulation.local_training_io import validate_dual_clock_freshness
        p = self.context['profile']
        reasons = []
        if self._pending_safety_input is not None:
            if steady_ns >= self._pending_safety_input_deadline_ns:
                self._pending_safety_input = None
                self._pending_safety_input_deadline_ns = None
                self.fail('SAFETY_INPUT_IDENTITY')
            else:
                reasons.append('SAFETY_INPUT_IDENTITY_PENDING')
        for name, msg, received, budget in (
                ('COMMAND', self.command, self.command_received, p['policy_ttl_ms']),
                ('SCAN', self.scan, self.scan_received, p['scan_max_age_ms']),
                ('NOISY', self.noisy, self.noisy_received, p['odometry_max_age_ms']),
                ('LIFECYCLE', self.life, self.life_received, p['lifecycle_max_age_ms'])):
            if msg is None:
                reasons.append(name + '_MISSING'); continue
            try:
                validate_dual_clock_freshness(source_ros_ns=self.stamp(msg.header.stamp),
                    now_ros_ns=ros_ns, receive_steady_ns=received, now_steady_ns=steady_ns,
                    max_age_ns=budget * 1_000_000)
            except ValueError:
                reasons.append(name + '_STALE_OR_FUTURE')
        if self.fault:
            reasons.append(self.fault)
        if self.policy_hold:
            reasons.append('POLICY_HELD')
        if self.context['sim_estop_release_authorized'] is not True:
            reasons.append('SIM_ESTOP_ACTIVE')
        life = self.life
        if (life is None or life.primary_state != life.PRIMARY_ACTIVE
                or life.barrier_state != life.BARRIER_READY or not life.motion_permitted):
            reasons.append('LIFECYCLE_NOT_READY')
        noisy = self.noisy
        if (noisy is None or noisy.odometry_status != noisy.ODOM_VALID
                or len(noisy.measured_twist) != 3 or not all(math.isfinite(v) for v in noisy.measured_twist)
                or noisy.admission_state != noisy.ADMISSION_POLICY_OPEN
                or not any(noisy.admission_token)
                or self.stamp(noisy.observation0_cutoff) <= 0
                or noisy.observation0_final_publisher_instance_id == 0
                or noisy.observation0_final_publish_sequence == 0):
            reasons.append('NOISY_OR_ADMISSION_NOT_VALID')
        status = self.status
        status_age_ns = steady_ns - self.status_received
        status_identity_matches = (status is not None and life is not None
                                   and self.identity(status) == self.identity(life))
        backend_gate = {
            'status_present': status is not None,
            'status_age_ns': status_age_ns if status is not None else None,
            'status_age_limit_ns': p['backend_status_receive_age_ms'] * 1_000_000,
            'status_age_valid': (status is not None and 0 <= status_age_ns
                                 <= p['backend_status_receive_age_ms'] * 1_000_000),
            'identity_matches': status_identity_matches,
            'coverage_complete': bool(status.coverage_complete) if status is not None else None,
            'contact_source_healthy': bool(status.contact_source_healthy) if status is not None else None,
            'required_collision_mask': int(status.required_collision_mask) if status is not None else None,
            'observed_collision_mask': int(status.observed_collision_mask) if status is not None else None,
            'contact_active': bool(status.contact_active) if status is not None else None,
            'fault_flags': int(status.fault_flags) if status is not None else None,
            'paused': bool(status.paused) if status is not None else None,
            'status_sequence': int(status.status_sequence) if status is not None else None,
            'backend_instance_id': int(status.backend_instance_id) if status is not None else None,
            'status_received_ns': self.status_received if status is not None else None,
            'identity': list(self.identity(status)) if status is not None else None,
            'lifecycle_identity': list(self.identity(life)) if life is not None else None,
        }
        backend_unhealthy = (status is None or not backend_gate['status_age_valid']
                or life is None or not status_identity_matches
                or not status.coverage_complete or not status.contact_source_healthy
                or status.required_collision_mask == 0
                or status.required_collision_mask != status.observed_collision_mask
                or status.contact_active or status.fault_flags or status.paused)
        if backend_unhealthy:
            self.emit('BACKEND_CONTACT_GATE_REJECTED', backend_gate)
            reasons.append('BACKEND_CONTACT_UNHEALTHY')
        scan = self.scan
        sensor = self.context['sensor']
        if (scan is None or scan.header.frame_id != 'lidar_frame' or not scan_values_valid(scan)
                or len(scan.ranges) != sensor['beams']
                or abs(scan.range_min - sensor['range_m'][0]) > 1e-6
                or abs(scan.range_max - sensor['range_m'][1]) > 1e-6
                or abs(scan.angle_min - sensor['angle_rad'][0]) > 1e-6
                or abs(scan.angle_max - sensor['angle_rad'][1]) > 1e-6):
            reasons.append('SCAN_VALUES_OR_FRAME_INVALID')
        else:
            # Chỉ dùng extrinsic tĩnh đã pin; xác minh TF thật trùng asset trước đo khoảng cách.
            try:
                transform = self.node._tf_buffer.lookup_transform('base_link', 'lidar_frame', rclpy.time.Time())
                t, q = transform.transform.translation, transform.transform.rotation
                xyz, rpy = self.expected_extrinsic
                if (any(abs(a - b) > 1e-9 for a, b in zip((t.x, t.y, t.z), xyz))
                        or any(abs(v) > 1e-9 for v in (q.x, q.y, q.z)) or abs(abs(q.w) - 1.) > 1e-9):
                    raise ValueError('TF differs from pinned asset')
                points = ((xyz[0] + v * math.cos(scan.angle_min + i * scan.angle_increment),
                           xyz[1] + v * math.sin(scan.angle_min + i * scan.angle_increment))
                          for i, v in enumerate(scan.ranges) if math.isfinite(v))
                if any(math.hypot(x, y) <= p['stopping_distance_limit_m'] for x, y in points):
                    reasons.append('STOPPING_ENVELOPE_OCCUPIED')
            except Exception:
                reasons.append('SCAN_EXTRINSIC_UNVERIFIED')
        return tuple(reasons)

    def tick(self):
        import copy
        import time
        from mecanum_nav_rl.safety.command_safety_core import VelocityCommand, limit_motion_command
        tick_started_ns = time.monotonic_ns()
        with self.lock:
            ros_ns = self.node.get_clock().now().nanoseconds
            now = self.now()
            previous_schedule_ns = self._last_scheduled_tick_ns
            previous_schedule_ros_ns = self._last_scheduled_tick_ros_ns
            self._last_scheduled_tick_ns = now
            self._last_scheduled_tick_ros_ns = ros_ns
            if not self.stream_enabled:
                return
            boundary_ns = self._reset_scan_boundary_stamp_ns
            if boundary_ns is not None and boundary_ns - self.safety_period_ns <= ros_ns <= boundary_ns:
                last = self.last_output
                still_zero_stop = (self.policy_hold and last is not None
                    and last.source == last.SOURCE_SAFE_STOP
                    and not any((last.twist.linear.x, last.twist.linear.y,
                                 last.twist.angular.z)))
                if still_zero_stop:
                    if self._reset_boundary_suppressed_stamp_ns != boundary_ns:
                        self.emit('RESET_SAFE_STOP_BOUNDARY_SUPPRESSED', {
                            'target_scan_ns': boundary_ns, 'observed_ros_ns': ros_ns,
                            'suppression_window_start_ns': boundary_ns - self.safety_period_ns,
                            'steady_ns': now})
                    self._reset_boundary_suppressed_stamp_ns = boundary_ns
                    if ros_ns == boundary_ns:
                        self._reset_scan_boundary_stamp_ns = None
                    return None
            if boundary_ns is not None:
                if ros_ns > boundary_ns:
                    self._reset_scan_boundary_stamp_ns = None
                    # A steady timer can skip the exact ROS scan stamp under
                    # scheduler jitter. Permit one bounded late tick only
                    # within the pinned scan period; the runner separately
                    # requires the exact target scan before it can continue.
                    if ros_ns - boundary_ns <= self.scan_period_ns:
                        last = self.last_output
                        still_zero_stop = (self.policy_hold and last is not None
                            and last.source == last.SOURCE_SAFE_STOP
                            and not any((last.twist.linear.x, last.twist.linear.y,
                                         last.twist.angular.z)))
                        if still_zero_stop:
                            already_suppressed = self._reset_boundary_suppressed_stamp_ns == boundary_ns
                            self._reset_boundary_suppressed_stamp_ns = boundary_ns
                            if not already_suppressed:
                                self.emit('RESET_SAFE_STOP_BOUNDARY_SUPPRESSED', {
                                    'target_scan_ns': boundary_ns, 'observed_ros_ns': ros_ns,
                                    'suppression_window_start_ns': boundary_ns - self.safety_period_ns,
                                    'steady_ns': now})
                            return None
                    self.emit('RESET_SAFE_STOP_BOUNDARY_SUPPRESSION_MISSED', {
                        'target_scan_ns': boundary_ns, 'observed_ros_ns': ros_ns,
                        'steady_ns': now})
                elif ros_ns == boundary_ns:
                    self._reset_scan_boundary_stamp_ns = None
                    last = self.last_output
                    still_zero_stop = (self.policy_hold and last is not None
                        and last.source == last.SOURCE_SAFE_STOP
                        and not any((last.twist.linear.x, last.twist.linear.y,
                                     last.twist.angular.z)))
                    if still_zero_stop:
                        self._reset_boundary_suppressed_stamp_ns = ros_ns
                        self.emit('RESET_SAFE_STOP_BOUNDARY_SUPPRESSED', {
                            'target_scan_ns': ros_ns, 'steady_ns': now})
                        return None
                    self.emit('RESET_SAFE_STOP_BOUNDARY_NOT_SUPPRESSED', {
                        'target_scan_ns': ros_ns, 'steady_ns': now})
            reasons = self._reasons(ros_ns, now)
            previous = self.last_tick_ns
            if previous is not None and now <= previous:
                reasons += ('SAFETY_CLOCK_NOT_INCREASING',)
            if previous is None:
                reasons += ('LIMITER_PRIMED',)
            previous_ros_ns = previous_schedule_ros_ns
            if (not reasons and previous_schedule_ns is not None and previous_ros_ns is not None
                    and now > previous_schedule_ns and ros_ns > previous_ros_ns and ros_ns > 0):
                period = self.scan_period_ns
                boundary = (ros_ns // period + 1) * period
                remaining_ros_ns = boundary - ros_ns
                ros_delta_ns = ros_ns - previous_ros_ns
                steady_delta_ns = now - previous_schedule_ns
                # Native application evidence is reported by a post-physics
                # status sample. Compare the remaining interval and one
                # physics step in the same clock domain. The observed ROS /
                # steady ratio converts both values equally and cancels; the
                # previous cross-clock comparison deferred valid ticks when
                # simulation ran faster than steady time.
                projected_remaining_steady_ns = (
                    remaining_ros_ns * steady_delta_ns // ros_delta_ns)
                projected_physics_step_steady_ns = (
                    self.physics_step_ns * steady_delta_ns // ros_delta_ns)
                if remaining_ros_ns * steady_delta_ns <= self.physics_step_ns * steady_delta_ns:
                    if self._last_deferred_scan_cutoff_ns != boundary:
                        self._last_deferred_scan_cutoff_ns = boundary
                        self.emit('SAFETY_OUTPUT_DEFERRED_BEFORE_SCAN_CUTOFF', {
                            'boundary_ns': boundary, 'ros_ns': ros_ns,
                            'steady_ns': now, 'remaining_ros_ns': remaining_ros_ns,
                            'projected_remaining_steady_ns': projected_remaining_steady_ns,
                            'projected_physics_step_steady_ns': projected_physics_step_steady_ns,
                            'physics_step_ns': self.physics_step_ns,
                            'observed_ros_delta_ns': ros_delta_ns,
                            'observed_steady_delta_ns': steady_delta_ns,
                        })
                    return None
            if not reasons and previous_ros_ns is not None and ros_ns > 0:
                period = self.scan_period_ns
                prior_boundary = (previous_ros_ns // period) * period
                current_boundary = (ros_ns // period) * period
                crossed_boundary = current_boundary if current_boundary > prior_boundary else None
                exact_boundary = ros_ns if ros_ns % period == 0 else None
                boundary = exact_boundary or crossed_boundary
                if (boundary is not None
                        and (exact_boundary is not None or boundary > prior_boundary)
                        and (exact_boundary is not None
                             or self._last_deferred_scan_cutoff_ns != boundary)):
                    # A normal publication stamped on or just after a scan
                    # cutoff may precede native application by one physics
                    # iteration. If steady ticks repeat while ROS time is
                    # still exactly on the cutoff, defer every such normal
                    # tick until ROS advances. Fault/stop output remains
                    # immediate; no clock or freshness allowance changes.
                    if self._last_deferred_scan_cutoff_ns != boundary:
                        self._last_deferred_scan_cutoff_ns = boundary
                        evidence = {'ros_ns': ros_ns, 'steady_ns': now,
                            'scan_period_ns': period, 'prior_tick_ns': previous_schedule_ns}
                        if exact_boundary is None:
                            evidence.update(crossed_boundary_ns=boundary,
                                reason='steady_tick_crossed_scan_cutoff')
                        self.emit('SAFETY_OUTPUT_DEFERRED_AT_SCAN_CUTOFF', evidence)
                    return None
            self.last_tick_ns = now
            self.last_tick_ros_ns = ros_ns
            if not reasons:
                try:
                    candidate = VelocityCommand(self.command.twist.linear.x,
                        self.command.twist.linear.y, self.command.twist.angular.z)
                    velocity, acceleration = limit_motion_command(candidate, self.previous_velocity,
                        self.previous_acceleration, (now - previous) / 1e9, self.limits)
                except ValueError as error:
                    reasons += (str(error),)
            accepted = not reasons
            if accepted:
                self.previous_velocity, self.previous_acceleration = velocity, acceleration
                envelope = copy.deepcopy(self.command)
                # Stamp the accepted Safety tick itself. The final publisher
                # can reject a queued callback that crosses a scan cutoff.
                envelope.header.stamp = self.node.get_clock().now().to_msg()
                envelope.twist.linear.x, envelope.twist.linear.y, envelope.twist.angular.z = (
                    velocity.linear_x, velocity.linear_y, velocity.angular_z)
            else:
                self.previous_velocity = self.previous_acceleration = VelocityCommand(0., 0., 0.)
                envelope = CommandEnvelope()
                envelope.header.stamp = self.node.get_clock().now().to_msg()
                envelope.header.frame_id = 'base_link'
                envelope.source = envelope.SOURCE_SAFE_STOP
                self.safe_stop_sequence += 1
                envelope.sequence = self.safe_stop_sequence
                envelope.source_instance_id = self.context['safe_stop_source_instance_id']
                if self.life is not None:
                    (envelope.episode_generation, envelope.reset_epoch,
                     envelope.runtime_generation) = self.identity(self.life)
            accepted_publish_started_ns = time.monotonic_ns()
            self.node._accepted_pub.publish(envelope)
            accepted_publish_completed_ns = time.monotonic_ns()
            self.last_output = copy.deepcopy(envelope)
            state = SafetyState()
            state.header.stamp = self.node.get_clock().now().to_msg()
            state.header.frame_id = 'base_link'
            state.state = state.STATE_NORMAL if accepted else state.STATE_STOPPED
            state.active_command_source, state.command_valid = envelope.source, accepted
            state.motion_permitted = accepted
            state.reset_epoch, state.runtime_generation = envelope.reset_epoch, envelope.runtime_generation
            state.intervention_reasons = list(reasons)
            state.raw_command = self.command.twist if self.command is not None else Twist()
            state.limited_command = state.final_command = envelope.twist
            candidate = copy.deepcopy(self.command)

        # SafetyState is telemetry. Do not hold the selector lock while a
        # reliable writer or evidence observer handles it: either may wait on
        # the executor or a reader and starve the steady command watchdog.
        # The selected command itself was already published under the lock,
        # preserving selector ordering and all fail-safe checks.
        if self.publish_state is None:
            self.node._state_pub.publish(state)
        else:
            self.publish_state(state)
        state_publish_completed_ns = time.monotonic_ns()
        self.emit('SAFETY_ACCEPTED' if accepted else 'SAFETY_REJECTED', {
            'steady_ns': now, 'ros_ns': ros_ns, 'sequence': envelope.sequence,
            'source': envelope.source, 'reasons': list(reasons),
            'tick_started_ns': tick_started_ns,
            'accepted_publish_started_ns': accepted_publish_started_ns,
            'accepted_publish_completed_ns': accepted_publish_completed_ns,
            'state_publish_completed_ns': state_publish_completed_ns,
            'candidate_sequence': candidate.sequence if candidate is not None else None,
            'candidate_source': candidate.source if candidate is not None else None,
            'candidate_source_instance_id': (
                candidate.source_instance_id if candidate is not None else None)})
        event_completed_ns = time.monotonic_ns()
        self.last_tick_phase_timing = {
            'accepted_publish_wall_ns': (
                accepted_publish_completed_ns - accepted_publish_started_ns),
            'safety_state_enqueue_wall_ns': (
                state_publish_completed_ns - accepted_publish_completed_ns),
            'safety_event_emit_wall_ns': (
                event_completed_ns - state_publish_completed_ns),
            'tick_total_wall_ns': event_completed_ns - tick_started_ns,
        }
        return envelope
