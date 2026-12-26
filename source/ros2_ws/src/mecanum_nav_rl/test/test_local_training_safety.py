"""Facts lifecycle thật của LOCAL_TRAINING và hành vi mode cũ."""
from mecanum_nav_rl.runtime_safety.safety_contract import (
    SafetyLifecycleCore, BarrierState,
)


def test_local_training_heartbeat_does_not_rebind_event_barrier():
    core = SafetyLifecycleCore(fixed_barrier=True)
    core.configure(100); core.activate(200)
    ready = core.rearm(300)
    for now in (400, 500, 1_000):
        heartbeat = core.refresh(now)
        assert heartbeat.barrier_ros_time_ns == ready.barrier_ros_time_ns == 300
        assert heartbeat.sequence == ready.sequence
        assert heartbeat.motion_permitted
    reset = core.begin_reset(1_100)
    assert reset.barrier_state is BarrierState.NON_READY and not reset.motion_permitted
    assert core.refresh(1_200).barrier_ros_time_ns == 1_100
    l2 = core.rearm(1_300)
    assert l2.runtime_generation == ready.runtime_generation + 1
    assert l2.episode_generation == ready.episode_generation + 1
    assert core.refresh(1_400).barrier_ros_time_ns == 1_300


def test_legacy_heartbeat_and_clock_regression_stay_fail_closed():
    legacy = SafetyLifecycleCore()
    legacy.configure(100); legacy.activate(200); legacy.rearm(300)
    assert legacy.refresh(400).barrier_ros_time_ns == 400
    assert legacy.refresh(399).barrier_state is BarrierState.FAULT
    fixed = SafetyLifecycleCore(fixed_barrier=True)
    fixed.configure(100); fixed.activate(200); fixed.rearm(300)
    fixed.refresh(400)
    assert fixed.refresh(399).barrier_state is BarrierState.FAULT


def test_accepted_safety_input_notifies_worker_waiter():
    from types import SimpleNamespace
    from mecanum_nav_rl.runtime_safety.safety_supervisor_node import (
        LocalTrainingSafetyAdapter,
    )

    adapter = LocalTrainingSafetyAdapter.__new__(LocalTrainingSafetyAdapter)
    adapter.noisy = None
    adapter.noisy_bytes = None
    adapter.noisy_received = 0
    calls = []
    adapter.policy_input_notifier = lambda: calls.append('wake')
    snapshot = SimpleNamespace(sample_sequence=17)

    adapter._accept_safety_input(snapshot, b'validated-input', 1234)

    assert adapter.noisy is snapshot
    assert adapter.noisy_bytes == b'validated-input'
    assert adapter.noisy_received == 1234
    assert calls == ['wake']

import copy
import json
from pathlib import Path
from types import SimpleNamespace as NS
import pytest


def test_safety_subscription_profiler_records_slow_input_without_changing_result(monkeypatch):
    import mecanum_nav_rl.runtime_safety.safety_supervisor_node as module
    from mecanum_nav_rl.runtime_safety.safety_supervisor_node import SafetySupervisorNode

    events = []
    node = object.__new__(SafetySupervisorNode)
    node.local_training = NS(emit=lambda event, facts: events.append((event, facts)))
    wall = iter((100, 10_000_101))
    cpu = iter((200, 6_000_201))
    monkeypatch.setattr(module.time, 'monotonic_ns', lambda: next(wall))
    monkeypatch.setattr(module.time, 'thread_time_ns', lambda: next(cpu))
    scan = NS(ranges=[1.0] * 500)
    callback = node._profile_local_training_callback('/scan', lambda msg: msg)
    assert callback(scan, None) is scan
    assert len(events) == 1
    event, facts = events[0]
    assert event == 'SAFETY_INPUT_CALLBACK_SLOW'
    assert facts['topic'] == '/scan'
    assert facts['wall_ns'] == 10_000_001
    assert facts['thread_cpu_ns'] == 6_000_001
    assert facts['range_count'] == 500
    assert facts['thread_native_id'] > 0

    wall = iter((20, 10_000_030))
    cpu = iter((40, 6_000_050))
    failed = node._profile_local_training_callback(
        '/mecanum/local_training/backend_state',
        lambda _msg: (_ for _ in ()).throw(ValueError('callback error')))
    with pytest.raises(ValueError, match='callback error'):
        failed(NS(), None)
    assert len(events) == 2


def test_safety_scan_cutoff_retry_waits_for_crossing_and_reuses_selector():
    import threading
    from mecanum_nav_rl.runtime_safety.safety_supervisor_node import SafetySupervisorNode

    boundary_ns = 2_000_000_000
    ros_ns = [boundary_ns]
    events = []

    class Stop:
        def is_set(self): return False
        def wait(self, _seconds):
            ros_ns[0] += 10_000_000
            return False

    node = object.__new__(SafetySupervisorNode)
    node._local_training_timer_stop = Stop()
    node._local_training_steady_now_ns = lambda:123
    node._local_training_cutoff_retry_lock = threading.Lock()
    node._local_training_cutoff_retry_threads = set()
    node.local_training = NS(lock=threading.RLock(), last_tick_ros_ns=1_990_000_000,
        emit=lambda event, facts: events.append((event, facts)))
    node.get_clock = lambda: NS(now=lambda: NS(nanoseconds=ros_ns[0]))
    ticks = []
    def same_selector_tick():
        ticks.append(ros_ns[0])
        node.local_training.last_tick_ros_ns = ros_ns[0]
    node._tick_local_training_steady = same_selector_tick

    node._run_local_training_cutoff_retry(boundary_ns)

    assert ros_ns[0] == boundary_ns + 10_000_000
    assert ticks == [boundary_ns + 10_000_000]
    assert events == [('SAFETY_POST_CUTOFF_RETRY', {
        'boundary_ns':boundary_ns, 'crossed_ros_ns':boundary_ns + 10_000_000,
        'retry_performed':True, 'retry_suppressed_by_tick':False,
        'tick_before_retry_ros_ns':1_990_000_000,
        'tick_after_retry_ros_ns':boundary_ns + 10_000_000, 'steady_ns':123})]


def test_safety_scan_cutoff_retry_yields_to_periodic_tick_after_boundary():
    import threading
    from mecanum_nav_rl.runtime_safety.safety_supervisor_node import SafetySupervisorNode

    boundary_ns = 2_000_000_000
    events = []
    node = object.__new__(SafetySupervisorNode)
    node._local_training_timer_stop = NS(is_set=lambda:False)
    node._local_training_steady_now_ns = lambda:123
    node._local_training_cutoff_retry_lock = threading.Lock()
    node._local_training_cutoff_retry_threads = set()
    node.local_training = NS(lock=threading.RLock(), last_tick_ros_ns=boundary_ns + 10_000_000,
        emit=lambda event, facts: events.append((event, facts)))
    node.get_clock = lambda: NS(now=lambda: NS(nanoseconds=boundary_ns + 20_000_000))
    node._tick_local_training_steady = lambda:pytest.fail(
        'periodic post-cutoff tick already ran')

    node._run_local_training_cutoff_retry(boundary_ns)

    assert events == [('SAFETY_POST_CUTOFF_RETRY', {
        'boundary_ns':boundary_ns, 'crossed_ros_ns':boundary_ns + 20_000_000,
        'retry_performed':False, 'retry_suppressed_by_tick':True,
        'tick_before_retry_ros_ns':boundary_ns + 10_000_000,
        'tick_after_retry_ros_ns':boundary_ns + 10_000_000, 'steady_ns':123})]


def test_safety_periodic_driver_schedules_one_shot_for_new_cutoff():
    from mecanum_nav_rl.runtime_safety.safety_supervisor_node import SafetySupervisorNode

    now = [0]
    scheduled = []

    class StopAfterFirstTick:
        def __init__(self): self.waits = 0
        def is_set(self): return False
        def wait(self, timeout):
            self.waits += 1
            now[0] += round(timeout * 1_000_000_000)
            return self.waits == 2

    node = object.__new__(SafetySupervisorNode)
    node._local_training_timer_stop = StopAfterFirstTick()
    node._local_training_period_ns = 20_000_000
    node._local_training_steady_now_ns = lambda:now[0]
    node.local_training = NS(_last_deferred_scan_cutoff_ns=None)
    node._schedule_local_training_cutoff_retry = scheduled.append
    def deferred_tick():
        node.local_training._last_deferred_scan_cutoff_ns = 4_300_000_000
    node._tick_local_training_steady = deferred_tick

    node._run_local_training_steady_timer()

    assert scheduled == [4_300_000_000]


def test_safety_critical_callback_records_rmw_queue_timing(monkeypatch):
    import mecanum_nav_rl.runtime_safety.safety_supervisor_node as module
    from mecanum_nav_rl.runtime_safety.safety_supervisor_node import SafetySupervisorNode

    events = []
    node = object.__new__(SafetySupervisorNode)
    node._queue_delay_snapshot = False
    node.local_training = NS(emit=lambda event, facts: events.append((event, facts)))
    monkeypatch.setattr(module.time, 'monotonic_ns', lambda: 1234)
    monkeypatch.setattr(module.time, 'thread_time_ns', lambda: 5678)
    monkeypatch.setattr(module.time, 'time_ns', lambda: 9_000_000_000)
    message = NS(sample_sequence=227)
    info = {'received_timestamp': 8_990_000_000,
            'source_timestamp': 8_989_000_000,
            'publication_sequence_number': 7}
    callback = node._profile_local_training_callback(
        '/mecanum/local_training/safety_input', lambda msg: msg)

    assert callback(message, info) is message
    event, facts = events[0]
    assert event == 'SAFETY_CRITICAL_CALLBACK_INGRESS'
    assert facts['callback_started_steady_ns'] == 1234
    assert facts['rmw_received_system_ns'] == 8_990_000_000
    assert facts['rmw_source_system_ns'] == 8_989_000_000
    assert facts['rmw_to_callback_delay_ns'] == 10_000_000
    assert facts['rmw_publication_sequence_number'] == 7
    assert facts['sample_sequence'] == 227


def test_safety_input_queue_snapshot_targets_watchdog_scale_delay(monkeypatch):
    import mecanum_nav_rl.runtime_safety.safety_supervisor_node as module
    from mecanum_nav_rl.runtime_safety.safety_supervisor_node import SafetySupervisorNode

    calls = []
    node = object.__new__(SafetySupervisorNode)
    node._queue_delay_snapshot = True
    node.local_training = NS(emit=lambda *_args: None)
    monkeypatch.setattr(module.time, 'monotonic_ns', lambda: 1234)
    monkeypatch.setattr(module.time, 'thread_time_ns', lambda: 5678)
    monkeypatch.setattr(module.time, 'time_ns', lambda: 9_200_000_000)
    monkeypatch.setattr(module, 'schedule_safety_thread_snapshot',
        lambda owner, **kwargs: calls.append((owner, kwargs)) or True)
    message = NS(sample_sequence=228)
    callback = node._profile_local_training_callback(
        '/mecanum/local_training/safety_input', lambda msg: msg)

    assert callback(message, {'received_timestamp':9_000_000_000,
        'source_timestamp':8_999_000_000,
        'publication_sequence_number':8}) is message
    assert calls[0][1]['delay_ns'] == 200_000_000
    assert calls[0][1]['limit'] == 3
    assert calls[0][1]['threshold_ns'] == 100_000_000
    assert calls[0][1]['counter_attribute'] == '_safety_callback_queue_snapshots_safety_input'


def test_safety_callback_queue_snapshot_is_bounded_and_preserves_callback(monkeypatch):
    import mecanum_nav_rl.runtime_safety.safety_supervisor_node as module
    from mecanum_nav_rl.runtime_safety.safety_supervisor_node import (
        SafetySupervisorNode, reserve_safety_callback_queue_snapshot,
    )

    owner = NS()
    assert not reserve_safety_callback_queue_snapshot(owner, delay_ns=49_999_999)
    assert [reserve_safety_callback_queue_snapshot(owner, delay_ns=50_000_000)
        for _ in range(4)] == [True, True, True, False]

    events = []
    node = object.__new__(SafetySupervisorNode)
    node._queue_delay_snapshot = True
    node.local_training = NS(emit=lambda event, facts: events.append((event, facts)))
    monkeypatch.setattr(module.time, 'monotonic_ns', lambda: 1234)
    monkeypatch.setattr(module.time, 'thread_time_ns', lambda: 5678)
    monkeypatch.setattr(module.time, 'time_ns', lambda: 9_000_000_000)
    monkeypatch.setattr(module, 'safety_thread_snapshot', lambda: {
        'captured_steady_ns':1235, 'scheduler':{'cpu_pressure':'some'},
        'threads':[{'name':'b23-safety-steady-executor'}]})
    pending = []
    class DeferredThread:
        def __init__(self, *, target, **_kwargs):
            self.target = target
        def start(self):
            pending.append(self)
    monkeypatch.setattr(module.threading, 'Thread', DeferredThread)
    message = NS(sample_sequence=228)
    info = {'received_timestamp':8_900_000_000,
            'source_timestamp':8_899_000_000,
            'publication_sequence_number':8}
    callback = node._profile_local_training_callback(
        '/mecanum/local_training/safety_input', lambda msg: msg)

    assert callback(message, info) is message
    # Safety ingress returns before thread-stack collection or snapshot
    # evidence delivery can run on this callback's critical path.
    assert [event for event, _facts in events] == ['SAFETY_CRITICAL_CALLBACK_INGRESS']
    assert len(pending) == 1
    pending[0].target()
    snapshot_event, snapshot = events[1]
    assert snapshot_event == 'SAFETY_CALLBACK_QUEUE_DELAY_SNAPSHOT'
    assert snapshot['queue_delay_ns'] == 100_000_000
    assert snapshot['sample_sequence'] == 228
    assert snapshot['scheduler']['cpu_pressure'] == 'some'
    assert events[0][0] == 'SAFETY_CRITICAL_CALLBACK_INGRESS'


def test_delayed_policy_command_callback_schedules_identity_bound_snapshot(monkeypatch):
    import mecanum_nav_rl.runtime_safety.safety_supervisor_node as module
    from mecanum_nav_rl.runtime_safety.safety_supervisor_node import SafetySupervisorNode

    events, pending = [], []
    node = object.__new__(SafetySupervisorNode)
    node._queue_delay_snapshot = True
    node.local_training = NS(emit=lambda event, facts: events.append((event, facts)))
    monkeypatch.setattr(module.time, 'monotonic_ns', lambda: 1234)
    monkeypatch.setattr(module.time, 'thread_time_ns', lambda: 5678)
    monkeypatch.setattr(module.time, 'time_ns', lambda: 9_000_000_000)
    monkeypatch.setattr(module, 'safety_thread_snapshot', lambda: {
        'captured_steady_ns':1235, 'scheduler':{'cpu_pressure':'some'},
        'threads':[{'name':'b23-safety-steady-executor'}]})

    class DeferredThread:
        def __init__(self, *, target, **_kwargs): self.target = target
        def start(self): pending.append(self)

    monkeypatch.setattr(module.threading, 'Thread', DeferredThread)
    message = NS(sequence=16, step_index=16, transition_id='transition-16',
        episode_generation=2, reset_epoch=3, runtime_generation=4,
        source_instance_id=99)
    info = {'received_timestamp':8_975_000_000,
            'source_timestamp':8_974_000_000,
            'publication_sequence_number':16}
    callback = node._profile_local_training_callback('/mecanum/cmd_policy', lambda msg: msg)

    assert callback(message, info) is message
    assert [event for event, _facts in events] == ['SAFETY_CRITICAL_CALLBACK_INGRESS']
    assert len(pending) == 1
    pending[0].target()
    snapshot_event, snapshot = events[1]
    assert snapshot_event == 'SAFETY_CALLBACK_QUEUE_DELAY_SNAPSHOT'
    assert snapshot['topic'] == '/mecanum/cmd_policy'
    assert snapshot['queue_delay_ns'] == 25_000_000
    assert snapshot['sequence'] == 16
    assert snapshot['step_index'] == 16
    assert snapshot['transition_id'] == 'transition-16'
    assert snapshot['scheduler']['cpu_pressure'] == 'some'


def test_safety_thread_snapshot_captures_live_thread_and_scheduler():
    import threading
    from mecanum_nav_rl.runtime_safety.safety_supervisor_node import safety_thread_snapshot

    snapshot = safety_thread_snapshot()
    assert type(snapshot['captured_steady_ns']) is int
    assert type(snapshot['captured_system_ns']) is int
    assert isinstance(snapshot['scheduler'], dict)
    caller = next(thread for thread in snapshot['threads']
        if thread['ident'] == threading.get_ident())
    assert caller['name'] == threading.current_thread().name
    assert caller['thread_cpu_ns'] is not None
    assert any(frame['function'] == 'test_safety_thread_snapshot_captures_live_thread_and_scheduler'
        for frame in caller['python_stack'])


def test_safety_subscription_profiler_aggregates_bounded_callback_work(monkeypatch):
    import threading
    import mecanum_nav_rl.runtime_safety.safety_supervisor_node as module
    from mecanum_nav_rl.runtime_safety.safety_supervisor_node import SafetySupervisorNode

    node = object.__new__(SafetySupervisorNode)
    node.local_training = NS(emit=lambda *_args: None)
    node._local_training_callback_stats_lock = threading.Lock()
    node._local_training_callback_stats = {}
    wall = iter((100, 1100, 2000, 5000))
    cpu = iter((200, 700, 900, 1400))
    monkeypatch.setattr(module.time, 'monotonic_ns', lambda: next(wall))
    monkeypatch.setattr(module.time, 'thread_time_ns', lambda: next(cpu))

    callback = node._profile_local_training_callback('/scan', lambda msg: msg)
    assert callback('one', None) == 'one'
    assert callback('two', None) == 'two'
    assert node._take_local_training_callback_stats() == {
        '/scan': {'count': 2, 'wall_ns': 4000, 'thread_cpu_ns': 1000,
                  'max_wall_ns': 3000, 'max_thread_cpu_ns': 500}}
    assert node._take_local_training_callback_stats() == {}


def test_local_training_steady_driver_recovers_after_executor_sized_gap():
    """A late tick resumes cadence without a catch-up burst."""
    from mecanum_nav_rl.runtime_safety.safety_supervisor_node import SafetySupervisorNode

    now = [0]
    ticks = []

    class StopAfter:
        def __init__(self): self.waits = 0
        def is_set(self): return False
        def wait(self, timeout):
            self.waits += 1
            now[0] += round(timeout * 1_000_000_000)
            return self.waits == 4

    node = object.__new__(SafetySupervisorNode)
    node._local_training_timer_stop = StopAfter()
    node._local_training_period_ns = 20_000_000
    node._local_training_steady_now_ns = lambda: now[0]
    node.local_training = NS(_last_deferred_scan_cutoff_ns=None)

    def tick():
        ticks.append(now[0])
        if len(ticks) == 2:
            now[0] += 45_000_000

    node._tick_local_training_steady = tick
    node._run_local_training_steady_timer()
    assert ticks == [20_000_000, 40_000_000, 105_000_000]


@pytest.fixture
def local_adapter():
    """Message ROS generated qua biên I/O giả, không tạo ROS context."""
    from builtin_interfaces.msg import Time
    from sensor_msgs.msg import LaserScan
    from mecanum_nav_rl_interfaces.msg import (
        SafetyLifecycleState, LocalTrainingSafetyInput, SimulationContactState, CommandEnvelope,
    )
    from mecanum_nav_rl.runtime_safety.safety_supervisor_node import LocalTrainingSafetyAdapter
    root = Path(__file__).resolve().parents[4]
    resolved = json.loads((root / 'ros2_ws/src/mecanum_nav_rl/config/v3/resolved/sim_train_local_training_soak.resolved.json').read_text())
    asset = json.loads((root / 'artifacts/simulation/roadmap_b_b2/asset_manifest.json').read_text())
    context = dict(session_id='b23-test', config_hash='a' * 64, ingress_instance_id=11,
                   backend_instance_id=22, policy_source_instance_id=33,
                   safe_stop_source_instance_id=44, profile=resolved['training']['local_training'],
                   sensor=asset['sensor'], sim_estop_release_authorized=True)
    clock = NS(ros=1_000_000_000, steady=2_000_000_000)
    def stamp(ns): return Time(sec=ns // 10**9, nanosec=ns % 10**9)
    published, state, evidence = [], [], []
    translation = NS(x=-0.031765, y=0., z=0.14)
    transform = NS(transform=NS(translation=translation, rotation=NS(x=0., y=0., z=0., w=1.)))
    node = NS(get_clock=lambda: NS(now=lambda: NS(nanoseconds=clock.ros, to_msg=lambda: stamp(clock.ros))),
              _tf_buffer=NS(lookup_transform=lambda *args: transform),
              _accepted_pub=NS(publish=lambda m: published.append(copy.deepcopy(m))),
              _state_pub=NS(publish=lambda m: state.append(copy.deepcopy(m))))
    adapter = LocalTrainingSafetyAdapter(node, context, now_steady_ns=lambda: clock.steady,
                                        emit=lambda event, data: evidence.append((event, data)))
    life = SafetyLifecycleState()
    life.header.frame_id, life.header.stamp = 'b2_training_arena', stamp(clock.ros)
    life.barrier_stamp = stamp(900_000_000)
    life.episode_generation, life.reset_epoch, life.runtime_generation = 1, 2, 3
    life.sequence, life.primary_state, life.barrier_state, life.motion_permitted = 3, life.PRIMARY_ACTIVE, life.BARRIER_READY, True
    scan = LaserScan()
    scan.header.frame_id, scan.header.stamp = 'lidar_frame', stamp(clock.ros)
    scan.range_min, scan.range_max = 0.1, 8.
    scan.angle_min, scan.angle_max = -3.141592653589793, 3.141592653589793
    scan.angle_increment = (scan.angle_max - scan.angle_min) / 499
    scan.ranges = [float('inf')] * 500
    noisy = LocalTrainingSafetyInput()
    noisy.schema_version, noisy.session_id, noisy.config_hash = noisy.SCHEMA_VERSION, 'b23-test', 'a' * 64
    noisy.header.frame_id, noisy.header.stamp = 'base_link', stamp(clock.ros)
    noisy.ingress_instance_id, noisy.sample_sequence = 11, 1
    noisy.episode_generation, noisy.reset_epoch, noisy.runtime_generation = 1, 2, 3
    noisy.measured_twist = [0., 0., 0.]
    noisy.admission_state, noisy.admission_token = noisy.ADMISSION_POLICY_OPEN, [1] * 16
    noisy.observation0_cutoff, noisy.observation0_final_publisher_instance_id, noisy.observation0_final_publish_sequence = stamp(950_000_000), 55, 1
    backend = SimulationContactState()
    backend.schema_version, backend.session_id, backend.config_hash = backend.SCHEMA_VERSION, 'b23-test', 'a' * 64
    backend.header.frame_id, backend.header.stamp = 'b2_training_arena', stamp(clock.ros)
    backend.backend_instance_id, backend.status_sequence = 22, 1
    backend.episode_generation, backend.reset_epoch, backend.runtime_generation = 1, 2, 3
    backend.coverage_complete, backend.contact_source_healthy = True, True
    backend.required_collision_mask = backend.observed_collision_mask = 3
    candidate = CommandEnvelope()
    candidate.header.frame_id, candidate.header.stamp = 'base_link', stamp(clock.ros)
    candidate.source, candidate.source_instance_id, candidate.sequence = candidate.SOURCE_POLICY, 33, 1
    candidate.episode_generation, candidate.reset_epoch, candidate.runtime_generation = 1, 2, 3
    candidate.twist.linear.x, candidate.twist.linear.y, candidate.twist.angular.z = 0.1, -0.1, 0.2
    adapter.on_lifecycle(life); adapter.on_scan(scan); adapter.on_safety_input(noisy)
    adapter.on_backend(backend); adapter.on_command(candidate)
    adapter.set_policy_hold(False)
    def advance(ns=20_000_000): clock.ros += ns; clock.steady += ns
    return NS(adapter=adapter, clock=clock, life=life, scan=scan, noisy=noisy, backend=backend,
              candidate=candidate, published=published, state=state, evidence=evidence,
              advance=advance, translation=translation, node=node, stamp=stamp)


def test_local_safety_preserves_issuance_and_both_ttl_clocks(local_adapter):
    f = local_adapter; a = f.adapter
    assert a.tick().source == f.candidate.SOURCE_SAFE_STOP
    phase_timing = a.last_tick_phase_timing
    assert set(phase_timing) == {
        'accepted_publish_wall_ns', 'safety_state_enqueue_wall_ns',
        'safety_event_emit_wall_ns', 'tick_total_wall_ns'}
    assert all(type(value) is int and value >= 0 for value in phase_timing.values())
    assert phase_timing['tick_total_wall_ns'] >= sum(
        phase_timing[key] for key in (
            'accepted_publish_wall_ns', 'safety_state_enqueue_wall_ns',
            'safety_event_emit_wall_ns'))
    for _ in range(4):
        f.advance(); command = a.tick()
        assert command.source == command.SOURCE_POLICY, f.state[-1].intervention_reasons
        assert command.sequence == 1 and command.source_instance_id == 33
        assert command.header.stamp == f.stamp(f.clock.ros)
        assert command.twist.linear.y < 0 and command.twist.angular.z > 0
    received = a.command_received
    a.on_command(f.candidate)
    assert a.command_received == received
    f.advance(130_000_000)
    assert a.tick().source == f.candidate.SOURCE_SAFE_STOP
    assert 'COMMAND_STALE_OR_FUTURE' in f.state[-1].intervention_reasons


def test_local_safety_stale_scan_callback_publishes_stop_without_waiting_for_timer(local_adapter):
    f = local_adapter; adapter = f.adapter
    assert adapter.tick().source == f.candidate.SOURCE_SAFE_STOP
    f.advance()
    assert adapter.tick().source == f.candidate.SOURCE_POLICY

    # Keep every non-scan input fresh while the delivered scan remains older
    # than the configured scan-age limit.
    f.advance(600_000_000)
    for message in (adapter.command, adapter.life, adapter.noisy, adapter.status):
        message.header.stamp = f.stamp(f.clock.ros)
    adapter.command_received = adapter.life_received = adapter.noisy_received = (
        adapter.status_received) = f.clock.steady
    before = len(f.published)

    adapter.on_scan(f.scan)

    assert len(f.published) == before + 1
    assert f.published[-1].source == f.published[-1].SOURCE_SAFE_STOP
    assert 'SCAN_STALE_OR_FUTURE' in f.state[-1].intervention_reasons


def test_local_safety_state_publication_does_not_hold_selector_lock(local_adapter):
    f = local_adapter
    ownership = []
    f.node._state_pub.publish = lambda _message: ownership.append(f.adapter.lock._is_owned())

    f.adapter.tick()

    assert ownership == [False], 'telemetry publication must not hold the Safety selector lock'


def test_latest_safety_state_writer_coalesces_without_blocking_submit():
    import threading
    from types import SimpleNamespace
    from mecanum_nav_rl.runtime_safety.safety_supervisor_node import LatestSafetyStateWriter

    entered = threading.Event()
    release = threading.Event()
    latest_done = threading.Event()
    published = []

    def publish(message):
        if message.sequence == 1:
            entered.set()
            assert release.wait(1.0)
        published.append(message.sequence)
        if message.sequence == 3:
            latest_done.set()

    writer = LatestSafetyStateWriter(
        publish, emit=lambda *_:None, on_error=lambda error:pytest.fail(str(error)))
    try:
        writer.submit(SimpleNamespace(sequence=1))
        assert entered.wait(1.0)
        writer.submit(SimpleNamespace(sequence=2))
        writer.submit(SimpleNamespace(sequence=3))
        release.set()
        assert latest_done.wait(1.0)
        assert published == [1, 3]
    finally:
        release.set()
        writer.close()


def test_latest_safety_state_writer_reports_condition_lock_wait():
    import threading
    import time
    from types import SimpleNamespace
    from mecanum_nav_rl.runtime_safety.safety_supervisor_node import LatestSafetyStateWriter
    events = []
    writer = LatestSafetyStateWriter(lambda _message:None,
        emit=lambda name, fields:events.append((name, fields)),
        on_error=lambda error:pytest.fail(str(error)))
    started = threading.Event()
    writer._condition.acquire()
    def submit():
        started.set()
        writer.submit(SimpleNamespace(status_sequence=4))
    thread = threading.Thread(target=submit, name='test-safety-submit')
    try:
        thread.start()
        assert started.wait(1.0)
        time.sleep(.02)
        writer._condition.release()
        thread.join(1.0)
        assert not thread.is_alive()
        observed = [(name, fields) for name, fields in events
            if name == 'SAFETY_STATE_SUBMIT_LOCK_WAIT']
        assert len(observed) == 1
        assert observed[0][1]['lock_wait_ns'] >= 5_000_000
        assert observed[0][1]['state_status_sequence'] == 4
    finally:
        if writer._condition._is_owned():
            writer._condition.release()
        writer.close()


def test_measured_adapter_lock_reports_slow_wait_without_changing_exclusion():
    import threading
    import time
    from mecanum_nav_rl.runtime_safety.safety_supervisor_node import _MeasuredAdapterRLock

    events = []
    lock = _MeasuredAdapterRLock(threading.RLock(), emit=lambda *item: events.append(item))
    held = threading.Event()
    release = threading.Event()
    acquired = threading.Event()

    def holder():
        with lock:
            held.set()
            assert release.wait(1.0)

    def waiter():
        with lock:
            acquired.set()

    holding = threading.Thread(target=holder, name='test-lock-holder')
    waiting = threading.Thread(target=waiter, name='test-lock-waiter')
    holding.start()
    assert held.wait(1.0)
    waiting.start()
    time.sleep(0.02)
    release.set()
    holding.join(1.0)
    waiting.join(1.0)

    assert not holding.is_alive() and not waiting.is_alive()
    assert acquired.is_set()
    wait_events = [facts for event, facts in events if event == 'SAFETY_ADAPTER_LOCK_WAIT']
    hold_events = [facts for event, facts in events if event == 'SAFETY_ADAPTER_LOCK_HOLD']
    assert len(wait_events) == 1 and len(hold_events) == 1
    facts = wait_events[0]
    assert facts['caller'] == 'waiter'
    assert facts['wait_ns'] >= 5_000_000
    assert facts['thread_name'] == 'test-lock-waiter'
    assert facts['holder_at_wait']['caller'] == 'holder'
    assert facts['holder_at_wait']['thread_name'] == 'test-lock-holder'
    assert hold_events[0]['caller'] == 'holder'
    assert hold_events[0]['hold_ns'] >= 5_000_000


def test_measured_adapter_lock_reports_slow_owner_hold_after_release():
    import threading
    import time
    from mecanum_nav_rl.runtime_safety.safety_supervisor_node import _MeasuredAdapterRLock

    events = []
    lock = _MeasuredAdapterRLock(threading.RLock(), emit=lambda *item: events.append(item))
    with lock:
        time.sleep(0.01)

    assert len(events) == 1
    event, facts = events[0]
    assert event == 'SAFETY_ADAPTER_LOCK_HOLD'
    assert facts['caller'] == 'test_measured_adapter_lock_reports_slow_owner_hold_after_release'
    assert facts['hold_ns'] >= 5_000_000
    assert facts['thread_name'] == threading.current_thread().name


def test_safety_timer_liveness_monitor_records_executor_stacks_once():
    import threading
    import time
    from types import SimpleNamespace
    from mecanum_nav_rl.runtime_safety.safety_supervisor_node import SafetySupervisorNode

    node = object.__new__(SafetySupervisorNode)
    events = []
    node.local_training = SimpleNamespace(emit=lambda *item: events.append(item))
    node.get_clock = lambda: SimpleNamespace(now=lambda:SimpleNamespace(nanoseconds=123))
    node._local_training_last_callback_entry_ns = time.monotonic_ns()-90_000_000
    node._start_local_training_liveness_monitor()
    try:
        deadline = time.monotonic()+1.0
        while not events and time.monotonic() < deadline:
            time.sleep(0.005)
    finally:
        node._stop_local_training_liveness_monitor()

    assert len(events) == 1
    event, facts = events[0]
    assert event == 'SAFETY_TIMER_LIVENESS_GAP'
    assert facts['gap_ns'] >= 70_000_000
    assert facts['ros_ns'] == 123
    assert any(item['thread_name'] == 'local-training-safety-liveness-monitor'
        for item in facts['executor_threads'])


def test_local_safety_defers_only_normal_output_at_exact_scan_cutoff(local_adapter):
    f = local_adapter; adapter = f.adapter
    assert adapter.tick().source == f.candidate.SOURCE_SAFE_STOP
    for _ in range(4):
        f.advance()
        assert adapter.tick().source == f.candidate.SOURCE_POLICY
    assert f.clock.ros == 1_080_000_000
    previous_tick = adapter.last_tick_ns
    published_count, state_count = len(f.published), len(f.state)
    f.advance()
    assert f.clock.ros == 1_100_000_000
    assert adapter.tick() is None
    assert adapter.last_tick_ns == previous_tick
    assert len(f.published) == published_count and len(f.state) == state_count
    deferred = [data for name, data in f.evidence
        if name == 'SAFETY_OUTPUT_DEFERRED_AT_SCAN_CUTOFF']
    assert deferred[-1] == {'ros_ns':1_100_000_000,'steady_ns':2_100_000_000,
        'scan_period_ns':100_000_000,'prior_tick_ns':2_080_000_000}
    f.advance()
    assert adapter.tick().source == f.candidate.SOURCE_POLICY
    assert adapter.last_tick_ns == f.clock.steady
    assert len(f.published) == published_count + 1


def test_local_safety_defers_when_only_one_physics_step_remains(local_adapter):
    f = local_adapter; adapter = f.adapter
    assert adapter.tick().source == f.candidate.SOURCE_SAFE_STOP
    for _ in range(4):
        f.advance()
        assert adapter.tick().source == f.candidate.SOURCE_POLICY
    assert f.clock.ros == 1_080_000_000
    previous_tick = adapter.last_tick_ns
    published_count = len(f.published)

    # At 1:1 cadence, a tick at exactly one 10 ms physics step from the
    # cutoff is not enough to prove native application by that cutoff. Retain
    # the preceding receipt and defer this normal output.
    f.advance(10_000_000)
    assert f.clock.ros == 1_090_000_000
    before_defer_tick = adapter.last_tick_ns
    assert adapter.tick() is None
    assert adapter.last_tick_ns == before_defer_tick
    assert len(f.published) == published_count
    before = [data for name, data in f.evidence
        if name == 'SAFETY_OUTPUT_DEFERRED_BEFORE_SCAN_CUTOFF']
    assert before == [{'boundary_ns':1_100_000_000,
        'ros_ns':1_090_000_000,'steady_ns':2_090_000_000,
        'remaining_ros_ns':10_000_000,'projected_remaining_steady_ns':10_000_000,
        'projected_physics_step_steady_ns':10_000_000,
        'physics_step_ns':10_000_000,'observed_ros_delta_ns':10_000_000,
        'observed_steady_delta_ns':10_000_000}]

    # Exact-cutoff suppression and recovery after the boundary remain in force.
    f.advance(10_000_000)
    assert adapter.tick() is None
    f.advance(20_000_000)
    assert adapter.tick().source == f.candidate.SOURCE_POLICY
    assert f.clock.ros == 1_120_000_000
    assert len(f.published) == published_count + 1
    assert f.clock.steady - previous_tick == 40_000_000


def test_local_safety_cutoff_guard_converts_physics_step_to_steady_clock(local_adapter):
    f = local_adapter; adapter = f.adapter
    assert adapter.tick().source == f.candidate.SOURCE_SAFE_STOP
    # Sim time advanced 70 ms during 10 ms steady. With 30 ms to the scan
    # cutoff, the 10 ms physics step is only about 1.43 ms steady; publication
    # now can still be applied before the cutoff. The guard must compare both
    # intervals after applying the same observed clock ratio.
    f.clock.ros += 70_000_000
    f.clock.steady += 10_000_000
    output = adapter.tick()
    assert output.source == f.candidate.SOURCE_POLICY
    assert not any(name == 'SAFETY_OUTPUT_DEFERRED_BEFORE_SCAN_CUTOFF'
        for name, _data in f.evidence)


def test_local_safety_fault_stop_is_not_deferred_before_scan_cutoff(local_adapter):
    f = local_adapter; adapter = f.adapter
    assert adapter.tick().source == f.candidate.SOURCE_SAFE_STOP
    for _ in range(4):
        f.advance()
        adapter.tick()
    f.advance(10_000_000)
    adapter.command_received = f.clock.steady - 250_000_000
    output = adapter.tick()
    assert output.source == output.SOURCE_SAFE_STOP
    assert 'COMMAND_STALE_OR_FUTURE' in f.state[-1].intervention_reasons
    assert not any(name == 'SAFETY_OUTPUT_DEFERRED_BEFORE_SCAN_CUTOFF'
        for name, _ in f.evidence)


def test_local_safety_projects_physics_step_when_steady_is_slower_than_ros(local_adapter):
    f = local_adapter; adapter = f.adapter
    assert adapter.tick().source == f.candidate.SOURCE_SAFE_STOP
    for _ in range(4):
        f.clock.ros += 10_000_000
        f.clock.steady += 20_000_000
        output = adapter.tick()
        assert output is not None and output.source == output.SOURCE_POLICY
    assert f.clock.ros == 1_040_000_000

    # At RTF 0.5, 20 ms of ROS time to the cutoff is 40 ms steady time,
    # leaving more than one 20 ms Safety period for application.
    f.clock.ros = 1_080_000_000
    f.clock.steady += 80_000_000
    output = adapter.tick()
    assert output is not None and output.source == output.SOURCE_POLICY
    f.clock.ros = 1_090_000_000
    f.clock.steady += 20_000_000
    output = adapter.tick()
    assert output is None
    deferred = [data for name, data in f.evidence
        if name == 'SAFETY_OUTPUT_DEFERRED_BEFORE_SCAN_CUTOFF'][-1]
    assert deferred['projected_remaining_steady_ns'] == 20_000_000
    assert deferred['projected_physics_step_steady_ns'] == 20_000_000
    f.clock.ros = 1_120_000_000
    f.clock.steady += 60_000_000
    for message in (adapter.command, adapter.scan, adapter.noisy, adapter.life, adapter.status):
        message.header.stamp = f.stamp(f.clock.ros)
    adapter.command_received = adapter.scan_received = adapter.noisy_received = (
        adapter.life_received) = adapter.status_received = f.clock.steady
    output = adapter.tick()
    assert output is not None and output.source == output.SOURCE_POLICY
    assert len([name for name, _ in f.evidence
        if name == 'SAFETY_OUTPUT_DEFERRED_BEFORE_SCAN_CUTOFF']) == 1


def test_local_safety_keeps_deferring_repeated_steady_ticks_at_exact_ros_cutoff(local_adapter):
    f = local_adapter; adapter = f.adapter
    assert adapter.tick().source == f.candidate.SOURCE_SAFE_STOP
    for _ in range(4):
        f.advance()
        assert adapter.tick().source == f.candidate.SOURCE_POLICY
    f.advance()
    assert f.clock.ros == 1_100_000_000
    published_count, state_count = len(f.published), len(f.state)
    assert adapter.tick() is None

    # A steady timer can fire again before the simulation clock advances.
    # It must not publish another receipt stamped at the same scan cutoff.
    f.advance(ns=0)
    assert adapter.tick() is None
    assert len(f.published) == published_count and len(f.state) == state_count
    deferred = [data for name, data in f.evidence
        if name == 'SAFETY_OUTPUT_DEFERRED_AT_SCAN_CUTOFF']
    assert len(deferred) == 1

    f.advance()
    output = adapter.tick()
    assert output is not None and output.source == output.SOURCE_POLICY
    assert f.clock.ros == 1_120_000_000
    assert len(f.published) == published_count + 1
    assert len([data for name, data in f.evidence
        if name == 'SAFETY_OUTPUT_DEFERRED_AT_SCAN_CUTOFF']) == 1


def test_local_safety_defers_normal_output_when_steady_tick_crosses_scan_cutoff(local_adapter):
    f = local_adapter; adapter = f.adapter
    assert adapter.tick().source == f.candidate.SOURCE_SAFE_STOP
    for _ in range(4):
        f.advance()
        assert adapter.tick().source == f.candidate.SOURCE_POLICY
    assert f.clock.ros == 1_080_000_000
    previous_tick = adapter.last_tick_ns
    published_count, state_count = len(f.published), len(f.state)

    # The steady timer skips ROS 1.100 s and wakes at 1.110 s.
    f.advance(30_000_000)
    assert f.clock.ros == 1_110_000_000
    assert adapter.tick() is None
    assert adapter.last_tick_ns == previous_tick
    assert len(f.published) == published_count and len(f.state) == state_count
    deferred = [data for name, data in f.evidence
        if name == 'SAFETY_OUTPUT_DEFERRED_AT_SCAN_CUTOFF']
    assert deferred[-1] == {'ros_ns':1_110_000_000,'steady_ns':2_110_000_000,
        'scan_period_ns':100_000_000,'prior_tick_ns':2_080_000_000,
        'crossed_boundary_ns':1_100_000_000,
        'reason':'steady_tick_crossed_scan_cutoff'}

    f.advance()
    assert adapter.tick().source == f.candidate.SOURCE_POLICY
    assert adapter.last_tick_ns == f.clock.steady
    assert len(f.published) == published_count + 1


def test_local_safety_still_publishes_fault_zero_at_scan_cutoff(local_adapter):
    f = local_adapter; adapter = f.adapter
    assert adapter.tick().source == f.candidate.SOURCE_SAFE_STOP
    f.advance()
    assert adapter.tick().source == f.candidate.SOURCE_POLICY
    f.advance()
    f.backend.fault_flags = 1
    f.backend.status_sequence += 1
    adapter.on_backend(f.backend)
    f.advance(60_000_000)
    assert f.clock.ros == 1_100_000_000
    message = adapter.tick()
    assert message.source == message.SOURCE_SAFE_STOP
    assert not any((message.twist.linear.x, message.twist.linear.y, message.twist.angular.z))
    assert 'BACKEND_CONTACT_UNHEALTHY' in f.state[-1].intervention_reasons
    assert not any(name == 'SAFETY_OUTPUT_DEFERRED_AT_SCAN_CUTOFF' for name, _ in f.evidence)


def test_local_safety_suppresses_only_armed_reset_zero_at_exact_scan_boundary(local_adapter):
    f = local_adapter; adapter = f.adapter
    adapter.set_policy_hold(True)
    first = adapter.tick()
    assert first.source == first.SOURCE_SAFE_STOP
    target = 1_100_000_000
    adapter.arm_reset_scan_boundary(target)
    published, states = len(f.published), len(f.state)
    f.clock.ros = target
    f.clock.steady += 20_000_000
    assert adapter.tick() is None
    assert len(f.published) == published and len(f.state) == states
    assert adapter._reset_boundary_suppressed_stamp_ns == target
    assert any(name == 'RESET_SAFE_STOP_BOUNDARY_SUPPRESSED' and
        data['target_scan_ns'] == target for name, data in f.evidence)
    f.clock.ros += 20_000_000; f.clock.steady += 20_000_000
    resumed = adapter.tick()
    assert resumed.source == resumed.SOURCE_SAFE_STOP
    assert len(f.published) == published + 1


def test_local_safety_suppresses_one_zero_when_timer_tick_lands_within_scan_period(local_adapter):
    f = local_adapter; adapter = f.adapter
    adapter.set_policy_hold(True)
    first = adapter.tick()
    assert first.source == first.SOURCE_SAFE_STOP
    target = 1_100_000_000
    adapter.arm_reset_scan_boundary(target)
    f.clock.ros = target - 10_000_000
    f.clock.steady += 20_000_000
    published, states, sequence = len(f.published), len(f.state), adapter.safe_stop_sequence
    assert adapter.tick() is None
    assert len(f.published) == published and len(f.state) == states
    assert adapter._reset_scan_boundary_stamp_ns == target
    assert adapter._reset_boundary_suppressed_stamp_ns == target
    f.clock.ros = target + 10_000_000
    f.clock.steady += 20_000_000
    assert adapter.tick() is None
    assert len(f.published) == published and len(f.state) == states
    assert adapter._reset_boundary_suppressed_stamp_ns == target
    assert adapter.safe_stop_sequence == sequence
    suppressed = next(data for name, data in f.evidence
        if name == 'RESET_SAFE_STOP_BOUNDARY_SUPPRESSED')
    assert suppressed == {'target_scan_ns': target, 'observed_ros_ns': target - 10_000_000,
        'suppression_window_start_ns': target - adapter.safety_period_ns,
        'steady_ns': f.clock.steady - 20_000_000}
    f.clock.ros += 20_000_000; f.clock.steady += 20_000_000
    resumed = adapter.tick()
    assert resumed.source == resumed.SOURCE_SAFE_STOP
    assert len(f.published) == published + 1


def test_local_safety_does_not_suppress_boundary_without_prior_zero_stop(local_adapter):
    f = local_adapter; adapter = f.adapter
    adapter.set_policy_hold(True)
    assert adapter.tick().source == f.candidate.SOURCE_SAFE_STOP
    adapter.set_policy_hold(False)
    f.advance()
    assert adapter.tick().source == f.candidate.SOURCE_POLICY
    adapter.set_policy_hold(True)
    adapter.arm_reset_scan_boundary(1_100_000_000)
    f.clock.ros = 1_100_000_000; f.clock.steady += 20_000_000
    output = adapter.tick()
    assert output is not None and output.source == output.SOURCE_SAFE_STOP
    assert adapter._reset_boundary_suppressed_stamp_ns is None
    assert any(name == 'RESET_SAFE_STOP_BOUNDARY_NOT_SUPPRESSED' for name, _ in f.evidence)


@pytest.mark.parametrize('clock_name', ['ros', 'steady'])
def test_local_safety_single_clock_age_is_enforced(local_adapter, clock_name):
    f = local_adapter; f.adapter.tick(); f.advance()
    assert f.adapter.tick().source == f.candidate.SOURCE_POLICY
    setattr(f.clock, clock_name, getattr(f.clock, clock_name) + 210_000_000)
    assert f.adapter.tick().source == f.candidate.SOURCE_SAFE_STOP
    assert 'COMMAND_STALE_OR_FUTURE' in f.state[-1].intervention_reasons


@pytest.mark.parametrize('field,value,reason', [
    ('admission_token', [0] * 16, 'NOISY_OR_ADMISSION_NOT_VALID'),
    ('admission_state', 0, 'NOISY_OR_ADMISSION_NOT_VALID'),
    ('measured_twist', [float('nan'), 0., 0.], 'NOISY_OR_ADMISSION_NOT_VALID'),
    ('odometry_status', 2, 'NOISY_OR_ADMISSION_NOT_VALID'),
])
def test_local_safety_invalid_noisy_or_admission_selects_real_safe_stop(local_adapter, field, value, reason):
    f = local_adapter; f.adapter.tick(); f.advance()
    f.noisy.sample_sequence += 1
    setattr(f.noisy, field, value)
    f.adapter.on_safety_input(f.noisy)
    msg = f.adapter.tick()
    assert msg.source == msg.SOURCE_SAFE_STOP
    assert not any((msg.twist.linear.x, msg.twist.linear.y, msg.twist.angular.z))
    assert reason in f.state[-1].intervention_reasons


def test_local_safety_rejection_records_candidate_and_selected_zero_identity(local_adapter):
    f = local_adapter; adapter = f.adapter
    adapter.set_policy_hold(True)
    output = adapter.tick()
    assert output.source == output.SOURCE_SAFE_STOP
    event = next(data for name, data in reversed(f.evidence) if name == 'SAFETY_REJECTED')
    assert event['source'] == output.SOURCE_SAFE_STOP
    assert event['sequence'] == output.sequence
    assert event['candidate_source'] == f.candidate.SOURCE_POLICY
    assert event['candidate_sequence'] == f.candidate.sequence
    assert event['candidate_source_instance_id'] == f.candidate.source_instance_id
    assert 'POLICY_HELD' in event['reasons']


def test_r08_pipelined_policy_candidate_stays_held_until_post_ack_admission(local_adapter):
    """An early real candidate cannot produce output before its exact admission opens."""
    import copy
    f = local_adapter; adapter = f.adapter
    from mecanum_nav_rl_interfaces.msg import LocalTrainingSafetyInput

    adapter.set_policy_hold(True)
    assert adapter.tick().source == f.candidate.SOURCE_SAFE_STOP
    adapter.set_stream_enabled(False)
    f.noisy.sample_sequence += 1
    held_input = copy.deepcopy(f.noisy)
    held_input.admission_state = LocalTrainingSafetyInput.ADMISSION_INHIBITED
    held_input.admission_token = [0] * len(held_input.admission_token)
    adapter.on_safety_input(held_input)
    adapter.on_command(f.candidate)
    published_before_admission = len(f.published)
    assert adapter.tick() is None
    assert len(f.published) == published_before_admission
    assert adapter.policy_hold is True and adapter.stream_enabled is False

    f.advance(20_000_000)
    f.noisy.header.stamp = f.stamp(f.clock.ros)
    f.noisy.sample_sequence += 1
    f.noisy.admission_state = LocalTrainingSafetyInput.ADMISSION_POLICY_OPEN
    f.noisy.admission_token = [2] * 16
    adapter.on_safety_input(f.noisy)
    adapter.set_policy_hold(False)
    adapter.set_stream_enabled(True)
    selected = adapter.tick()
    assert selected is not None and selected.source == selected.SOURCE_POLICY, \
        f.state[-1].intervention_reasons
    assert selected.sequence == f.candidate.sequence
    assert len(f.published) == published_before_admission + 1


def test_local_safety_defers_next_identity_input_until_lifecycle_callback(local_adapter):
    """DDS callbacks may deliver the already-bound sample before its lifecycle callback."""
    f = local_adapter
    adapter = f.adapter
    next_life = copy.deepcopy(f.life)
    next_life.sequence += 1
    next_life.episode_generation += 1
    next_life.reset_epoch += 1
    next_life.runtime_generation += 1
    next_life.header.stamp = f.stamp(f.clock.ros)
    next_input = copy.deepcopy(f.noisy)
    next_input.sample_sequence += 1
    next_input.episode_generation = next_life.episode_generation
    next_input.reset_epoch = next_life.reset_epoch
    next_input.runtime_generation = next_life.runtime_generation
    next_input.header.stamp = f.stamp(f.clock.ros)

    adapter.on_safety_input(next_input)

    assert adapter.fault is None
    assert adapter.noisy.sample_sequence == f.noisy.sample_sequence
    assert any(name == 'SAFETY_INPUT_DEFERRED_FOR_LIFECYCLE' for name, _ in f.evidence)
    assert 'SAFETY_INPUT_IDENTITY_PENDING' in adapter._reasons(f.clock.ros, f.clock.steady)
    held = adapter.tick()
    assert held.source == held.SOURCE_SAFE_STOP
    assert not any((held.twist.linear.x, held.twist.linear.y, held.twist.angular.z))
    assert 'SAFETY_INPUT_IDENTITY_PENDING' in f.state[-1].intervention_reasons

    received_ns = f.clock.steady
    adapter.on_lifecycle(next_life)

    assert adapter.fault is None
    assert adapter.identity(adapter.noisy) == adapter.identity(next_life)
    assert adapter.noisy.sample_sequence == next_input.sample_sequence
    assert adapter.noisy_received == received_ns
    assert not any(name == 'SAFETY_INPUT_IDENTITY_PENDING' for name in adapter._reasons(f.clock.ros, f.clock.steady))


def test_local_safety_discards_strictly_older_safety_input_identity(local_adapter):
    f = local_adapter
    bad = copy.deepcopy(f.noisy)
    advanced_life = copy.deepcopy(f.life)
    advanced_life.sequence += 1
    advanced_life.episode_generation += 1
    advanced_life.reset_epoch += 1
    advanced_life.runtime_generation += 1
    advanced_life.header.stamp = f.stamp(f.clock.ros)
    f.adapter.on_lifecycle(advanced_life)
    f.adapter.on_safety_input(bad)
    assert f.adapter.fault is None
    assert f.adapter.noisy is None
    assert any(name == 'SAFETY_INPUT_STALE_CONTEXT_DISCARDED'
               for name, _ in f.evidence)


def test_local_safety_still_faults_incomparable_safety_input_identity(local_adapter):
    f = local_adapter
    bad = copy.deepcopy(f.noisy)
    bad.episode_generation -= 1
    bad.reset_epoch += 1
    f.adapter.on_safety_input(bad)
    assert f.adapter.fault == 'SAFETY_INPUT_IDENTITY'


def test_local_safety_discards_previous_context_input_after_lifecycle_advances(local_adapter):
    f = local_adapter
    stale = copy.deepcopy(f.noisy)
    next_life = copy.deepcopy(f.life)
    next_life.sequence += 1
    next_life.episode_generation += 1
    next_life.reset_epoch += 1
    next_life.runtime_generation += 1
    next_life.header.stamp = f.stamp(f.clock.ros)

    f.adapter.on_lifecycle(next_life)
    assert f.adapter.noisy is None
    f.adapter.on_safety_input(stale)

    assert f.adapter.fault is None
    assert f.adapter.noisy is None
    output = f.adapter.tick()
    assert output.source == output.SOURCE_SAFE_STOP
    assert not any((output.twist.linear.x, output.twist.linear.y,
                    output.twist.angular.z))
    assert any(name == 'SAFETY_INPUT_STALE_CONTEXT_DISCARDED'
               and data['stage'] == 'callback_arrived_after_lifecycle_advance'
               for name, data in f.evidence)


def test_local_safety_discards_pending_input_when_lifecycle_advances_past_it(local_adapter):
    f = local_adapter
    pending_life = copy.deepcopy(f.life)
    pending_life.episode_generation += 1
    pending_life.reset_epoch += 1
    pending_life.runtime_generation += 1
    pending_input = copy.deepcopy(f.noisy)
    pending_input.sample_sequence += 1
    pending_input.episode_generation = pending_life.episode_generation
    pending_input.reset_epoch = pending_life.reset_epoch
    pending_input.runtime_generation = pending_life.runtime_generation
    f.adapter.on_safety_input(pending_input)
    assert f.adapter._pending_safety_input is not None

    later_life = copy.deepcopy(pending_life)
    later_life.sequence += 2
    later_life.episode_generation += 1
    later_life.reset_epoch += 1
    later_life.runtime_generation += 1
    later_life.header.stamp = f.stamp(f.clock.ros)
    f.adapter.on_lifecycle(later_life)

    assert f.adapter.fault is None
    assert f.adapter._pending_safety_input is None
    assert f.adapter.noisy is None
    assert any(name == 'SAFETY_INPUT_STALE_CONTEXT_DISCARDED'
               and data['stage'] == 'lifecycle_advanced_past_pending_input'
               for name, data in f.evidence)


def test_local_safety_identity_pending_expires_without_lifecycle_match(local_adapter):
    f = local_adapter
    future = copy.deepcopy(f.noisy)
    future.sample_sequence += 1
    future.episode_generation += 1
    future.reset_epoch += 1
    future.runtime_generation += 1
    f.adapter.on_safety_input(future)
    f.clock.steady += 2 * f.adapter.safety_period_ns
    output = f.adapter.tick()
    assert output.source == output.SOURCE_SAFE_STOP
    assert f.adapter.fault == 'SAFETY_INPUT_IDENTITY'
    assert f.adapter._pending_safety_input is None


@pytest.mark.parametrize('field,value', [('contact_active', True), ('fault_flags', 1),
    ('coverage_complete', False), ('contact_source_healthy', False),
    ('observed_collision_mask', 1), ('paused', True), ('backend_instance_id', 99)])
def test_local_safety_backend_contact_and_identity_fail_closed(local_adapter, field, value):
    f = local_adapter; f.adapter.tick(); f.advance()
    setattr(f.backend, field, value); f.backend.status_sequence += 1
    f.adapter.on_backend(f.backend)
    message = f.adapter.tick()
    assert message.source == f.candidate.SOURCE_SAFE_STOP
    if field == 'backend_instance_id':
        assert 'BACKEND_IDENTITY' in f.state[-1].intervention_reasons
        return
    assert 'BACKEND_CONTACT_UNHEALTHY' in f.state[-1].intervention_reasons
    evidence = [data for name, data in f.evidence if name == 'BACKEND_CONTACT_GATE_REJECTED']
    assert evidence, f.evidence
    gate = evidence[-1]
    assert gate['status_present'] is True, gate
    assert gate['status_age_valid'] is True, gate
    assert gate['identity_matches'] is True, gate
    assert gate[field] == value, gate


def test_local_safety_backend_contact_gate_records_stale_receive_status(local_adapter):
    """Expose the exact receive-age fact that made the backend gate fail."""
    f = local_adapter; f.adapter.tick(); f.advance()
    f.clock.steady += 200_000_001
    message = f.adapter.tick()
    assert message.source == message.SOURCE_SAFE_STOP
    assert 'BACKEND_CONTACT_UNHEALTHY' in f.state[-1].intervention_reasons
    gate = next(data for name, data in reversed(f.evidence)
        if name == 'BACKEND_CONTACT_GATE_REJECTED')
    assert gate['status_age_ns'] == 220_000_001, gate
    assert gate['status_age_valid'] is False, gate


def test_backend_state_serialization_does_not_hold_safety_tick_lock(local_adapter, monkeypatch):
    """A slow backend snapshot must not block the watchdog-fed Safety tick."""
    import threading
    import rclpy.serialization

    f = local_adapter
    backend = copy.deepcopy(f.backend)
    backend.status_sequence += 1
    original_serialize = rclpy.serialization.serialize_message
    serializing = threading.Event()
    release_serializer = threading.Event()
    tick_completed = threading.Event()

    def blocked_serialize(message):
        serializing.set()
        if not release_serializer.wait(timeout=2.0):
            raise TimeoutError('test serializer release timed out')
        return original_serialize(message)

    monkeypatch.setattr(rclpy.serialization, 'serialize_message', blocked_serialize)
    backend_thread = threading.Thread(target=f.adapter.on_backend, args=(backend,), daemon=True)
    tick_thread = threading.Thread(
        target=lambda: (f.adapter.tick(), tick_completed.set()), daemon=True)
    backend_thread.start()
    try:
        assert serializing.wait(timeout=1.0), 'backend callback did not reach serialization seam'
        tick_thread.start()
        assert tick_completed.wait(timeout=0.05), (
            'Safety tick waited behind backend serialization/copy work')
    finally:
        release_serializer.set()
        backend_thread.join(timeout=1.0)
        if tick_thread.ident is not None:
            tick_thread.join(timeout=1.0)
    assert not backend_thread.is_alive()
    assert tick_thread.ident is not None and not tick_thread.is_alive()
    assert f.adapter.status.status_sequence == backend.status_sequence


def test_local_safety_uses_verified_base_link_scan_transform(local_adapter):
    f = local_adapter; f.adapter.tick(); f.advance()
    assert f.adapter.tick().source == f.candidate.SOURCE_POLICY
    # Điểm gần: khoảng cách phải được tính sau extrinsic x=-0.031765.
    f.scan.ranges[249] = 0.94
    f.adapter.on_scan(f.scan); f.advance()
    assert f.adapter.tick().source == f.candidate.SOURCE_SAFE_STOP
    assert 'STOPPING_ENVELOPE_OCCUPIED' in f.state[-1].intervention_reasons
    f.scan.ranges[249] = float('inf'); f.adapter.on_scan(f.scan)
    f.translation.x = 0.5; f.advance()
    assert f.adapter.tick().source == f.candidate.SOURCE_SAFE_STOP
    assert 'SCAN_EXTRINSIC_UNVERIFIED' in f.state[-1].intervention_reasons


def test_local_safety_same_key_conflict_and_barrier_invalidate_candidate(local_adapter):
    f = local_adapter; f.adapter.tick(); f.advance()
    f.candidate.twist.linear.x = 0.2
    f.adapter.on_command(f.candidate)
    assert f.adapter.tick().source == f.candidate.SOURCE_SAFE_STOP
    assert 'POLICY_SAME_KEY_CONFLICT' in f.state[-1].intervention_reasons
    f.life.sequence += 1; f.life.runtime_generation += 1
    f.life.barrier_stamp = f.stamp(f.clock.ros)
    f.adapter.on_lifecycle(f.life)
    assert f.adapter.command is None and f.adapter.noisy is None
    assert f.adapter.tick().source == f.candidate.SOURCE_SAFE_STOP


def test_local_safety_stream_fence_does_not_emit_or_increment(local_adapter):
    f = local_adapter; a = f.adapter
    a.tick(); before = a.safe_stop_sequence
    a.set_stream_enabled(False)
    for _ in range(10):
        f.advance(); assert a.tick() is None
    assert len(f.published) == 1 and a.safe_stop_sequence == before
    # Disabled output still observes the real timer/clock phase. Without this
    # anchor, the first post-bind POLICY tick can appear to have skipped a
    # scan cutoff that occurred while command streaming was deliberately shut.
    f.advance(10_000_000); assert a.tick() is None
    assert a.last_tick_ros_ns == 1_000_000_000
    assert a._last_scheduled_tick_ros_ns == f.clock.ros == 1_210_000_000
    a.set_stream_enabled(True)
    assert a.tick().source == f.candidate.SOURCE_SAFE_STOP
    assert a.safe_stop_sequence == before + 1


def test_local_safety_node_wires_only_real_local_sources_without_nav2_flags(tmp_path):
    """Constructor production dùng Node/TF giả; không khởi tạo graph ROS."""
    import os
    import subprocess
    import sys
    script = r'''
import json
import sys
from pathlib import Path
from types import SimpleNamespace as NS
import rclpy.node
class CallbackGroup: pass
sys.modules['rclpy.callback_groups'] = NS(
    MutuallyExclusiveCallbackGroup=CallbackGroup,
    ReentrantCallbackGroup=CallbackGroup)
class Node:
    def __init__(self, name, **kwargs):
        self.params = {'use_sim_time': True, 'navigation_mode': 'LOCAL_TRAINING'}
        self.subscriptions, self.timers = [], []
        self.ros_now_ns = 0
    def get_parameter(self, name): return NS(value=self.params[name])
    def get_clock(self): return NS(now=lambda: NS(nanoseconds=self.ros_now_ns))
    def declare_parameter(self, name, value=None): self.params.setdefault(name, value)
    def create_publisher(self, *args): return NS(publish=lambda msg: None)
    def create_subscription(self, message_type, topic, callback, qos, *, callback_group=None):
        self.subscriptions.append((topic, callback, qos, callback_group))
    def create_timer(self, period, callback, callback_group=None, clock=None, autostart=True):
        timer = NS(clock=clock, period=period, callback=callback, callback_group=callback_group)
        self.timers.append(timer)
        return timer
    def destroy_timer(self, timer): self.timers.remove(timer)
rclpy.node.Node = Node
from mecanum_nav_rl.runtime_safety import safety_supervisor_node as module
thread_calls = []
class FakeThread:
    def __init__(self, *, target, name, daemon):
        self.target, self.name, self.daemon = target, name, daemon
        thread_calls.append(('init', name, daemon, target))
    def start(self): thread_calls.append(('start', self.name))
    def join(self, timeout=None): thread_calls.append(('join', self.name, timeout))
module.threading.Thread = FakeThread
module.Buffer = lambda: NS()
module.TransformListener = lambda *args: None
root = Path.cwd()
p = json.loads((root/'ros2_ws/src/mecanum_nav_rl/config/v3/resolved/sim_train_local_training_soak.resolved.json').read_text())['training']['local_training']
sensor = json.loads((root/'artifacts/simulation/roadmap_b_b2/asset_manifest.json').read_text())['sensor']
ctx = dict(session_id='b23-test', config_hash='a'*64, ingress_instance_id=11,
           backend_instance_id=22, policy_source_instance_id=33, safe_stop_source_instance_id=44,
           profile=p, sensor=sensor, sim_estop_release_authorized=True)
events = []
tick_now = [0]
node = module.SafetySupervisorNode(local_training_context=ctx,
    evidence_sink=lambda *args: events.append(args), _steady_now_ns=lambda: tick_now[0])
# Đường callback production không tạo thread snapshot khi chưa opt-in.
from mecanum_nav_rl_interfaces.msg import LocalTrainingSafetyInput
import time
callback = next(cb for topic, cb, _, _ in node.subscriptions
                if topic == '/mecanum/local_training/safety_input')
message = LocalTrainingSafetyInput()
info = NS(received_timestamp=time.time_ns() - 100_000_000,
          source_timestamp=1, publication_sequence_number=7)
before = len(thread_calls)
callback(message, info)
assert not any(call[:2] == ('start', 'local-training-safety-queue-snapshot')
               for call in thread_calls[before:])
assert any(event == 'SAFETY_CRITICAL_CALLBACK_INGRESS' for event, _ in events)
try:
    module.SafetySupervisorNode(local_training_context=ctx, _queue_delay_snapshot='yes')
    raise AssertionError('non-bool snapshot option accepted')
except TypeError:
    pass
opt_events = []
opt = module.SafetySupervisorNode(local_training_context=ctx,
    evidence_sink=lambda *args: opt_events.append(args), _steady_now_ns=lambda: tick_now[0],
    _queue_delay_snapshot=True)
opt_callback = next(cb for topic, cb, _, _ in opt.subscriptions
                    if topic == '/mecanum/local_training/safety_input')
before = len(thread_calls)
for _ in range(4):
    opt_callback(message, info)
assert sum(call[:2] == ('start', 'local-training-safety-queue-snapshot')
           for call in thread_calls[before:]) == 3
assert sum(event == 'SAFETY_CRITICAL_CALLBACK_INGRESS' for event, _ in opt_events) == 4
before = len(thread_calls)
opt._stop_local_training_periodic_timer()
assert not any(call[:2] == ('start', 'local-training-safety-queue-snapshot')
               for call in thread_calls[before:])
# Lỗi tạo thread chẩn đoán không che hành vi callback/fact.
original_start = FakeThread.start
def failed_start(self):
    if self.name == 'local-training-safety-queue-snapshot':
        raise RuntimeError('snapshot thread unavailable')
    return original_start(self)
FakeThread.start = failed_start
fail_events = []
fail_node = module.SafetySupervisorNode(local_training_context=ctx,
    evidence_sink=lambda *args: fail_events.append(args), _steady_now_ns=lambda: tick_now[0],
    _queue_delay_snapshot=True)
fail_callback = next(cb for topic, cb, _, _ in fail_node.subscriptions
                     if topic == '/mecanum/local_training/safety_input')
fail_callback(message, info)
assert any(event == 'SAFETY_CRITICAL_CALLBACK_INGRESS' for event, _ in fail_events)
FakeThread.start = original_start
original_callback = module.LocalTrainingSafetyAdapter.on_safety_input
def callback_error(self, message):
    raise RuntimeError('actual callback failure')
module.LocalTrainingSafetyAdapter.on_safety_input = callback_error
error_events = []
error_node = module.SafetySupervisorNode(local_training_context=ctx,
    evidence_sink=lambda *args: error_events.append(args), _steady_now_ns=lambda: tick_now[0])
error_callback = next(cb for topic, cb, _, _ in error_node.subscriptions
                      if topic == '/mecanum/local_training/safety_input')
try:
    error_callback(message, info)
    raise AssertionError('callback error swallowed')
except RuntimeError as error:
    assert str(error) == 'actual callback failure'
assert any(event == 'SAFETY_CRITICAL_CALLBACK_INGRESS' for event, _ in error_events)
module.LocalTrainingSafetyAdapter.on_safety_input = original_callback
assert {s[0] for s in node.subscriptions} == {'/scan', '/mecanum/cmd_policy',
 '/mecanum/safety_lifecycle_state', '/mecanum/local_training/safety_input', '/mecanum/local_training/backend_state'}
groups = {topic: group for topic, _, _, group in node.subscriptions}
ordered_topics = [topic for topic, _, _, _ in node.subscriptions]
policy_group = groups['/mecanum/cmd_policy']
assert isinstance(policy_group, CallbackGroup)
assert groups['/mecanum/local_training/safety_input'] is policy_group
assert ordered_topics.index('/mecanum/local_training/safety_input') < ordered_topics.index('/mecanum/cmd_policy')
assert groups['/mecanum/local_training/backend_state'] is None
assert len(node.timers) == 1 and node.timers[0].period == 0.02
assert node.timers[0].clock.clock_type == rclpy.clock.ClockType.STEADY_TIME
assert node.timers[0].callback == node._start_local_training_periodic_timer
assert node._local_training_phase_timer is node.timers[0]
assert node._local_training_timer_thread is None
assert node._local_training_timer_stop.is_set() is False
tick_now[0] = 20_000_000
node.timers[0].callback()
assert len(node.timers) == 0
assert node._local_training_phase_timer is None
assert node._local_training_timer_thread.name == 'local-training-safety-periodic-tick'
assert node._local_training_timer_thread.daemon is True
assert node._local_training_timer_thread.target == node._run_local_training_steady_timer
assert ('start', 'local-training-safety-periodic-tick') in thread_calls
phase = next(fields for event, fields in events if event == 'SAFETY_TIMER_PHASE_STARTED')
assert phase['initial_offset_ns'] == 20_000_000
assert phase['actual_initial_delay_ns'] == 20_000_000
assert phase['period_ns'] == 20_000_000
assert phase['clock'] == 'steady'
assert phase['driver'] == 'dedicated_thread'
assert node.local_training.policy_hold is True
assert not hasattr(node, '_core')
ticks = []
node.local_training.tick = lambda: ticks.append(tick_now[0])
import time
thread_cpu = [0]
def fake_thread_time_ns():
    thread_cpu[0] += 1000
    return thread_cpu[0]
time.thread_time_ns = fake_thread_time_ns
for tick_now[0] in (0, 20_000_000, 100_000_000):
    node._tick_local_training_steady()
overruns = [(event, fields) for event, fields in events if event == 'SAFETY_TIMER_OVERRUN']
assert ticks == [0, 20_000_000, 100_000_000]
assert len(overruns) == 1 and overruns[0][1] == {
    'clock':'steady', 'previous_tick_ns':20_000_000, 'current_tick_ns':100_000_000,
    'gap_ns':80_000_000, 'period_ns':20_000_000,
    'previous_callback_wall_ns':0, 'previous_callback_cpu_ns':1000,
    'missed_periods_lower_bound':3,
    'subscription_callback_work_since_previous_tick':{}}
node._local_training_last_timer_ns = None
tick_now[0] = 200_000_000
node.local_training.tick = lambda: tick_now.__setitem__(0, tick_now[0] + 25_000_000)
node._tick_local_training_steady()
slow = [(event, fields) for event, fields in events if event == 'SAFETY_TIMER_CALLBACK_SLOW']
assert len(slow) == 1 and slow[0][1] == {
    'clock':'steady', 'started_ns':200_000_000, 'completed_ns':225_000_000,
    'callback_wall_ns':25_000_000, 'callback_thread_cpu_ns':1000,
    'period_ns':20_000_000, 'tick_phase_timing':None}
node._stop_local_training_periodic_timer()
assert node._local_training_timer_stop.is_set() is True
assert ('join', 'local-training-safety-periodic-tick', 0.1) in thread_calls

# Exercise the real main() branch with fake ROS/executor boundaries. LOCAL_TRAINING
# stops its dedicated steady Safety thread before executor and node teardown; NAV2
# keeps the existing rclpy.spin path.
executor_calls = []
class FakeExecutor:
    def __init__(self, *, num_threads): executor_calls.append(('init', num_threads))
    def add_node(self, value): executor_calls.append(('add', value.mode))
    def spin(self): executor_calls.append(('spin',))
    def shutdown(self): executor_calls.append(('shutdown',))
sys.modules['rclpy.executors'] = NS(MultiThreadedExecutor=FakeExecutor)
module.rclpy.init = lambda args=None: executor_calls.append(('ros_init',))
module.rclpy.shutdown = lambda: executor_calls.append(('ros_shutdown',))
module.rclpy.spin = lambda value: executor_calls.append(('single_spin', value.mode))
class MainNode:
    def __init__(self, mode): self.mode = mode
    def get_parameter(self, name): return NS(value=self.mode)
    def _start_local_training_liveness_monitor(self):
        executor_calls.append(('liveness_start', self.mode))
    def _stop_local_training_liveness_monitor(self):
        executor_calls.append(('liveness_stop', self.mode))
    def _stop_local_training_periodic_timer(self):
        executor_calls.append(('safety_timer_stop', self.mode))
    def destroy_node(self): executor_calls.append(('destroy', self.mode))
for mode in ('LOCAL_TRAINING', 'NAV2_BASELINE'):
    module.SafetySupervisorNode = lambda mode=mode: MainNode(mode)
    module.main([])
assert ('init', 4) in executor_calls and ('add', 'LOCAL_TRAINING') in executor_calls
assert ('liveness_start', 'LOCAL_TRAINING') in executor_calls
assert ('liveness_stop', 'LOCAL_TRAINING') in executor_calls
assert ('safety_timer_stop', 'LOCAL_TRAINING') in executor_calls
assert executor_calls.index(('safety_timer_stop', 'LOCAL_TRAINING')) < executor_calls.index(('shutdown',))
assert ('liveness_start', 'NAV2_BASELINE') not in executor_calls
assert ('single_spin', 'NAV2_BASELINE') in executor_calls
assert executor_calls.count(('shutdown',)) == 1
'''
    result = subprocess.run([sys.executable, '-c', script], cwd=Path(__file__).resolve().parents[4],
                            env=dict(os.environ), capture_output=True, text=True, timeout=10)
    assert result.returncode == 0, result.stdout + result.stderr


def test_safety_input_serialization_does_not_hold_safety_tick_lock(local_adapter, monkeypatch):
    """Tick thật tiếp tục khi serializer input bị giữ; receive time giữ nguyên."""
    import threading
    import rclpy.serialization

    f = local_adapter
    message = copy.deepcopy(f.noisy)
    message.sample_sequence += 1
    received_ns = f.clock.steady
    entered = threading.Event()
    release = threading.Event()
    tick_done = threading.Event()
    errors = []
    outputs = []
    f.adapter.set_policy_hold(True)
    original = rclpy.serialization.serialize_message

    def blocked_serialize(value):
        if value is message:
            entered.set()
            if not release.wait(2.0):
                raise TimeoutError('serializer did not release')
        return original(value)

    def callback():
        try:
            f.adapter.on_safety_input(message)
        except BaseException as error:
            errors.append(error)

    def tick():
        try:
            outputs.append(f.adapter.tick())
            tick_done.set()
        except BaseException as error:
            errors.append(error)

    monkeypatch.setattr(rclpy.serialization, 'serialize_message', blocked_serialize)
    producer = threading.Thread(target=callback, daemon=True)
    consumer = threading.Thread(target=tick, daemon=True)
    producer.start()
    try:
        assert entered.wait(1.0)
        consumer.start()
        assert tick_done.wait(0.1), 'tick bị chặn bởi serializer input'
        f.clock.steady += 10_000_000
    finally:
        release.set()
        producer.join(1.0)
        if consumer.ident is not None:
            consumer.join(1.0)
    assert not producer.is_alive() and not consumer.is_alive() and not errors
    assert outputs[0].source == outputs[0].SOURCE_SAFE_STOP
    assert f.adapter.noisy.sample_sequence == message.sample_sequence
    assert f.adapter.noisy_received == received_ns


def test_safety_input_snapshot_rechecks_lifecycle_after_concurrent_advance(local_adapter, monkeypatch):
    """Lifecycle mới trong lúc snapshot làm input cũ bị loại, không khôi phục admission."""
    import threading
    import rclpy.serialization

    f = local_adapter
    message = copy.deepcopy(f.noisy)
    message.sample_sequence += 1
    next_life = copy.deepcopy(f.life)
    next_life.sequence += 1
    next_life.episode_generation += 1
    next_life.reset_epoch += 1
    next_life.runtime_generation += 1
    entered, release = threading.Event(), threading.Event()
    errors = []
    original = rclpy.serialization.serialize_message

    def blocked(value):
        if value is message:
            entered.set()
            if not release.wait(2.0):
                raise TimeoutError('serializer did not release')
        return original(value)

    def callback():
        try:
            f.adapter.on_safety_input(message)
        except BaseException as error:
            errors.append(error)

    monkeypatch.setattr(rclpy.serialization, 'serialize_message', blocked)
    producer = threading.Thread(target=callback, daemon=True)
    producer.start()
    try:
        assert entered.wait(1.0)
        f.adapter.on_lifecycle(next_life)
    finally:
        release.set()
        producer.join(1.0)
    assert not producer.is_alive() and not errors
    assert f.adapter.fault is None and f.adapter.noisy is None
    assert any(name == 'SAFETY_INPUT_STALE_CONTEXT_DISCARDED'
        and data['stage'] == 'callback_arrived_after_lifecycle_advance'
        for name, data in f.evidence)
    output = f.adapter.tick()
    assert output.source == output.SOURCE_SAFE_STOP


def test_safety_input_invalid_identity_rejects_before_serialization(local_adapter, monkeypatch):
    import rclpy.serialization

    bad = copy.deepcopy(local_adapter.noisy)
    bad.session_id = 'invalid'
    monkeypatch.setattr(rclpy.serialization, 'serialize_message',
        lambda message: pytest.fail('invalid input must not be serialized'))
    local_adapter.adapter.on_safety_input(bad)
    assert local_adapter.adapter.fault == 'SAFETY_INPUT_IDENTITY'


def test_liveness_monitor_stack_capture_does_not_read_source_lines(monkeypatch):
    """Thu frame hữu hạn mà không đợi source reader trong monitor thật."""
    import linecache
    import threading
    import time
    from types import SimpleNamespace
    from mecanum_nav_rl.runtime_safety.safety_supervisor_node import SafetySupervisorNode

    calls = []
    original = linecache.getlines
    def tracked_getlines(*args, **kwargs):
        if threading.current_thread().name == 'local-training-safety-liveness-monitor':
            calls.append(args[0])
        return original(*args, **kwargs)
    monkeypatch.setattr(linecache, 'getlines', tracked_getlines)
    node = object.__new__(SafetySupervisorNode)
    events = []
    node.local_training = SimpleNamespace(emit=lambda *item: events.append(item))
    node.get_clock = lambda: SimpleNamespace(now=lambda: SimpleNamespace(nanoseconds=123))
    node._local_training_last_callback_entry_ns = time.monotonic_ns()-90_000_000
    node._start_local_training_liveness_monitor()
    try:
        deadline = time.monotonic()+1.0
        while not events and time.monotonic() < deadline:
            time.sleep(0.005)
    finally:
        node._stop_local_training_liveness_monitor()
    assert len(events) == 1
    assert not calls, 'liveness monitor đã đọc source text trong lúc capture'
    frames = [frame for thread in events[0][1]['executor_threads'] for frame in thread['stack']]
    assert frames and all(set(frame) == {'file', 'line', 'function'} for frame in frames)
    facts = events[0][1]
    assert facts['stack_frame_limit'] == 8
    assert facts['observed_ns'] <= facts['capture_started_ns'] <= facts['capture_completed_ns']
    assert all(len(thread['stack']) <= 8 for thread in facts['executor_threads'])
    assert not node._local_training_liveness_thread.is_alive()


def test_adapter_wait_diagnostic_does_not_hold_real_lock():
    import threading
    from mecanum_nav_rl.runtime_safety.safety_supervisor_node import _MeasuredAdapterRLock
    sink_entered, sink_release, second_entered = threading.Event(), threading.Event(), threading.Event()
    records = []
    def sink(name, facts):
        records.append((threading.current_thread().name, name, facts))
        if name == 'SAFETY_ADAPTER_LOCK_WAIT' and threading.current_thread().name == 'waiter':
            sink_entered.set()
            if not sink_release.wait(2): raise RuntimeError('sink timeout')
    lock = _MeasuredAdapterRLock(threading.RLock(), emit=sink, threshold_ns=0)
    def waiter():
        with lock:
            pass
    def second():
        with lock:
            second_entered.set()
    first = threading.Thread(target=waiter, name='waiter')
    other = threading.Thread(target=second, name='second')
    try:
        first.start()
        assert sink_entered.wait(1)
        other.start()
        progressed = second_entered.wait(.2)
    finally:
        sink_release.set()
        first.join(2)
        if other.ident is not None: other.join(2)
    assert not first.is_alive() and not other.is_alive()
    assert progressed
    own = [name for thread_name, name, _ in records if thread_name == 'waiter']
    assert own == ['SAFETY_ADAPTER_LOCK_WAIT', 'SAFETY_ADAPTER_LOCK_HOLD']


def test_adapter_wait_staged_nested_order_overflow_and_root_exception():
    import threading
    from mecanum_nav_rl.runtime_safety.safety_supervisor_node import _MeasuredAdapterRLock
    events = []
    lock = _MeasuredAdapterRLock(threading.RLock(), emit=lambda *item: events.append(item), threshold_ns=0)
    with lock:
        with lock:
            assert events == []
        assert events == []
    assert [name for name, _ in events] == ['SAFETY_ADAPTER_LOCK_WAIT',
        'SAFETY_ADAPTER_LOCK_WAIT', 'SAFETY_ADAPTER_LOCK_HOLD']
    events.clear()
    with lock:
        for _ in range(132):
            with lock:
                pass
    assert sum(name == 'SAFETY_ADAPTER_LOCK_WAIT' for name, _ in events) == 128
    assert [facts['count'] for name, facts in events if name == 'SAFETY_ADAPTER_LOCK_WAIT_DROPPED'] == [5]
    assert events[-1][0] == 'SAFETY_ADAPTER_LOCK_HOLD'
    def broken_sink(*_args):
        raise RuntimeError('sink error')
    lock._emit = broken_sink
    with pytest.raises(ValueError, match='original failure'):
        with lock:
            raise ValueError('original failure')
    acquired = threading.Event()
    def acquire_after_error():
        with lock:
            acquired.set()
    thread = threading.Thread(target=acquire_after_error)
    thread.start(); thread.join(1)
    assert acquired.is_set() and not thread.is_alive()


def test_adapter_wait_sink_does_not_block_real_stream_control(local_adapter):
    import threading
    from mecanum_nav_rl.runtime_safety.safety_supervisor_node import _MeasuredAdapterRLock
    adapter = local_adapter.adapter
    entered, release, completed = threading.Event(), threading.Event(), threading.Event()
    def sink(name, _facts):
        if name == 'SAFETY_ADAPTER_LOCK_WAIT' and threading.current_thread().name == 'waiter':
            entered.set()
            if not release.wait(2): raise RuntimeError('test sink timeout')
    adapter.lock = _MeasuredAdapterRLock(adapter.lock, emit=sink, threshold_ns=0)
    first = threading.Thread(target=lambda: adapter.set_stream_enabled(False), name='waiter')
    second = threading.Thread(target=lambda: (adapter.set_stream_enabled(True), completed.set()), name='second')
    try:
        first.start()
        assert entered.wait(1)
        second.start()
        assert completed.wait(.2)
        assert adapter.stream_enabled is True
        assert adapter.policy_hold is True
    finally:
        release.set()
        first.join(2)
        if second.ident is not None: second.join(2)
    assert not first.is_alive() and not second.is_alive()


def test_try_disable_stream_returns_without_mutation_while_selector_is_held(local_adapter):
    import threading
    from mecanum_nav_rl.runtime_safety.safety_supervisor_node import _MeasuredAdapterRLock

    adapter = local_adapter.adapter
    adapter.lock = _MeasuredAdapterRLock(threading.RLock(), emit=lambda *_: None)
    adapter.set_stream_enabled(True)
    adapter.set_policy_hold(False)
    results = []
    thread = threading.Thread(target=lambda: results.append(adapter.try_disable_stream()))
    with adapter.lock:
        thread.start()
        thread.join(.5)
        assert not thread.is_alive()
        assert results == [False]
        assert adapter.stream_enabled and not adapter.policy_hold
    assert adapter.try_disable_stream() is True
    assert not adapter.stream_enabled and adapter.policy_hold
    adapter.set_stream_enabled(True)
    assert adapter.stream_enabled
