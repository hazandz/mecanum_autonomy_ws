"""Biên deadline/ownership worker bằng I/O fakes, không tạo ROS context."""
import ast
import asyncio
import json
import shutil
import threading
import textwrap
import time
from pathlib import Path
from types import SimpleNamespace as NS
import pytest
import mecanum_nav_rl.runtime_simulation.b23_runner as runner_module
from mecanum_nav_rl.runtime_simulation.b23_runner import (
    create_heartbeat_trace_staging_directory,
    TrainingWorkerIO, case_environment, case_fault_hooks, technical_outcome,
    QueuedRunEvidence, RunEvidence,
    policy_bind_launch_window_remaining_ns, policy_bind_launch_window_ready,
    verify_r01b_external_pause_rejection, verify_r01_pause_ack_failure,
    verify_r02_policy_order, r02a_native_admission_row,
    verify_r02f_safety_hold, verify_r02_late_receipt_rejected,
    verify_r02c_safe_stop_close,
    verify_r02e_prebind_admission_rejected, verify_r02e_safety_input_enqueued,
    verify_r02g_close, r02g_inhibit_operation,
    await_r02g_exact_safe_stop_application,
    drain_final_publication_before_close, drain_r02g_final_publication,
    r02g_close_admission,
    verify_r03_receipt_fault, install_r04_delivery_fault,
    enable_r04_adapter_fault_dispatch, verify_r04_stale_delivery,
    r04_policy_step_fault_plan,
    await_r04a_production_rejection, await_r04a_post_rejection_zero,
    await_r04a_delayed_callback,
    verify_r04a_next_step_blocked,
    verify_r04a_zero_baseline, abort_r04a_pending_step_if_active,
    verify_r04c_next_step_blocked, verify_r04c_stale_rejection_and_zero,
    verify_r04c_stale_issuance_commit_rejected, require_r04c_fault_state,
    verify_r05_contact_query_revocation,
    expected_r05_revoked_query_ack, verify_r07a_unexpected_pause, policy_receipt_count,
    verify_r07a_resumed_inhibition, policy_step_identities,
    verify_r07b_revocation, verify_r07b_backend_restart,
    verify_owned_restart_request, verify_r07c_backend_restart,
    verify_r07d_final_publisher_restart, prepare_r07d_final_publisher_restart,
    pin_initial_final_publisher_identity, same_process_identity,
    query_replacement_backend_then_inhibit, verify_r09a_goal_settle,
    verify_r09b_task_contact, require_r09_scenario,
    should_emit_policy_cutoff_pending, worker_latency_diagnostic,
    policy_cutoff_attempt_batch, policy_cutoff_pending_preference,
    exception_cause_chain,
    safety_executor_cycle_diagnostic,
    parse_worker_scheduler_snapshot, worker_thread_identity_snapshot,
    worker_async_task_snapshot, spin_ready_callback_batch,
    spin_worker_executor_until_stopped, spin_receipt_executor_until_stopped,
    spin_backend_status_executor_until_stopped,
    node_is_owned_by_worker_executor,
    enqueue_ros_clock_catchup,
    dds_receive_steady_timestamp,
    physics_join_gap_with_ingress_window,
    ingress_receipt_snapshot, ingress_physics_pair_snapshot,
    instrument_executor_waits,
    r08_final_callback_diagnostic,
    is_zero_final_receipt_command,
    b23_local_training_receipt_qos,
)


def raw_dds_message_info(monkeypatch, system_ns=1_000_000_000):
    monkeypatch.setattr(runner_module.time, 'time_ns', lambda:system_ns)
    return {'source_timestamp':system_ns, 'received_timestamp':system_ns}


def test_final_receipt_zero_check_reads_twist_axes_not_message_truthiness():
    zero = NS(final_command=NS(linear=NS(x=0.0, y=0.0), angular=NS(z=0.0)))
    moving = NS(final_command=NS(linear=NS(x=0.0, y=0.01), angular=NS(z=0.0)))
    missing = NS(final_command=NS())
    assert is_zero_final_receipt_command(zero)
    assert not is_zero_final_receipt_command(moving)
    assert not is_zero_final_receipt_command(missing)


def test_policy_input_waiter_wakes_on_exact_callback_without_polling_delay():
    async def scenario():
        io = TrainingWorkerIO.__new__(TrainingWorkerIO)
        io._policy_input_loop = asyncio.get_running_loop()
        io._policy_input_event = asyncio.Event()
        io.deadline_ns = time.monotonic_ns() + 1_000_000_000
        io.now = time.monotonic_ns
        io.check = lambda **_kwargs: None
        ready = threading.Event()

        def callback_thread():
            time.sleep(0.01)
            ready.set()
            io._notify_policy_input_waiter()

        callback = threading.Thread(target=callback_thread)
        callback.start()
        started = time.monotonic()
        result = await io.until_policy_input(lambda: ready.is_set() or None,
            deadline_ns=io.deadline_ns, phase='test exact callback wake')
        elapsed = time.monotonic() - started
        callback.join(timeout=1)
        assert result is True
        assert elapsed < 0.1

    asyncio.run(scenario())


def test_backend_application_waiter_wakes_on_retained_status_callback():
    async def scenario():
        io = TrainingWorkerIO.__new__(TrainingWorkerIO)
        io._backend_application_loop = asyncio.get_running_loop()
        io._backend_application_event = asyncio.Event()
        io.deadline_ns = time.monotonic_ns() + 1_000_000_000
        io.now = time.monotonic_ns
        io.check = lambda **_kwargs: None
        application = {}

        def callback_thread():
            time.sleep(0.01)
            application['exact'] = {'publish_sequence': 21, 'received_ns': time.monotonic_ns()}
            io._notify_backend_application_waiter(21, application['exact']['received_ns'])

        callback = threading.Thread(target=callback_thread)
        callback.start()
        started = time.monotonic()
        result = await io.until_backend_application(lambda: application.get('exact'),
            deadline_ns=io.deadline_ns, phase='exact application callback wake')
        elapsed = time.monotonic() - started
        callback.join(timeout=1)
        assert result['publish_sequence'] == 21
        assert elapsed < 0.1

    asyncio.run(scenario())


def test_heartbeat_trace_staging_directory_is_run_bound_and_private(tmp_path):
    tmp_path.chmod(0o700)
    root, trace = create_heartbeat_trace_staging_directory(
        'B23_R08_TEST001', temp_root=tmp_path)
    assert root.parent == tmp_path
    assert root.name.startswith('b23-hbtrace-b23_r08_test001-')
    assert root.stat().st_mode & 0o777 == 0o700
    assert trace.stat().st_mode & 0o777 == 0o700
    assert trace.is_dir()
    with pytest.raises(ValueError, match='run ID invalid'):
        create_heartbeat_trace_staging_directory('../B23_BAD', temp_root=tmp_path)
    default_root, default_trace = create_heartbeat_trace_staging_directory(
        'B23_R08_DEFAULT_TMP001')
    try:
        assert default_root.parent == Path('/tmp')
        assert default_trace.is_dir()
        assert default_root.stat().st_mode & 0o777 == 0o700
    finally:
        shutil.rmtree(default_root)


def test_b23_receipt_reader_retains_bounded_history_without_changing_publisher_contract():
    from rclpy.qos import HistoryPolicy, ReliabilityPolicy, DurabilityPolicy
    qos = b23_local_training_receipt_qos()
    assert qos.history == HistoryPolicy.KEEP_LAST
    assert qos.depth == 64
    assert qos.reliability == ReliabilityPolicy.RELIABLE
    assert qos.durability == DurabilityPolicy.TRANSIENT_LOCAL


def test_worker_failure_evidence_preserves_exception_cause_chain():
    try:
        try:
            raise ValueError('callback source detail')
        except ValueError as cause:
            raise RuntimeError('executor callback failed') from cause
    except RuntimeError as error:
        assert exception_cause_chain(error) == [
            {'type':'builtins.RuntimeError', 'repr':"RuntimeError('executor callback failed')"},
            {'type':'builtins.ValueError', 'repr':"ValueError('callback source detail')"},
        ]


def test_ingress_history_snapshots_are_safe_during_callback_appends():
    from collections import deque
    from mecanum_nav_rl.core.issued_command_cutoff import ReceiptSource

    ingress = NS(lock=threading.RLock(), receipts=deque(maxlen=128),
        physics_pairs=deque(maxlen=64))
    stop = threading.Event()
    failures = []

    def callback_writer():
        try:
            sequence = 0
            while not stop.is_set():
                sequence += 1
                with ingress.lock:
                    ingress.receipts.append(NS(source=ReceiptSource.POLICY,
                        final_publish_sequence=sequence))
                    ingress.physics_pairs.append(NS(iteration=sequence))
        except BaseException as error:
            failures.append(error)

    writer = threading.Thread(target=callback_writer, name='fake-ingress-callback')
    writer.start()
    try:
        for _ in range(5000):
            receipts = ingress_receipt_snapshot(ingress)
            pairs = ingress_physics_pair_snapshot(ingress)
            assert isinstance(receipts, tuple) and len(receipts) <= 128
            assert isinstance(pairs, tuple) and len(pairs) <= 64
            # Iteration is the operation that raised in the consumed R01a run.
            tuple(item.final_publish_sequence for item in receipts)
            tuple(item.iteration for item in pairs)
    finally:
        stop.set()
        writer.join(timeout=2)
    assert not writer.is_alive()
    assert failures == []


def test_worker_latency_diagnostic_separates_wall_gap_from_thread_cpu():
    assert worker_latency_diagnostic(started_ns=100, completed_ns=20_000_101,
        thread_cpu_started_ns=40, thread_cpu_completed_ns=60) == {
            'wall_ns':20_000_001, 'thread_cpu_ns':20,
            'non_cpu_wait_lower_bound_ns':19_999_981,
            'threshold_ns':20_000_000}
    assert worker_latency_diagnostic(started_ns=100, completed_ns=20_000_101,
        thread_cpu_started_ns=40, thread_cpu_completed_ns=20_000_040) == {
            'wall_ns':20_000_001, 'thread_cpu_ns':20_000_000,
            'non_cpu_wait_lower_bound_ns':1,
            'threshold_ns':20_000_000}
    assert worker_latency_diagnostic(started_ns=1, completed_ns=2,
        thread_cpu_started_ns=1, thread_cpu_completed_ns=2) is None
    assert worker_latency_diagnostic(started_ns=100, completed_ns=20_000_101,
        thread_cpu_started_ns=40, thread_cpu_completed_ns=60,
        process_cpu_started_ns=50, process_cpu_completed_ns=10_000_050) == {
            'wall_ns':20_000_001, 'thread_cpu_ns':20,
            'non_cpu_wait_lower_bound_ns':19_999_981,
            'threshold_ns':20_000_000, 'process_cpu_ns':10_000_000,
            'process_non_cpu_wait_lower_bound_ns':10_000_001}
    with pytest.raises(ValueError, match='moved backward'):
        worker_latency_diagnostic(started_ns=2, completed_ns=1,
            thread_cpu_started_ns=1, thread_cpu_completed_ns=2)


def test_backend_slow_callback_records_stage_timing_with_status_identity(monkeypatch):
    from collections import deque
    from mecanum_nav_rl_interfaces.msg import SimulationContactState
    from rclpy.serialization import serialize_message

    worker = object.__new__(TrainingWorkerIO)
    worker.now = lambda:100
    events = []
    worker.emit = lambda event, facts: events.append((event, facts))
    worker._last_dds_publication_sequences = {}
    worker._physics_source_ingress_recent = deque(maxlen=64)
    worker.fault_hooks = set()
    worker.descriptor = {'backend_instance_id':41}
    worker.ingress = NS(backend_state=None)
    worker._r07c_restart_started_ns = None
    clock = {'ns':0}
    monkeypatch.setattr(runner_module.time, 'monotonic_ns',
        lambda: clock.__setitem__('ns', clock['ns'] + 5_000_000) or clock['ns'])

    status = SimulationContactState()
    status.backend_instance_id = 41
    status.status_sequence = 27
    status.physics_iteration = 19
    status.header.stamp.nanosec = 190_000_000
    worker.observed_callback(SimulationContactState,
        '/mecanum/local_training/backend_state',
        lambda _message, received_steady_ns=None: None)(
            serialize_message(status), raw_dds_message_info(monkeypatch))

    slow = next(facts for event, facts in events if event == 'B23_INGRESS_CALLBACK_SLOW')
    assert slow['callback_stages']['message_identity'] == {
        'status_sequence':27, 'physics_iteration':19,
        'source_stamp_ns':190_000_000}
    assert slow['callback_stages']['metadata_ns'] > 0
    assert slow['callback_stages']['deserialize_ns'] > 0
    assert slow['callback_stages']['pre_dispatch_ns'] > 0
    assert slow['callback_stages']['state_machine_dispatch_ns'] > 0


@pytest.mark.parametrize('mode', ['mapped', 'missing', 'mismatch', 'error', 'disabled'])
def test_backend_take_diagnostic_keeps_exact_callback_identity_and_failure_semantics(monkeypatch, mode):
    from collections import deque
    from mecanum_nav_rl_interfaces.msg import SimulationContactState
    from rclpy.serialization import serialize_message
    worker = object.__new__(TrainingWorkerIO)
    worker.now = lambda:1000
    worker.emit = lambda *_:None
    worker._last_dds_publication_sequences = {}
    worker._physics_source_ingress_recent = deque(maxlen=64)
    worker._lock_attribution = mode != 'disabled'
    worker._backend_take_probe_status = 'installed'
    worker.fault_hooks = set()
    worker.descriptor = {'backend_instance_id':41}
    worker.ingress = NS(backend_state=None)
    worker._r07c_restart_started_ns = None
    message = SimulationContactState()
    message.backend_instance_id, message.status_sequence, message.physics_iteration = 41, 27, 19
    message.header.stamp.nanosec = 190_000_000
    delivered = []
    wall = 2_000_000_000
    monkeypatch.setattr(runner_module.time, 'time_ns', lambda:wall)
    if mode == 'error':
        def fail(*_args, **_kwargs): raise ValueError('diagnostic only')
        monkeypatch.setattr(runner_module, 'backend_take_diagnostic', fail)
    dispatch = {'ready_selected_ns':900, 'wait_started_ns':800,
        'take_started_ns':900, 'take_returned_ns':910, 'take_clock_before_ns':920,
        'take_returned_system_ns':wall-75, 'take_clock_after_ns':930}
    if mode == 'missing': dispatch.pop('take_started_ns')
    if mode == 'mismatch': dispatch['take_returned_system_ns'] -= 2_000_000
    runner_module._B23_EXECUTOR_DISPATCH.current = dispatch
    try:
        worker.observed_callback(SimulationContactState, '/mecanum/local_training/backend_state',
            lambda value, received_steady_ns=None:delivered.append((value, received_steady_ns)))(
                serialize_message(message), {'source_timestamp':wall-150,
                    'received_timestamp':wall-150, 'publication_sequence_number':9})
    finally:
        runner_module._B23_EXECUTOR_DISPATCH.current = None
    assert len(delivered) == 1 and delivered[0][0].physics_iteration == 19
    row = worker._physics_source_ingress_recent[-1]
    assert (row['physics_iteration'], row['status_sequence'], row['publication_sequence_number']) == (19, 27, 9)
    if mode == 'disabled':
        assert 'backend_take' not in row
    else:
        trace = row['backend_take']
        assert trace['status'] == ('MAPPED_BRACKET' if mode == 'mapped' else 'UNKNOWN')
        if mode == 'mapped':
            assert trace['dds_to_take_start_estimate_ns'] == 50
            assert trace['take_clock_bracket_ns'] == 10 and trace['clock_offset_delta_ns'] == 0
        if mode == 'missing': assert trace['reason'] == 'clock_or_take_absent'
        if mode == 'mismatch': assert trace['reason'] == 'clock_map_mismatch'
        if mode == 'error': assert trace['reason'] == 'diagnostic_error'


def test_delayed_backend_status_diagnostics_run_after_production_dispatch(monkeypatch):
    from collections import deque
    from mecanum_nav_rl_interfaces.msg import SimulationContactState
    from rclpy.serialization import serialize_message

    worker = object.__new__(TrainingWorkerIO)
    worker.now = lambda:2_000_000_000
    events = []
    order = []
    def record_event(event, facts):
        events.append((event, facts))
        if event in ('BACKEND_STATUS_DDS_RECEIVE_AGE',
                'R08_APPLIED_STATUS_CLOCK_JOIN'):
            order.append(event)
    worker.emit = record_event
    worker._last_dds_publication_sequences = {}
    worker._physics_source_ingress_recent = deque(maxlen=64)
    worker.fault_hooks = set()
    worker.descriptor = {'backend_instance_id':41}
    worker.ingress = NS(backend_state=NS(
        status_sequence=26, physics_iteration=18),
        r08_selected_application_sequence=7)
    worker._r07c_restart_started_ns = None
    monkeypatch.setattr(runner_module.time, 'monotonic_ns', iter(range(1, 100)).__next__)
    monkeypatch.setattr(runner_module.time, 'time_ns', lambda:1_000_000_000)
    monkeypatch.setattr(runner_module, 'worker_thread_identity_snapshot',
        lambda **_kwargs:pytest.fail('backend callback captured thread stacks'))

    status = SimulationContactState()
    status.backend_instance_id = 41
    status.status_sequence = 27
    status.physics_iteration = 19
    status.applied_receipt_valid = True
    status.applied_final_publish_sequence = 7
    status.applied_physics_iteration = 18
    status.header.stamp.nanosec = 190_000_000
    def production_dispatch(*_args, **_kwargs):
        order.append('production_dispatch')
    worker.observed_callback(SimulationContactState,
        '/mecanum/local_training/backend_state', production_dispatch)(
            serialize_message(status), {
                'source_timestamp':900_000_000,
                'received_timestamp':900_000_000,
                'publication_sequence_number':19})

    age = next(facts for event, facts in events
        if event == 'BACKEND_STATUS_DDS_RECEIVE_AGE')
    join = next(facts for event, facts in events
        if event == 'R08_APPLIED_STATUS_CLOCK_JOIN')
    assert age['status_sequence'] == 27
    assert join['publish_sequence'] == 7
    assert order == ['production_dispatch',
        'BACKEND_STATUS_DDS_RECEIVE_AGE', 'R08_APPLIED_STATUS_CLOCK_JOIN']


def test_backend_delay_diagnostics_are_bounded_per_topic_and_not_duplicated(monkeypatch):
    from collections import deque
    from mecanum_nav_rl_interfaces.msg import SimulationContactState
    from rclpy.serialization import serialize_message

    worker = object.__new__(TrainingWorkerIO)
    worker.now = lambda:10_000_000_000
    events = []
    worker.emit = lambda event, facts: events.append((event, facts))
    worker._last_dds_publication_sequences = {}
    worker._physics_source_ingress_recent = deque(maxlen=64)
    worker.fault_hooks = set()
    worker.descriptor = {'backend_instance_id':41}
    worker.ingress = NS(backend_state=None)
    worker._r07c_restart_started_ns = None
    monkeypatch.setattr(runner_module.time, 'time_ns', lambda:1_000_000_000)

    for sequence in range(1, 7):
        status = SimulationContactState()
        status.backend_instance_id = 41
        status.status_sequence = sequence
        status.physics_iteration = sequence
        status.header.stamp.nanosec = sequence * 10_000_000
        worker.observed_callback(SimulationContactState,
            '/mecanum/local_training/backend_state',
            lambda _message, received_steady_ns=None: None)(
                serialize_message(status), {
                    'source_timestamp':1_000_000_000,
                    'received_timestamp':980_000_000,
                    'publication_sequence_number':sequence})

    age_events = [facts for event, facts in events
        if event == 'BACKEND_STATUS_DDS_RECEIVE_AGE']
    duplicate_events = [event for event, _facts in events
        if event == 'BACKEND_STATUS_CALLBACK_DISPATCH_DELAY']
    assert len(age_events) == 4
    assert duplicate_events == []
    assert [row['status_sequence'] for row in age_events] == [1, 2, 3, 4]


def test_policy_cutoff_attempt_batch_bounds_history_work_and_rotates_fallback():
    stamps = [10, 20, 30, 40]
    first, cursor = policy_cutoff_attempt_batch(stamps, 0)
    second, cursor = policy_cutoff_attempt_batch(stamps, cursor)
    third, cursor = policy_cutoff_attempt_batch(stamps, cursor)
    assert first == (40, 30)
    assert second == (40, 20)
    assert third == (40, 10)
    assert policy_cutoff_attempt_batch([50], cursor) == ((50,), 0)
    assert policy_cutoff_attempt_batch([], cursor) == ((), 0)


def test_policy_cutoff_batch_retries_recent_pending_before_rotating_history():
    stamps = [10, 20, 30, 40]
    batch, cursor = policy_cutoff_attempt_batch(stamps, 0, preferred_cutoff=20)
    assert batch == (40, 20)
    assert cursor == 1
    # A pending cutoff that has fallen out of the retained source window is
    # ignored; the bounded historical fallback still advances.
    batch, cursor = policy_cutoff_attempt_batch(
        stamps, cursor, preferred_cutoff=5)
    assert batch == (40, 20)
    assert cursor == 2


def test_policy_cutoff_fallback_does_not_replace_newest_pending_retry():
    preferred = policy_cutoff_pending_preference(
        None, 1900, is_newest_attempt=True)
    preferred = policy_cutoff_pending_preference(
        preferred, 1800, is_newest_attempt=False)
    assert preferred == 1900
    batch, _ = policy_cutoff_attempt_batch(
        [1800, 1900, 2000], 0, preferred_cutoff=preferred)
    assert batch == (2000, 1900)
    preferred = policy_cutoff_pending_preference(
        preferred, 2000, is_newest_attempt=True)
    preferred = policy_cutoff_pending_preference(
        preferred, 1900, is_newest_attempt=False)
    assert preferred == 2000
    batch, _ = policy_cutoff_attempt_batch(
        [1800, 1900, 2000, 2100], 1, preferred_cutoff=preferred)
    assert batch[0] == 2100
    assert batch[1] != 1800
    with pytest.raises(ValueError, match='process CPU timestamps'):
        worker_latency_diagnostic(started_ns=1, completed_ns=30_000_001,
            thread_cpu_started_ns=1, thread_cpu_completed_ns=2,
            process_cpu_started_ns=1)


def test_safety_executor_cycle_diagnostic_separates_schedule_and_spin_time():
    result = safety_executor_cycle_diagnostic(
        previous_completed_ns=0, started_ns=90_000_000,
        spin_started_ns=90_100_000, spin_completed_ns=165_100_000,
        completed_ns=166_300_000,
        previous_thread_cpu_ns=0, started_thread_cpu_ns=100_000,
        spin_started_thread_cpu_ns=100_000,
        spin_completed_thread_cpu_ns=73_100_000,
        completed_thread_cpu_ns=73_900_000)
    assert result == {
        'threshold_ns':20_000_000,
        'inter_cycle_scheduling': {
            'wall_ns':90_000_000, 'thread_cpu_ns':100_000,
            'non_cpu_wait_lower_bound_ns':89_900_000,
            'threshold_ns':20_000_000},
        'spin_once': {
            'wall_ns':75_000_000, 'thread_cpu_ns':73_000_000,
            'non_cpu_wait_lower_bound_ns':2_000_000,
            'threshold_ns':20_000_000},
        'post_spin_sleep_and_work': None}


def test_safety_executor_cycle_diagnostic_omits_normal_cycle():
    assert safety_executor_cycle_diagnostic(
        previous_completed_ns=0, started_ns=1_000_000,
        spin_started_ns=1_100_000, spin_completed_ns=2_000_000,
        completed_ns=3_000_000,
        previous_thread_cpu_ns=0, started_thread_cpu_ns=50_000,
        spin_started_thread_cpu_ns=50_000,
        spin_completed_thread_cpu_ns=600_000,
        completed_thread_cpu_ns=650_000) is None


def test_safety_executor_waits_for_ready_timer_instead_of_zero_timeout_polling(monkeypatch):
    calls = []

    class ReadyExecutor:
        def spin_once(self, *, timeout_sec):
            calls.append(timeout_sec)
            worker.stop_requested = True

    worker = NS(stop_requested=False, safety_executor_error=None,
        safety_executor=ReadyExecutor(), emit=lambda *_args, **_kwargs: None)
    monkeypatch.setattr(runner_module.time, 'sleep', lambda _seconds: None)

    TrainingWorkerIO._spin_safety_executor(worker)

    assert calls == [runner_module.SAFETY_EXECUTOR_WAIT_S]


def test_safety_executor_idle_wait_preserves_ready_delivery_and_identity(monkeypatch):
    """Mô phỏng wait-set đánh thức ngay khi callback thực sự ready."""
    clock = {'ns': 0}
    expected = [(25_000_000, 1, 101), (35_000_000, 2, 102), (45_000_000, 3, 103)]
    delivered, timeouts = [], []

    class Executor:
        def __init__(self): self.pending = list(expected)
        def spin_once(self, *, timeout_sec):
            end = clock['ns'] + round(timeout_sec * 1_000_000_000)
            if self.pending and self.pending[0][0] <= end:
                when, sequence, identity = self.pending.pop(0)
                clock['ns'] = max(clock['ns'], when)
                delivered.append((sequence, identity, clock['ns']))
                if not self.pending: worker.stop_requested = True
                return
            clock['ns'] = end
            timeouts.append(end)

    worker = NS(stop_requested=False, safety_executor_error=None,
        safety_executor=Executor(), emit=lambda *_args: None)
    monkeypatch.setattr(runner_module.time, 'sleep', lambda _seconds: None)
    TrainingWorkerIO._spin_safety_executor(worker)
    assert worker.safety_executor_error is None
    assert delivered == [(seq, identity, at) for at, seq, identity in expected]
    assert len(timeouts) <= 4


def test_safety_executor_error_remains_latched(monkeypatch):
    class Executor:
        def spin_once(self, *, timeout_sec):
            def handler():
                raise ValueError('Safety fixture callback failure')
            handler()
    worker = NS(stop_requested=False, safety_executor_error=None,
        safety_executor=Executor(), emit=lambda *_args: None, now=lambda: 1)
    monkeypatch.setattr(runner_module.time, 'sleep', lambda _seconds: None)
    TrainingWorkerIO._spin_safety_executor(worker)
    assert isinstance(worker.safety_executor_error, ValueError)
    assert str(worker.safety_executor_error) == 'Safety fixture callback failure'
    assert worker.abort_requested == 'SAFETY_EXECUTOR_FAILED'


def test_safety_executor_yields_briefly_after_dispatch(monkeypatch):
    yields = []
    class ReadyExecutor:
        def spin_once(self, *, timeout_sec):
            worker.stop_requested = True
    worker = NS(stop_requested=False, safety_executor_error=None,
        safety_executor=ReadyExecutor(), emit=lambda *_args, **_kwargs: None)
    monkeypatch.setattr(runner_module.time, 'sleep', yields.append)
    TrainingWorkerIO._spin_safety_executor(worker)
    assert yields == [0.0001]


def test_safety_executor_slow_cycle_identifies_ready_entity(monkeypatch):
    events = []
    entity = NS(topic_name='/mecanum/local_training/safety_input')
    node = NS(get_name=lambda: 'safety_supervisor')

    class ReadyExecutor:
        class HandlerTask:
            def __init__(self):
                async def callback_body():
                    return None
                self._handler = callback_body()
            def __call__(self):
                import asyncio
                asyncio.run(self._handler)
            def exception(self): return None
            def result(self): return None
        def wait_for_ready_callbacks(self, *_args, **_kwargs):
            return (self.HandlerTask(), entity, node)

        def spin_once(self, *, timeout_sec):
            handler, _entity, _node = self.wait_for_ready_callbacks(
                timeout_sec, None, lambda: False)
            handler()
            assert handler.exception() is None
            handler.result()
            worker.stop_requested = True

    worker = NS(stop_requested=False, safety_executor_error=None,
        safety_executor=ReadyExecutor(), emit=lambda name, facts:events.append((name, facts)))
    wall = iter((0, 1, 2, 3, 4, 30_000_004, 30_000_005, 30_000_006))
    cpu = iter((0, 1, 2, 3, 4, 30_000_004, 30_000_005, 30_000_006))
    monkeypatch.setattr(runner_module.time, 'monotonic_ns', lambda:next(wall))
    monkeypatch.setattr(runner_module.time, 'thread_time_ns', lambda:next(cpu))
    monkeypatch.setattr(runner_module.time, 'sleep', lambda _seconds:None)

    TrainingWorkerIO._spin_safety_executor(worker)

    assert events[0][0] == 'SAFETY_EXECUTOR_CYCLE_SLOW'
    assert events[0][1]['selected_callback'] == {
        'entity_type':'SimpleNamespace', 'node_name':'safety_supervisor',
        'topic':'/mecanum/local_training/safety_input'}
    assert events[0][1]['selected_callback_execution'] == {
        'entity_type':'SimpleNamespace', 'node_name':'safety_supervisor',
        'topic':'/mecanum/local_training/safety_input',
        'started_ns':4, 'completed_ns':30_000_004, 'thread_cpu_ns':30_000_000}
    assert events[0][1]['ready_callback_wait'] == {
        'started_ns':2, 'completed_ns':3, 'wall_ns':1, 'thread_cpu_ns':1}


def test_b1_commit_temporarily_bounds_thread_switch_and_restores_on_error():
    import sys
    original = sys.getswitchinterval()
    observed = []
    class B1:
        def commit_step(self, cutoff):
            observed.append((cutoff, sys.getswitchinterval()))
            raise RuntimeError('commit rejected')
    with pytest.raises(RuntimeError, match='commit rejected'):
        runner_module.commit_b1_with_bounded_thread_handoff(B1(), 123)
    assert observed == [(123, 0.001)]
    assert sys.getswitchinterval() == original


def test_r08_worker_thread_handoff_is_bounded_and_restored():
    import sys
    from mecanum_nav_rl.runtime_simulation.b23_runner import bounded_worker_thread_handoff

    original = sys.getswitchinterval()
    with bounded_worker_thread_handoff() as previous:
        assert previous == original
        assert sys.getswitchinterval() == 0.001
    assert sys.getswitchinterval() == original

    with pytest.raises(RuntimeError, match='worker interrupted'):
        with bounded_worker_thread_handoff():
            raise RuntimeError('worker interrupted')
    assert sys.getswitchinterval() == original


def test_reset_handoff_restores_on_success_error_cancel_and_reentry():
    import sys
    original=sys.getswitchinterval()
    async def exercise():
        observed=[]
        owner=NS(_reset_emit_trace_state='prior', ingress=NS(_reset_pair_trace_state='prior_pair'))
        class Adapter:
            async def execute_async(self, **kwargs):
                observed.append((kwargs,sys.getswitchinterval()))
                assert owner._reset_emit_trace_state['remaining']==0
                assert owner._reset_oracle_trace_state['remaining']==0
                assert owner._reset_wake_trace_state['remaining']==0
                assert owner.ingress._reset_pair_trace_state['remaining']==0
                await asyncio.sleep(0)
                return 'facts'
        assert await runner_module.execute_reset_with_bounded_thread_handoff(
            Adapter(), trace_owner=owner, target='exact')=='facts'
        assert observed==[({'target':'exact'},0.001)]
        assert sys.getswitchinterval()==original
        assert owner._reset_emit_trace_state=='prior'
        assert not hasattr(owner, '_reset_oracle_trace_state')
        assert not hasattr(owner, '_reset_wake_trace_state')
        assert owner.ingress._reset_pair_trace_state == 'prior_pair'

        class Broken:
            async def execute_async(self, **_kwargs):
                assert sys.getswitchinterval()==0.001
                raise RuntimeError('reset failed')
        with pytest.raises(RuntimeError,match='reset failed'):
            await runner_module.execute_reset_with_bounded_thread_handoff(Broken(),trace_owner=owner)
        assert sys.getswitchinterval()==original
        assert owner._reset_emit_trace_state=='prior'
        assert not hasattr(owner, '_reset_oracle_trace_state')
        assert not hasattr(owner, '_reset_wake_trace_state')
        assert owner.ingress._reset_pair_trace_state == 'prior_pair'

        entered=asyncio.Event()
        class Blocked:
            async def execute_async(self, **_kwargs):
                entered.set()
                await asyncio.Event().wait()
        task=asyncio.create_task(runner_module.execute_reset_with_bounded_thread_handoff(Blocked(),trace_owner=owner))
        await entered.wait()
        active_trace=owner._reset_emit_trace_state
        with pytest.raises(RuntimeError,match='concurrent reset handoff'):
            await runner_module.execute_reset_with_bounded_thread_handoff(Adapter(),trace_owner=owner)
        assert owner._reset_emit_trace_state is active_trace
        assert sys.getswitchinterval()==0.001
        task.cancel()
        with pytest.raises(asyncio.CancelledError): await task
        assert sys.getswitchinterval()==original
        assert owner._reset_emit_trace_state=='prior'
        assert not hasattr(owner, '_reset_oracle_trace_state')
        assert not hasattr(owner, '_reset_wake_trace_state')
        assert owner.ingress._reset_pair_trace_state == 'prior_pair'
        with runner_module.bounded_worker_thread_handoff():
            assert await runner_module.execute_reset_with_bounded_thread_handoff(Adapter(),trace_owner=owner)=='facts'
            assert sys.getswitchinterval()==0.001
        assert sys.getswitchinterval()==original
    asyncio.run(exercise())


def test_reset_oracle_trace_replenishes_only_inside_reset_after_scan():
    ingress = NS(lock=threading.RLock(), _reset_pair_trace_state={'remaining':0, 'remaining_oracle_locks':0})
    owner = NS(ingress=ingress, _reset_oracle_trace_state={'lock':threading.Lock(), 'remaining':0})
    runner_module.refresh_reset_oracle_trace_after_scan(owner)
    assert owner._reset_oracle_trace_state['remaining'] == 4
    assert ingress._reset_pair_trace_state == {'remaining':0, 'remaining_oracle_locks':0}
    del owner._reset_oracle_trace_state
    ingress._reset_pair_trace_state['remaining'] = 0
    runner_module.refresh_reset_oracle_trace_after_scan(owner)
    assert ingress._reset_pair_trace_state['remaining'] == 0


def test_reset_policy_handoff_overlap_restores_after_last_exit_in_both_orders():
    import sys
    original=sys.getswitchinterval()
    async def exercise(reset_first):
        reset_entered=asyncio.Event(); reset_release=asyncio.Event()
        policy_entered=asyncio.Event(); policy_release=asyncio.Event()
        class Adapter:
            async def execute_async(self, **_kwargs):
                reset_entered.set()
                await reset_release.wait()
                return 'reset'
        async def reset():
            return await runner_module.execute_reset_with_bounded_thread_handoff(Adapter())
        async def policy():
            with runner_module.bounded_worker_thread_handoff():
                policy_entered.set()
                await policy_release.wait()
        if reset_first:
            reset_task=asyncio.create_task(reset()); await reset_entered.wait()
            policy_task=asyncio.create_task(policy()); await policy_entered.wait()
            reset_release.set(); assert await reset_task=='reset'
            assert sys.getswitchinterval()==.001
            policy_release.set(); await policy_task
        else:
            policy_task=asyncio.create_task(policy()); await policy_entered.wait()
            reset_task=asyncio.create_task(reset()); await reset_entered.wait()
            policy_release.set(); await policy_task
            assert sys.getswitchinterval()==.001
            reset_task.cancel()
            with pytest.raises(asyncio.CancelledError): await reset_task
        assert sys.getswitchinterval()==original
    asyncio.run(exercise(True))
    asyncio.run(exercise(False))
    with runner_module.bounded_worker_thread_handoff():
        with pytest.raises(RuntimeError,match='intervals differ'):
            with runner_module.bounded_worker_thread_handoff(.002):
                pytest.fail('different overlapping intervals must fail closed')
        assert sys.getswitchinterval()==.001
    assert sys.getswitchinterval()==original


def test_scan_history_snapshot_takes_producer_lock():
    lock = threading.RLock()
    class GuardedScans(dict):
        def items(self):
            assert lock._is_owned()
            return super().items()
    ingress = NS(lock=lock, scans=GuardedScans({10:'a', 20:'b'}))
    assert runner_module.ingress_scan_snapshot(ingress) == ((10,'a'), (20,'b'))


@pytest.mark.parametrize(('now_ns', 'received_ns', 'expected'), [
    (100, 100, True), (120, 100, True), (121, 100, False), (99, 100, False),
])
def test_native_zero_selection_enforces_original_age_bound(now_ns, received_ns, expected):
    assert runner_module.native_zero_ingress_is_fresh(
        now_ns, received_ns, max_age_ns=20) is expected


def test_r08_native_ingress_join_uses_publisher_source_sequence_not_source_stamp():
    records = {
        ('88','30','7','1010000000'):{
            'kind':'B23_SAFE_STOP_RECEIPT_INGRESS','fields':{
                'publisher':'88','key':'30','source_sequence':'7',
                'stamp_ns':'1010000000','receive_ns':'950'}},
        ('88','31','7','1020000000'):{
            'kind':'B23_SAFE_STOP_RECEIPT_INGRESS','fields':{
                'publisher':'88','key':'31','source_sequence':'7',
                'stamp_ns':'1020000000','receive_ns':'970'}},
        ('88','32','8','1030000000'):{
            'kind':'B23_SAFE_STOP_RECEIPT_INGRESS','fields':{
                'publisher':'88','key':'32','source_sequence':'8',
                'stamp_ns':'1030000000','receive_ns':'980'}},
    }
    joined = runner_module.r08_native_safe_stop_ingress_for_output(
        records, publisher_id=88, source_sequence=7)
    assert joined['native_key'] == ('88','31','7','1020000000')
    assert joined['final_publish_sequence'] == 31
    assert joined['source_sequence'] == 7
    assert joined['publish_stamp_ns'] == 1_020_000_000
    assert joined['native_receive_ns'] == 970


def test_r08_native_ingress_join_rejects_conflicting_identity_fields():
    records = {('88','30','7','1010000000'):{
        'kind':'B23_SAFE_STOP_RECEIPT_INGRESS','fields':{
            'publisher':'88','key':'30','source_sequence':'7',
            'stamp_ns':'1000000000','receive_ns':'950'}}}
    with pytest.raises(RuntimeError, match='identity mismatch'):
        runner_module.r08_native_safe_stop_ingress_for_output(
            records, publisher_id=88, source_sequence=7)


@pytest.mark.parametrize('fields', [
    {'receive_ns':'950', 'receipt_ingress_ns':'951'},
    {'receive_ns':'bad'},
])
def test_native_safe_stop_timestamp_aliases_fail_closed(fields):
    with pytest.raises(RuntimeError, match='timestamp|steady time'):
        runner_module.native_safe_stop_receive_ns(fields)


def test_backend_safe_stop_ingress_log_flows_through_collector_to_r08_join(
        native_reader, tmp_path):
    from mecanum_nav_rl.runtime_simulation.b23_runner import RunEvidence
    from mecanum_nav_rl_interfaces.msg import CommandEnvelope, FinalIssuedCommandReceipt
    from rclpy.serialization import serialize_message, deserialize_message
    value, path, _record = native_reader
    log_line = (
        'B23_SAFE_STOP_RECEIPT_INGRESS publisher=55 key=12 source_sequence=7 '
        'stamp_ns=300000000 receive_ns=400000000 receipt_ingress_ns=400000000 '
        'enqueue_lock_wait_started_ns=400000001 enqueue_lock_acquired_ns=400000002 '
        'ingress_enqueue_completed_ns=400000003 processing_started_ns=400000004 '
        'queue_delay_ns=1 callback_lock_wait_started_ns=400000005 '
        'callback_lock_acquired_ns=400000006 callback_lock_wait_ns=1 '
        'gate_enqueue_completed_ns=400000007 callback_completed_ns=400000008')
    sink = RunEvidence(tmp_path, 'parent', run_id='B23_TEST', invocation_id='inv-1')
    try:
        sink.record('owned_process_output', {
            'process':'server', 'pid':777, 'text':'[Msg] '+log_line})
        sink.sync()
        rows = [json.loads(line) for line in path.read_text().splitlines()]
        native = next(row for row in rows
            if row.get('kind') == 'B23_SAFE_STOP_RECEIPT_INGRESS')
        assert native['fields']['receive_ns'] == '400000000'
        assert native['fields']['receipt_ingress_ns'] == '400000000'
        assert native['raw_record']['facts']['text'] == '[Msg] '+log_line
        assert value.read_native_input_watermark() == 0
        joined = runner_module.r08_native_safe_stop_ingress_for_output(
            value._native_safe_stop_ingress, publisher_id=55, source_sequence=7)
        assert joined['native_key'] == ('55','12','7','300000000')
        assert joined['native_receive_ns'] == 400000000

        receipt = FinalIssuedCommandReceipt()
        receipt.header.frame_id = 'base_link'
        receipt.header.stamp.sec = 0
        receipt.header.stamp.nanosec = 300000000
        receipt.source = FinalIssuedCommandReceipt.SOURCE_SAFE_STOP
        receipt.sequence = 7
        receipt.source_instance_id = 801
        receipt.final_publisher_instance_id = 55
        receipt.final_publish_sequence = 12
        receipt.step_index = 0
        receipt.episode_generation = 1
        receipt.reset_epoch = 2
        receipt.runtime_generation = 3
        raw_cdr=bytearray(serialize_message(receipt))
        # CDR alignment padding is not part of the ROS message. Retain the
        # publisher's exact bytes while proving that reserialization need not
        # reproduce the same padding bytes.
        raw_cdr[58]^=0xA5
        raw_cdr[59]^=0x5A
        assert deserialize_message(bytes(raw_cdr),FinalIssuedCommandReceipt)==receipt
        (tmp_path/'final-events.jsonl').write_text(json.dumps({
            'run_id':'B23_TEST','invocation_id':'inv-1','event':'FINAL_PUBLISHED',
            'facts':{'identity':[1,2,3],'publisher_instance_id':55,
                'publish_sequence':12,'receipt_cdr_hex':bytes(raw_cdr).hex(),
                'source_instance_id':801,'source_sequence':7,'steady_ns':399000000,
                'receipt_publish_started_steady_ns':398999999}})+'\n')
        stop = NS(source=CommandEnvelope.SOURCE_SAFE_STOP, sequence=7,
            source_instance_id=801)
        io = NS(descriptor={'run_root':str(tmp_path),'run_id':'B23_TEST',
                'invocation_id':'inv-1'},
            final=NS(publisher_instance_id=55),
            ingress=NS(identity=NS(session_id='own-session',config_hash='a'*64)))
        view = runner_module.r02c_safe_stop_receipt_view_from_ledgers(
            io, receipt, stop)
        assert view.final_publish_sequence == 12
        assert view.source_sequence == 7
        assert view.received_steady_ns == 400000000
        import copy
        altered=copy.deepcopy(receipt)
        altered.final_command.angular.x=0.25
        with pytest.raises(RuntimeError,match='bytes differ'):
            runner_module.r02c_safe_stop_receipt_view_from_ledgers(io,altered,stop)
        altered=copy.deepcopy(receipt)
        altered.header.stamp.nanosec+=1
        with pytest.raises(RuntimeError,match='bytes differ'):
            runner_module.r02c_safe_stop_receipt_view_from_ledgers(io,altered,stop)
        record=json.loads((tmp_path/'final-events.jsonl').read_text())
        for malformed in (bytes(raw_cdr)+b'\x00', bytes(raw_cdr)[:-1]):
            record['facts']['receipt_cdr_hex']=malformed.hex()
            (tmp_path/'final-events.jsonl').write_text(json.dumps(record)+'\n')
            with pytest.raises((RuntimeError,ValueError)):
                runner_module.r02c_safe_stop_receipt_view_from_ledgers(io,receipt,stop)
    finally:
        sink.close()


def test_worker_async_task_snapshot_captures_suspended_production_task():
    async def blocked_worker():
        release = asyncio.Event()
        await release.wait()

    async def inspect():
        task = asyncio.create_task(blocked_worker(), name='b23-test-worker')
        await asyncio.sleep(0)
        rows = worker_async_task_snapshot()
        target = next(row for row in rows if row['name'] == 'b23-test-worker')
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        return target

    snapshot = asyncio.run(inspect())
    assert snapshot['coroutine'] == 'test_worker_async_task_snapshot_captures_suspended_production_task.<locals>.blocked_worker'
    assert snapshot['done'] is False
    assert snapshot['cancelled'] is False
    assert snapshot['stack']
    assert snapshot['stack'][0]['function'] == 'blocked_worker'


def test_worker_scheduler_snapshot_binds_cgroup_and_normalizes_cpu_pressure():
    snapshot = parse_worker_scheduler_snapshot(
        cgroup_text='0::/user.slice/user-1000.slice/user@1000.service/test.service\n',
        schedstat_text='1234 5678 9\n',
        cpu_stat_text='usage_usec 500\nnr_periods 10\nnr_throttled 2\nthrottled_usec 700\n',
        cpu_max_text='200000 100000\n',
        cpu_pressure_text='some avg10=1.25 avg60=0.50 avg300=0.25 total=900\nfull avg10=0.00 avg60=0.00 avg300=0.00 total=0\n')
    assert snapshot == {
        'cgroup_path':'/user.slice/user-1000.slice/user@1000.service/test.service',
        'schedstat':{'runtime_ns':1234,'runqueue_wait_ns':5678,'timeslices':9},
        'cpu_stat':{'usage_usec':500,'nr_periods':10,'nr_throttled':2,'throttled_usec':700},
        'cpu_max':{'quota_us':200000,'period_us':100000},
        'cpu_pressure_some':{'avg10':1.25,'avg60':0.5,'avg300':0.25,'total_us':900},
        'errors':{},
    }
    incomplete = parse_worker_scheduler_snapshot(cgroup_text='0::/../../other\n',
        schedstat_text='',cpu_stat_text='',cpu_max_text='bad',cpu_pressure_text='')
    assert incomplete['cgroup_path'] is None
    assert set(incomplete['errors']) == {'cgroup','schedstat','cpu_stat','cpu_max','cpu_pressure'}


def test_backend_control_client_uses_dedicated_executor_node():
    source = Path(runner_module.__file__).read_text()
    tree = ast.parse(source)
    worker = next(node for node in tree.body
        if isinstance(node, ast.ClassDef) and node.name == 'TrainingWorkerIO')
    initializer = next(node for node in worker.body
        if isinstance(node, ast.FunctionDef) and node.name == '__init__')
    control_calls = [node for node in ast.walk(initializer)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == 'BackendControlSession']
    assert len(control_calls) == 1
    port_calls = [node for node in ast.walk(control_calls[0])
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == 'from_node'
        and isinstance(node.func.value, ast.Name)
        and node.func.value.id == 'LocalTrainingBackendControlPort']
    assert len(port_calls) == 1
    assert len(port_calls[0].args) == 1
    node_arg = port_calls[0].args[0]
    assert (isinstance(node_arg, ast.Attribute)
        and isinstance(node_arg.value, ast.Name)
        and node_arg.value.id == 'self'
        and node_arg.attr == 'control_executor_node')
    assert any(isinstance(node, ast.Attribute)
        and isinstance(node.value, ast.Name) and node.value.id == 'self'
        and node.attr == 'control_executor_thread'
        for node in ast.walk(initializer))
    assert any(isinstance(node, ast.Attribute)
        and isinstance(node.value, ast.Name) and node.value.id == 'self'
        and node.attr == 'control_executor'
        for node in ast.walk(initializer))
    assert not any(isinstance(node, ast.Attribute)
        and isinstance(node.value, ast.Name) and node.value.id == 'self'
        and node.attr == 'node'
        for node in ast.walk(port_calls[0]))


def test_backend_status_subscription_uses_its_dedicated_executor_thread():
    source = Path(runner_module.__file__).read_text()
    tree = ast.parse(source)
    worker = next(node for node in tree.body
        if isinstance(node, ast.ClassDef) and node.name == 'TrainingWorkerIO')
    initializer = next(node for node in worker.body
        if isinstance(node, ast.FunctionDef) and node.name == '__init__')
    subscriptions = [node for node in ast.walk(initializer)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == 'create_subscription'
        and any(isinstance(arg, ast.Name) and arg.id == 'backend_status_topic'
            for arg in node.args)]
    assert len(subscriptions) == 2  # message-lost callback support, with fallback
    for subscription in subscriptions:
        node_arg = subscription.func.value
        assert (isinstance(node_arg, ast.Attribute)
            and isinstance(node_arg.value, ast.Name)
            and node_arg.value.id == 'self'
            and node_arg.attr == 'backend_status_executor_node')
    assert any(isinstance(node, ast.Attribute)
        and isinstance(node.value, ast.Name) and node.value.id == 'self'
        and node.attr == 'backend_status_executor_thread'
        for node in ast.walk(initializer))


def test_ground_truth_subscription_uses_its_dedicated_executor_thread():
    source = Path(runner_module.__file__).read_text()
    tree = ast.parse(source)
    worker = next(node for node in tree.body
        if isinstance(node, ast.ClassDef) and node.name == 'TrainingWorkerIO')
    initializer = next(node for node in worker.body
        if isinstance(node, ast.FunctionDef) and node.name == '__init__')
    subscriptions = [node for node in ast.walk(initializer)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == 'create_subscription'
        and isinstance(node.func.value, ast.Attribute)
        and node.func.value.attr == 'oracle_executor_node']
    assert len(subscriptions) == 2  # message-lost callback support, with fallback
    for subscription in subscriptions:
        node_arg = subscription.func.value
        assert (isinstance(node_arg, ast.Attribute)
            and isinstance(node_arg.value, ast.Name)
            and node_arg.value.id == 'self'
            and node_arg.attr == 'oracle_executor_node')
    assert any(isinstance(node, ast.Attribute)
        and isinstance(node.value, ast.Name) and node.value.id == 'self'
        and node.attr == 'oracle_executor_thread'
        for node in ast.walk(initializer))


def test_physics_sources_have_independent_executor_owners_for_exact_join():
    """A slow oracle callback cannot queue the watchdog-critical status callback."""
    source = Path(runner_module.__file__).read_text()
    tree = ast.parse(source)
    worker = next(node for node in tree.body
        if isinstance(node, ast.ClassDef) and node.name == 'TrainingWorkerIO')
    initializer = next(node for node in worker.body
        if isinstance(node, ast.FunctionDef) and node.name == '__init__')
    topics = ('ground_truth_topic', 'backend_status_topic')
    owners = {}
    for topic in topics:
        calls = [node for node in ast.walk(initializer)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == 'create_subscription'
            and any(isinstance(arg, ast.Name) and arg.id == topic
                for arg in node.args)]
        assert len(calls) == 2  # message-lost callback support, with fallback
        for call in calls:
            owner = call.func.value
            assert isinstance(owner, ast.Attribute)
            assert isinstance(owner.value, ast.Name) and owner.value.id == 'self'
            owners[topic] = owner.attr
        assert len({call.func.value.attr for call in calls}) == 1
    assert owners['ground_truth_topic'] == 'oracle_executor_node'
    assert owners['backend_status_topic'] == 'backend_status_executor_node'
    assert owners['ground_truth_topic'] != owners['backend_status_topic']
    executor_owners = {}
    for executor in ('oracle_executor', 'backend_status_executor'):
        executor_owners[executor] = {call.args[0].attr for call in ast.walk(initializer)
            if isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute)
            and call.func.attr == 'add_node'
            and isinstance(call.func.value, ast.Attribute)
            and call.func.value.attr == executor
            and call.args and isinstance(call.args[0], ast.Attribute)
            and isinstance(call.args[0].value, ast.Name) and call.args[0].value.id == 'self'}
    assert executor_owners == {
        'oracle_executor':{'oracle_executor_node'},
        'backend_status_executor':{'backend_status_executor_node'},
    }
    for thread in ('oracle_executor_thread', 'backend_status_executor_thread'):
        assert any(isinstance(node, ast.Attribute)
            and isinstance(node.value, ast.Name) and node.value.id == 'self'
            and node.attr == thread for node in ast.walk(initializer))


def test_exact_ingress_executor_nodes_do_not_subscribe_to_sim_clock():
    """Raw ingress consumers use DDS receive steady time, not hidden /clock callbacks."""
    source = Path(runner_module.__file__).read_text()
    tree = ast.parse(source)
    worker = next(node for node in tree.body
        if isinstance(node, ast.ClassDef) and node.name == 'TrainingWorkerIO')
    initializer = next(node for node in worker.body
        if isinstance(node, ast.FunctionDef) and node.name == '__init__')
    node_calls = [node for node in ast.walk(initializer)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
        and node.func.id == 'Node' and any(keyword.arg == 'parameter_overrides'
            and isinstance(keyword.value, ast.Name)
            and keyword.value.id == 'steady_ingress_params'
            for keyword in node.keywords)]
    assert {node.args[0].value for node in node_calls} == {
        'b23_oracle_ingress', 'b23_backend_status_ingress',
        'b23_receipt_ingress', 'b23_backend_control_client'}
    coordinator = next(node for node in ast.walk(initializer)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
        and node.func.id == 'Node' and node.args
        and isinstance(node.args[0], ast.Constant)
        and node.args[0].value == 'b23_coordinator_ingress')
    assert any(keyword.arg == 'parameter_overrides'
        and isinstance(keyword.value, ast.Name) and keyword.value.id == 'base_params'
        for keyword in coordinator.keywords)
    params = next(node for node in ast.walk(initializer)
        if isinstance(node, ast.Assign)
        and any(isinstance(target, ast.Name)
            and target.id == 'steady_ingress_params' for target in node.targets))
    assert isinstance(params.value, ast.List) and len(params.value.elts) == 1
    parameter = params.value.elts[0]
    assert isinstance(parameter, ast.Call) and isinstance(parameter.func, ast.Name)
    assert parameter.func.id == 'Parameter'
    assert parameter.args and isinstance(parameter.args[0], ast.Constant)
    assert parameter.args[0].value == 'use_sim_time'
    value = next(keyword.value for keyword in parameter.keywords
        if keyword.arg == 'value')
    assert isinstance(value, ast.Constant) and value.value is False


def test_delayed_ground_truth_uses_original_dds_receive_steady_timestamp():
    # MessageInfo timestamps use system time; translate the measured queue age
    # into the local monotonic clock before the production ingress sees it.
    assert dds_receive_steady_timestamp(
        callback_steady_ns=2_000_000_000,
        callback_system_ns=12_000_000_000,
        dds_received_system_ns=11_740_000_000) == 1_740_000_000
    source = Path(runner_module.__file__).read_text()
    tree = ast.parse(source)
    worker = next(node for node in tree.body
        if isinstance(node, ast.ClassDef) and node.name == 'TrainingWorkerIO')
    observed = next(node for node in worker.body
        if isinstance(node, ast.FunctionDef) and node.name == 'observed_callback')
    raw_receiver = next(node for node in ast.walk(observed)
        if isinstance(node, ast.FunctionDef) and node.name == 'receive_unmeasured')
    raw_source = ast.get_source_segment(source, raw_receiver)
    assert 'dds_receive_steady_timestamp(' in raw_source
    assert "'received_timestamp'" in raw_source
    assert 'return delivery_process(message, wire, ingress_received_ns)' in raw_source
    assert "'/mecanum/local_training/backend_state'" in raw_source
    assert "'/mecanum/final_issued_command'" in raw_source


def test_production_final_receipt_receiver_passes_original_dds_receive_steady_time(monkeypatch):
    from collections import deque
    from mecanum_nav_rl_interfaces.msg import FinalIssuedCommandReceipt
    from rclpy.serialization import serialize_message

    worker = object.__new__(TrainingWorkerIO)
    worker.now = lambda:2_000_000_000
    worker.ros_now = lambda:1_000_000_000
    worker.emit = lambda _event, _facts: None
    worker.fault_hooks = ()
    worker._pending_future_receipts = deque()
    worker._pending_future_receipts_lock = threading.Lock()
    worker._receipt_max_age_ns = 500_000_000
    monkeypatch.setattr(runner_module.time, 'time_ns', lambda:12_000_000_000)
    message = FinalIssuedCommandReceipt()
    message.header.stamp.sec = 0
    message.header.stamp.nanosec = 900_000_000
    received = []
    receive = worker.observed_callback(FinalIssuedCommandReceipt,
        '/mecanum/final_issued_command',
        lambda _message, *, received_ns: received.append(received_ns))

    receive(serialize_message(message), {'received_timestamp':11_740_000_000})

    assert received == [1_740_000_000]


@pytest.mark.parametrize(('callback_steady', 'callback_system', 'dds_received'), [
    (100, 20, 21),  # system clock says the DDS receive is in the future
    (10, 30, 1),    # derived queue age predates this monotonic clock origin
    (-1, 30, 1),    # invalid monotonic stamp
])
def test_dds_receive_steady_timestamp_fails_closed_for_unusable_clocks(
        callback_steady, callback_system, dds_received):
    with pytest.raises(ValueError):
        dds_receive_steady_timestamp(callback_steady_ns=callback_steady,
            callback_system_ns=callback_system,
            dds_received_system_ns=dds_received)


def test_physics_join_gap_carries_only_bounded_source_ingress_context():
    from collections import deque
    from mecanum_nav_rl.runtime_simulation.b23_runner import emit_ingress_with_join_context
    base = {'expected_iteration':205, 'received_iteration':220}
    recent = [{'topic':'/mecanum/internal/ground_truth/odom',
        'physics_iteration':None, 'source_stamp_ns':2_040_000_000,
        'publication_sequence_number':204}]
    result = physics_join_gap_with_ingress_window(base, recent)
    assert result == {**base, 'recent_physics_source_ingress':recent}
    with pytest.raises(ValueError, match='bounded record contract'):
        physics_join_gap_with_ingress_window(base, [{}] * 65)
    emitted = []
    bounded = deque(recent, maxlen=64)
    emit_ingress_with_join_context(lambda event, facts: emitted.append((event, facts)),
        'PHYSICS_ITERATION_JOIN_GAP', base, bounded)
    assert emitted == [('PHYSICS_ITERATION_JOIN_GAP', result)]
    bounded.append({'topic': 'later'})
    assert emitted[0][1]['recent_physics_source_ingress'] == recent
    def reject(event, facts):
        raise RuntimeError('original evidence failure')
    with pytest.raises(RuntimeError, match='original evidence failure'):
        emit_ingress_with_join_context(reject, 'PHYSICS_ITERATION_JOIN_GAP', base, bounded)


def test_oracle_clock_catchup_queue_preserves_order_and_original_receive_age():
    from collections import deque
    import threading

    queue, lock = deque(), threading.Lock()
    process = lambda *_args: None
    first = enqueue_ros_clock_catchup(queue, lock,
        source_stamp_ns=940_000_000, ros_now_ns=930_000_000,
        received_steady_ns=100, now_steady_ns=100,
        process=process, message='first', wire=b'first')
    assert first == {'reason':'source_stamp_in_future','queue_size':1}
    # Even if clock catches up before this callback arrives, the prior sample
    # remains first so ingress cannot observe reordered source stamps.
    second = enqueue_ros_clock_catchup(queue, lock,
        source_stamp_ns=950_000_000, ros_now_ns=960_000_000,
        received_steady_ns=110, now_steady_ns=110,
        process=process, message='second', wire=b'second')
    assert second == {'reason':'behind_prior_future_input','queue_size':2}
    assert [(row[0], row[1], row[3], row[4]) for row in queue] == [
        (940_000_000,100,'first',b'first'),
        (950_000_000,110,'second',b'second')]
    with pytest.raises(ValueError, match='queue capacity exceeded'):
        enqueue_ros_clock_catchup(queue, lock,
            source_stamp_ns=960_000_000, ros_now_ns=960_000_000,
            received_steady_ns=120, now_steady_ns=120,
            process=process, message='third', wire=b'third', capacity=2)


def test_oracle_clock_catchup_drains_only_after_clock_and_expires_original_age():
    from collections import deque
    import threading

    delivered, events = [], []
    queue = deque([
        (940_000_000, 90, lambda *args: delivered.append(args), 'first', b'1'),
        (950_000_000, 95, lambda *args: delivered.append(args), 'second', b'2'),
    ])
    worker = TrainingWorkerIO.__new__(TrainingWorkerIO)
    worker._pending_future_ground_truth = queue
    worker._pending_future_ground_truth_lock = threading.Lock()
    worker._ground_truth_max_age_ns = 100
    worker.fault_hooks = set()
    worker.now = lambda: 110
    worker.ros_now = lambda: 930_000_000
    worker.emit = lambda *args: events.append(args)
    worker._deliver_future_ground_truth_after_clock()
    assert delivered == [] and len(queue) == 2
    worker.ros_now = lambda: 950_000_000
    worker._deliver_future_ground_truth_after_clock()
    assert delivered == [('first', b'1', 90)] and len(queue) == 1
    worker._deliver_future_ground_truth_after_clock()
    assert delivered == [
        ('first',b'1',90), ('second',b'2',95)]
    assert not queue

    expired = deque([(960_000_000, 0,
        lambda *args: delivered.append(args), 'expired', b'3')])
    worker._pending_future_ground_truth = expired
    worker.now = lambda: 101
    worker.ros_now = lambda: 1_000_000_000
    with pytest.raises(TimeoutError, match='original receive freshness age'):
        worker._deliver_future_ground_truth_after_clock()
    assert events[-1][0] == 'ORACLE_CLOCK_CATCHUP_EXPIRED'


def test_worker_executor_does_not_take_nodes_owned_by_dedicated_executors():
    source = Path(runner_module.__file__).read_text()
    tree = ast.parse(source)
    worker = next(node for node in tree.body
        if isinstance(node, ast.ClassDef) and node.name == 'TrainingWorkerIO')
    initializer = next(node for node in worker.body
        if isinstance(node, ast.FunctionDef) and node.name == '__init__')
    worker_add_calls = [node for node in ast.walk(initializer)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == 'add_node'
        and isinstance(node.func.value, ast.Attribute)
        and isinstance(node.func.value.value, ast.Name)
        and node.func.value.value.id == 'self'
        and node.func.value.attr == 'executor']
    assert len(worker_add_calls) == 1
    add_call = worker_add_calls[0]
    guards = [node for node in ast.walk(initializer)
        if isinstance(node, ast.If)
        and add_call in list(ast.walk(node))]
    assert any(any(isinstance(part, ast.Name)
        and part.id == 'node_is_owned_by_worker_executor'
        for part in ast.walk(guard.test)) for guard in guards)
    dedicated_nodes = [object() for _ in range(5)]
    for owner in dedicated_nodes:
        assert not node_is_owned_by_worker_executor(owner,
            safety_node=dedicated_nodes[0],
            backend_status_node=dedicated_nodes[1],
            receipt_node=dedicated_nodes[2], control_node=dedicated_nodes[3],
            oracle_node=dedicated_nodes[4])
    assert node_is_owned_by_worker_executor(object(),
        safety_node=dedicated_nodes[0], backend_status_node=dedicated_nodes[1],
        receipt_node=dedicated_nodes[2], control_node=dedicated_nodes[3],
        oracle_node=dedicated_nodes[4])


def test_worker_thread_identity_snapshot_maps_native_ids_to_python_threads(monkeypatch):
    threads = [
        NS(native_id=44133, name='policy_timer', ident=9933, daemon=True),
        NS(native_id=44110, name='executor', ident=9910, daemon=False),
    ]
    monkeypatch.setattr(runner_module.threading, 'enumerate', lambda: threads)
    monkeypatch.setattr(runner_module.time, 'pthread_getcpuclockid', lambda ident: ident + 1000)
    monkeypatch.setattr(runner_module.time, 'clock_gettime_ns', lambda clock_id: clock_id * 10)
    assert worker_thread_identity_snapshot() == [
        {'native_id':44110,'name':'executor','ident':9910,'daemon':False,
         'thread_cpu_ns':109100,'thread_cpu_error':None},
        {'native_id':44133,'name':'policy_timer','ident':9933,'daemon':True,
         'thread_cpu_ns':109330,'thread_cpu_error':None},
    ]


def test_worker_thread_identity_snapshot_keeps_unstarted_thread_diagnostic_nonfatal(monkeypatch):
    thread = NS(native_id=None, name='not_started', ident=None, daemon=True)
    monkeypatch.setattr(runner_module.threading, 'enumerate', lambda: [thread])
    calls = []
    monkeypatch.setattr(runner_module.time, 'pthread_getcpuclockid',
        lambda ident: calls.append(ident))

    snapshot = worker_thread_identity_snapshot()

    assert calls == []
    assert snapshot == [{
        'native_id':None,'name':'not_started','ident':None,'daemon':True,
        'thread_cpu_ns':None,'thread_cpu_error':'thread ident unavailable',
    }]


def test_worker_thread_identity_snapshot_can_capture_bounded_python_stacks(monkeypatch):
    import sys
    current = threading.current_thread()
    frames = sys._current_frames()
    monkeypatch.setattr(runner_module.threading, 'enumerate', lambda: [current])
    monkeypatch.setattr(sys, '_current_frames', lambda: frames)
    snapshot = worker_thread_identity_snapshot(capture_python_stacks=True)
    assert len(snapshot) == 1
    assert snapshot[0]['native_id'] == current.native_id
    assert snapshot[0]['python_stack']
    assert len(snapshot[0]['python_stack']) <= 24
    assert any(frame['function'] == 'test_worker_thread_identity_snapshot_can_capture_bounded_python_stacks'
        for frame in snapshot[0]['python_stack'])


def test_executor_wait_diagnostics_preserve_result_and_bound_entity_counts():
    class FakeExecutor:
        def __init__(self):
            self.calls = 0
            self.results = []
        def wait_for_ready_callbacks(self, *args, **kwargs):
            self.calls += 1
            result = ('handler', NS(topic_name='/safety/input'), NS(name='safety_supervisor'))
            self.results.append(result)
            return result

    executor = FakeExecutor()
    wall = iter((10, 40, 50, 100))
    cpu = iter((3, 8, 11, 21))
    take_snapshot = instrument_executor_waits(executor,
        now_ns=lambda: next(wall), thread_time_ns=lambda: next(cpu))

    first = executor.wait_for_ready_callbacks('timeout')
    second = executor.wait_for_ready_callbacks()
    assert first is executor.results[0]
    assert second is executor.results[1]
    assert executor.calls == 2
    assert take_snapshot() == {
        'calls':2, 'returned':2, 'wall_ns':80, 'thread_cpu_ns':15,
        'max_wall_ns':50, 'max_thread_cpu_ns':10,
        'max_wait_wall_entity':'SimpleNamespace|/safety/input|safety_supervisor',
        'max_wait_thread_cpu_entity':'SimpleNamespace|/safety/input|safety_supervisor',
        'entities':{'SimpleNamespace|/safety/input|safety_supervisor':2},
        'errors':0, 'last_error':None,
    }
    assert take_snapshot()['calls'] == 0


def test_executor_wait_diagnostics_do_not_trace_rclpy_internals(monkeypatch):
    import sys
    result = ('handler', NS(topic_name='/clock'), NS(name='safety_supervisor'))

    class FakeExecutor:
        def wait_for_ready_callbacks(self, *args, **kwargs):
            return result

    def reject_trace(*_args, **_kwargs):
        raise AssertionError('executor diagnostic must not install a line trace')

    monkeypatch.setattr(sys, 'settrace', reject_trace)
    executor = FakeExecutor()
    clock = iter((10, 20)).__next__
    cpu = iter((2, 5)).__next__
    take_snapshot = instrument_executor_waits(
        executor, now_ns=clock, thread_time_ns=cpu)

    assert executor.wait_for_ready_callbacks(timeout_sec=0.1) is result
    snapshot = take_snapshot()
    assert snapshot == {
        'calls':1, 'returned':1, 'wall_ns':10, 'thread_cpu_ns':3,
        'max_wall_ns':10, 'max_thread_cpu_ns':3,
        'max_wait_wall_entity':'SimpleNamespace|/clock|safety_supervisor',
        'max_wait_thread_cpu_entity':'SimpleNamespace|/clock|safety_supervisor',
        'entities':{'SimpleNamespace|/clock|safety_supervisor':1},
        'errors':0, 'last_error':None,
    }


def test_worker_emit_reports_lock_wait_and_sink_delay_without_changing_event():
    class SlowLock:
        def __enter__(self):
            threading.Event().wait(.03)
        def __exit__(self, *args):
            return False

    for lock, delay_sink in ((SlowLock(), False), (threading.RLock(), True)):
        calls = []
        def sink(name, facts):
            calls.append((name, facts))
            if name == 'SLOW_EVENT' and delay_sink:
                threading.Event().wait(.03)
        worker = object.__new__(TrainingWorkerIO)
        worker._emit_lock = lock
        worker.events = []
        worker._accepted_policy_event_keys = set()
        worker._event_sink = sink
        worker._emit('SLOW_EVENT', {'source':'fake'})
        assert calls[0] == ('SLOW_EVENT', {'source':'fake'})
        assert calls[1][0] == 'B23_WORKER_EVENT_BLOCK'
        assert calls[1][1]['event_name'] == 'SLOW_EVENT'
        assert calls[1][1]['threshold_ns'] == 20_000_000
        assert calls[1][1]['lock_started_ns'] <= calls[1][1]['lock_acquired_ns']
        assert calls[1][1]['lock_acquired_ns'] <= calls[1][1]['lock_work_done_ns']
        if delay_sink:
            assert calls[1][1]['sink_wall_ns'] > 20_000_000
        else:
            assert calls[1][1]['lock_wait_ns'] > 20_000_000


def test_worker_emit_profiles_slow_presink_lock_work_after_release():
    class SlowCopy:
        def __deepcopy__(self, _memo):
            threading.Event().wait(.03)
            return 'copied'

    calls=[]
    worker=object.__new__(TrainingWorkerIO)
    worker._emit_lock=threading.RLock()
    worker.events=[]
    worker._accepted_policy_event_keys=set()
    def sink(name,facts):
        if name=='B23_WORKER_EVENT_BLOCK':
            assert not worker._emit_lock._is_owned()
        calls.append((name,facts))
    worker._event_sink=sink
    worker._emit('SAFETY_REJECTED', {'payload':SlowCopy()})
    assert worker.events==[('SAFETY_REJECTED', {'payload':'copied'})]
    diagnostic=calls[-1][1]
    assert calls[-1][0]=='B23_WORKER_EVENT_BLOCK'
    assert diagnostic['event_name']=='SAFETY_REJECTED'
    assert diagnostic['lock_work_ns']>20_000_000
    assert diagnostic['sink_wall_ns']<diagnostic['lock_work_ns']


def test_reset_emit_diagnostic_budget_is_bounded_across_threads():
    calls=[]
    worker=object.__new__(TrainingWorkerIO)
    worker._emit_lock=threading.RLock()
    worker.events=[]; worker._accepted_policy_event_keys=set()
    worker._reset_emit_trace_state={'lock':threading.Lock(),'remaining':2}
    def sink(name,facts):
        if name=='ORIGINAL': threading.Event().wait(.003)
        calls.append((name,facts))
    worker._event_sink=sink
    threads=[threading.Thread(target=worker._emit,args=('ORIGINAL',{'index':i})) for i in range(4)]
    for thread in threads: thread.start()
    for thread in threads: thread.join(1)
    assert not any(thread.is_alive() for thread in threads)
    assert sorted(f['index'] for name,f in calls if name=='ORIGINAL')==list(range(4))
    diagnostics=[f for name,f in calls if name=='B23_WORKER_EVENT_BLOCK']
    assert len(diagnostics)==2 and all(f['threshold_ns']==2_000_000 for f in diagnostics)
    assert worker._reset_emit_trace_state['remaining']==0


def test_queued_run_evidence_preserves_order_and_does_not_wait_for_blocked_sink():
    entered, release, producer_done = threading.Event(), threading.Event(), threading.Event()
    rows = []
    class Sink:
        def record(self, event, facts, *, collected_ns=None):
            if event == 'first':
                entered.set()
                assert release.wait(2.)
            rows.append((event, facts, collected_ns))
        def sync(self):
            return None
        def close(self):
            return None
    sink = QueuedRunEvidence(Sink(), capacity=4)
    sink.record('first', {'value':1})
    assert entered.wait(1.)
    producer = threading.Thread(target=lambda: (sink.record('second', {'value':2}), producer_done.set()))
    producer.start()
    try:
        assert producer_done.wait(.1), 'callback-side record blocked behind the evidence sink'
    finally:
        release.set()
        producer.join(1.)
    sink.close(deadline_ns=runner_module.time.monotonic_ns()+2_000_000_000)
    assert [row[0] for row in rows] == ['first','second']
    assert all(type(row[2]) is int and row[2] > 0 for row in rows)


def test_final_child_evidence_callback_is_decoupled_from_blocked_filesystem_sink(monkeypatch):
    entered, release = threading.Event(), threading.Event()
    rows = []

    class SlowFinalEvidence:
        def __init__(self, root, role, *, run_id, invocation_id):
            assert role == 'final'
            self.run_id, self.invocation_id = run_id, invocation_id

        def record(self, event, facts, *, collected_ns=None):
            entered.set()
            assert release.wait(2.)
            rows.append((event, facts, collected_ns))

        def sync(self):
            return None

        def close(self):
            return None

    monkeypatch.setattr(runner_module, 'RunEvidence', SlowFinalEvidence)
    sink = runner_module.final_child_evidence_sink('/unused',
        role='final', run_id='B23_FINAL_SINK_TEST',
        invocation_id='inv-final-sink-test')
    callback_started = time.monotonic_ns()
    sink.record('FINAL_PUBLISHED', {'publish_sequence': 7})
    callback_elapsed_ns = time.monotonic_ns() - callback_started
    try:
        assert entered.wait(1.)
        assert callback_elapsed_ns < 20_000_000, (
            'Final publisher callback waited on its evidence filesystem sink')
    finally:
        release.set()
    sink.close(deadline_ns=runner_module.time.monotonic_ns()+2_000_000_000)
    assert len(rows) == 1
    assert rows[0][0:2] == ('FINAL_PUBLISHED', {'publish_sequence':7})
    assert type(rows[0][2]) is int and rows[0][2] > 0


def test_r08_final_callback_diagnostic_records_receiver_gap_and_slow_callback():
    now = {'ns':100}
    events = []
    def callback(_node, _envelope):
        now['ns'] += 30_000_000
        return 'published'
    wrapped = r08_final_callback_diagnostic(callback,
        lambda name, facts: events.append((name, facts)),
        monotonic_ns=lambda:now['ns'])
    first = NS(sequence=775, source=4, episode_generation=4,
        reset_epoch=4, runtime_generation=5)
    second = NS(sequence=780, source=4, episode_generation=4,
        reset_epoch=4, runtime_generation=5)

    assert wrapped(object(), first) == 'published'
    now['ns'] = 3_000_000_200
    assert wrapped(object(), second) == 'published'

    assert [name for name, _ in events] == [
        'FINAL_CALLBACK_SLOW', 'FINAL_CALLBACK_ARRIVAL_GAP',
        'FINAL_CALLBACK_SLOW']
    gap = events[1][1]
    assert gap == {
        'previous_callback_ns':100,
        'callback_started_ns':3_000_000_200,
        'arrival_gap_ns':3_000_000_100,
        'previous_sequence':775,
        'previous_source':4,
        'sequence':780,
        'source':4,
        'identity':[4, 4, 5],
    }
    assert events[2][1]['callback_elapsed_ns'] == 30_000_000


def test_r08_final_callback_diagnostic_leaves_normal_callbacks_unrecorded():
    now = {'ns':100}
    events = []
    def callback(_node, _envelope):
        now['ns'] += 1_000_000
        return None
    wrapped = r08_final_callback_diagnostic(callback,
        lambda name, facts: events.append((name, facts)),
        monotonic_ns=lambda:now['ns'])
    for sequence in (1, 2):
        wrapped(object(), NS(sequence=sequence, source=4,
            episode_generation=1, reset_epoch=1, runtime_generation=1))
        now['ns'] += 200_000_000
    assert events == []


def test_queued_run_evidence_records_original_monotonic_collection_time(tmp_path):
    underlying = RunEvidence(tmp_path, 'worker', run_id='B23_TEST', invocation_id='test-invocation')
    sink = QueuedRunEvidence(underlying)
    before = runner_module.time.monotonic_ns()
    sink.record('QUEUED_SAMPLE', {'identity':'pinned'})
    after = runner_module.time.monotonic_ns()
    sink.close(deadline_ns=runner_module.time.monotonic_ns()+2_000_000_000)
    import json
    record = json.loads((tmp_path/'worker-events.jsonl').read_text().strip())
    assert record['event'] == 'QUEUED_SAMPLE'
    assert record['facts'] == {'identity':'pinned'}
    assert before <= record['collected_ns'] <= after


def test_queued_run_evidence_sink_failure_is_retained_and_fails_close():
    class BrokenSink:
        def record(self, event, facts, *, collected_ns=None):
            raise OSError('injected evidence write failure')
        def sync(self):
            return None
        def close(self):
            return None
    sink = QueuedRunEvidence(BrokenSink())
    sink.record('SAMPLE', {})
    with pytest.raises(RuntimeError, match='queued worker evidence writer failed'):
        sink.close(deadline_ns=runner_module.time.monotonic_ns()+2_000_000_000)


def test_case_phase_is_bound_in_packet_and_capacity_one_guard():
    from mecanum_nav_rl.runtime_simulation.b23_runner import campaign_phase, verify_guard_authority
    assert campaign_phase('R01a') == 'smoke'
    assert campaign_phase('R01e') == 'fault_task'
    assert campaign_phase('R02a') == 'fault_task'
    assert campaign_phase('R02b') == 'fault_task'
    assert campaign_phase('R02e') == 'fault_task'
    assert campaign_phase('R02f') == 'fault_task'
    assert campaign_phase('R02g') == 'fault_task'
    assert campaign_phase('R04a') == 'fault_task'
    assert campaign_phase('R05') == 'fault_task'
    assert campaign_phase('R06a') == 'fault_task'
    assert campaign_phase('R06b') == 'fault_task'
    assert campaign_phase('R06c') == 'fault_task'
    assert campaign_phase('R07a') == 'fault_task'
    assert campaign_phase('R07b') == 'fault_task'
    assert campaign_phase('R07c') == 'fault_task'
    assert campaign_phase('R07d') == 'fault_task'
    assert campaign_phase('R09a') == 'fault_task'
    assert campaign_phase('R09b') == 'fault_task'
    assert campaign_phase('R08') == 'soak'
    packet = {'case': 'R01e', 'run_id': 'B23_R01E_TEST'}
    authority = {'run_id': packet['run_id'], 'capacity': 1, 'packet_sha256': 'a'*64,
        'phase': 'fault_task', 'consumed': False}
    assert verify_guard_authority(packet, authority, 'a'*64) == 'fault_task'
    for key, bad in [('phase', 'smoke'), ('run_id', 'B23_R01A_TEST'),
                     ('capacity', 2), ('packet_sha256', 'b'*64), ('consumed', True)]:
        original = authority[key]
        authority[key] = bad
        with pytest.raises(RuntimeError, match='authority does not match packet case/phase'):
            verify_guard_authority(packet, authority, 'a'*64)
        authority[key] = original
    with pytest.raises(ValueError, match='unsupported B2.3 campaign case'):
        campaign_phase('R10')


def test_worker_safety_timer_executor_runs_independently_and_joins():
    """Production worker keeps Safety callbacks off the ingress executor pump."""
    import threading

    safety_started = threading.Event()
    safety_release = threading.Event()
    observed = {}

    class SafetyExecutor:
        def spin_once(self, *, timeout_sec):
            observed['safety_thread'] = threading.current_thread().name
            observed['safety_timeout'] = timeout_sec
            safety_started.set()
            assert safety_release.wait(1.0)

        def shutdown(self, timeout_sec):
            observed['safety_shutdown_timeout'] = timeout_sec
            safety_release.set()
            return True

        def remove_node(self, _node):
            pass

    class MainExecutor:
        def wait_for_ready_callbacks(self, *, timeout_sec):
            from rclpy.executors import TimeoutException
            if 'main_thread' in observed:
                raise TimeoutException()
            observed['main_timeout'] = timeout_sec
            assert safety_started.wait(0.5), 'Safety executor did not start independently'
            class Handler:
                def __call__(self):
                    observed['main_thread'] = threading.current_thread().name
                    worker.stop_requested = True
                    worker.worker_executor_stop.set()
                def exception(self): return None
                def result(self): return None
            return Handler(), None, None

        def shutdown(self, timeout_sec):
            observed['main_shutdown_timeout'] = timeout_sec
            return True

        def remove_node(self, _node):
            pass

    class Context:
        def ok(self):
            return True

        def shutdown(self):
            observed['context_shutdown'] = True

    class SafetyNode:
        def _start_local_training_liveness_monitor(self):
            observed['safety_liveness_started'] = True

        def _stop_local_training_liveness_monitor(self):
            observed['safety_liveness_stopped'] = True

    worker = TrainingWorkerIO.__new__(TrainingWorkerIO)
    worker.safety = SafetyNode()
    worker.safety_executor = SafetyExecutor()
    worker.executor = MainExecutor()
    worker.safety_thread = None
    worker.worker_executor_stop = threading.Event()
    worker.worker_executor_thread = None
    worker.worker_executor_error = None
    worker.pump_task = None
    worker.pump_error = None
    worker.safety_executor_error = None
    worker.receipt_executor_error = None
    worker.stop_requested = False
    worker.abort_requested = None
    worker.now = time.monotonic_ns
    worker.pause = asyncio.sleep
    worker.context = Context()
    worker.nodes = []
    worker.emit = lambda *_args, **_kwargs: None
    worker._deliver_future_ground_truth_after_clock = lambda: None
    worker._deliver_future_receipts_after_clock = lambda: None
    worker._deliver_r04d_ingress_lifecycle_if_due = lambda: None

    async def exercise():
        worker.start_pump()
        await asyncio.wait_for(worker.pump_task, timeout=1.0)

    asyncio.run(exercise())
    errors = worker.close_context()
    assert errors == [], errors
    assert observed['safety_thread'] == 'b23-safety-steady-executor'
    assert observed['main_thread'] == 'b23-worker-ingress-executor'
    assert observed['main_thread'] != observed['safety_thread']
    assert observed['main_timeout'] == runner_module.COORDINATOR_EXECUTOR_WAIT_S
    assert observed['safety_timeout'] == runner_module.SAFETY_EXECUTOR_WAIT_S
    assert observed['safety_shutdown_timeout'] == 1.0
    assert observed['context_shutdown'] is True
    assert observed['safety_liveness_started'] is True
    assert observed['safety_liveness_stopped'] is True
    assert worker.safety_thread is not None and not worker.safety_thread.is_alive()
    assert worker.worker_executor_thread is None


def test_local_training_safety_executor_uses_four_workers_for_isolated_timer_group(monkeypatch):
    import sys
    calls = []
    context = object()

    class MultiThreadedExecutorFake:
        def __init__(self, *, num_threads, context):
            calls.append((num_threads, context))

    monkeypatch.setitem(sys.modules, 'rclpy.executors',
        NS(MultiThreadedExecutor=MultiThreadedExecutorFake))
    result = runner_module._new_local_training_safety_executor(context)

    assert isinstance(result, MultiThreadedExecutorFake)
    assert calls == [(4, context)]


def test_run_evidence_serializes_concurrent_safety_and_worker_records(tmp_path):
    from mecanum_nav_rl.runtime_simulation.b23_runner import RunEvidence

    evidence = RunEvidence(tmp_path, 'worker', run_id='B23-THREAD-TEST',
        invocation_id='inv-thread-test')
    failures = []

    def write_events(prefix):
        try:
            for index in range(40):
                evidence.record(prefix, {'index': index})
        except BaseException as error:
            failures.append(error)

    threads = [threading.Thread(target=write_events, args=(f'event-{index}',))
        for index in range(3)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=2.0)
    assert not failures, failures
    assert all(not thread.is_alive() for thread in threads)
    evidence.close()
    records = [json.loads(line) for line in (tmp_path / 'worker-events.jsonl').read_text().splitlines()]
    assert len(records) == 120
    assert all(record['invocation_id'] == 'inv-thread-test' for record in records)


def test_run_evidence_buffers_hot_path_until_explicit_sync(tmp_path):
    from mecanum_nav_rl.runtime_simulation.b23_runner import RunEvidence

    evidence = RunEvidence(tmp_path, 'worker', run_id='B23-BUFFER-TEST',
        invocation_id='inv-buffer-test')
    evidence.record('PHYSICS_PAIR', {'iteration': 1, 'stamp_ns': 10})
    events_path = tmp_path/'worker-events.jsonl'
    assert events_path.read_bytes() == b'', 'hot-path append must not flush synchronously'

    evidence.sync()
    rows = [json.loads(line) for line in events_path.read_text().splitlines()]
    assert len(rows) == 1 and rows[0]['facts'] == {'iteration': 1, 'stamp_ns': 10}
    evidence.close()


def test_native_control_event_is_visible_to_cross_process_reader_before_sync(tmp_path):
    """The worker polls this index before native watchdog expiry; expose full rows promptly."""
    from mecanum_nav_rl.runtime_simulation.b23_runner import RunEvidence

    evidence = RunEvidence(tmp_path, 'parent', run_id='B23-NATIVE-FLUSH',
        invocation_id='inv-native-flush')
    evidence.record('owned_process_output', {
        'process':'server', 'pid':123, 'command':['gz', 'sim'], 'stream':'stdout',
        'text':('[Msg] B23_ADMISSION_ACCEPTED session=session-a backend=11 ingress=22 '
            'sample=33 source_ns=44000000 receive_ns=55 processed_ns=66 iteration=7')})
    path = tmp_path/'native-events.jsonl'
    raw = path.read_bytes()
    rows = [json.loads(line) for line in raw.splitlines()]
    assert len(rows) == 1, raw
    assert rows[0]['kind'] == 'B23_ADMISSION_ACCEPTED'
    assert rows[0]['fields']['sample'] == '33'
    assert rows[0]['invocation_id'] == 'inv-native-flush'
    evidence.close()


def test_published_policy_receipt_is_visible_to_cross_process_reader_before_close(tmp_path):
    """R03 verifies a dropped receipt before the separate publisher exits."""
    from mecanum_nav_rl.runtime_simulation.b23_runner import RunEvidence

    evidence = RunEvidence(tmp_path, 'final', run_id='B23-POLICY-RECEIPT-FLUSH',
        invocation_id='inv-policy-receipt-flush')
    evidence.record('policy_final_published', {
        'source_sequence':1, 'step_index':1, 'publisher_instance_id':42,
        'publish_sequence':77, 'receipt_cdr_hex':'0102'})
    path = tmp_path/'policy_final_published.jsonl'
    rows = [json.loads(line) for line in path.read_bytes().splitlines()]
    assert len(rows) == 1
    assert rows[0]['event'] == 'policy_final_published'
    assert rows[0]['facts']['publish_sequence'] == 77
    assert rows[0]['invocation_id'] == 'inv-policy-receipt-flush'
    evidence.close()


def test_policy_adapter_issuance_is_visible_to_live_verifier_before_sync(tmp_path):
    """R04b checks the issued candidate before the worker evidence sink closes."""
    from mecanum_nav_rl.runtime_simulation.b23_runner import RunEvidence

    evidence = RunEvidence(tmp_path, 'worker', run_id='B23-ADAPTER-ISSUANCE-FLUSH',
        invocation_id='inv-adapter-issuance-flush')
    evidence.record('policy_adapter_issued', {
        'step_index':1, 'sequence':1, 'source_instance_id':42,
        'transition_id':'policy-1', 'steady_ns':90})
    path = tmp_path/'policy_adapter_issued.jsonl'
    rows = [json.loads(line) for line in path.read_bytes().splitlines()]
    assert len(rows) == 1
    assert rows[0]['event'] == 'policy_adapter_issued'
    assert rows[0]['facts']['transition_id'] == 'policy-1'
    assert rows[0]['invocation_id'] == 'inv-adapter-issuance-flush'
    evidence.close()


def test_final_lifecycle_delivery_is_visible_to_live_r04d_verifier_before_sync(tmp_path):
    from mecanum_nav_rl.runtime_simulation.b23_runner import RunEvidence

    evidence = RunEvidence(tmp_path, 'final', run_id='B23-R04D-FINAL-FLUSH',
        invocation_id='inv-r04d-final-flush')
    evidence.record('R04D_FINAL_LIFECYCLE_DELIVERY_COMPLETED', {
        'sequence':6, 'identity':[2,2,2], 'delivery_ns':700,
        'source_stamp_ns':1_190_000_000})
    path = tmp_path/'final-events.jsonl'
    rows = [json.loads(line) for line in path.read_bytes().splitlines()]
    assert len(rows) == 1
    assert rows[0]['event'] == 'R04D_FINAL_LIFECYCLE_DELIVERY_COMPLETED'
    assert rows[0]['facts']['delivery_ns'] == 700
    assert rows[0]['invocation_id'] == 'inv-r04d-final-flush'
    evidence.close()


def test_parent_scan_period_comes_from_verified_packet_config(monkeypatch):
    from mecanum_nav_bringup import local_training_launch_contract as contract
    from mecanum_nav_rl.runtime_simulation.b23_runner import packet_scan_period_ns

    seen = []
    document = {'training': {'local_training': {'lidar_rate_hz': 20}}}
    monkeypatch.setattr(contract, 'load_bound_config', lambda path: (
        seen.append(path) or document, 'config-pin', 'asset-pin', 'B2_SOAK_V1'))
    packet = {'resolved_config': '/pin/resolved.json', 'config_hash': 'config-pin',
        'asset_manifest_sha256': 'asset-pin'}
    assert packet_scan_period_ns(packet) == 50_000_000
    assert seen == [Path('/pin/resolved.json')]

    monkeypatch.setattr(contract, 'load_bound_config', lambda path: (
        document, 'wrong-config', 'asset-pin', 'B2_SOAK_V1'))
    with pytest.raises(ValueError, match='config/asset binding mismatch'):
        packet_scan_period_ns(packet)

    monkeypatch.setattr(contract, 'load_bound_config', lambda path: (
        {'training': {'local_training': {'lidar_rate_hz': 0}}},
        'config-pin', 'asset-pin', 'B2_SOAK_V1'))
    with pytest.raises(ValueError, match='LiDAR rate is invalid'):
        packet_scan_period_ns(packet)


def test_final_publisher_physics_lead_comes_from_verified_packet_config(monkeypatch):
    from mecanum_nav_bringup import local_training_launch_contract as contract
    from mecanum_nav_rl.runtime_simulation.b23_runner import packet_physics_step_ns

    seen = []
    document = {'training': {'local_training': {'physics_step_s': 0.01}}}
    monkeypatch.setattr(contract, 'load_bound_config', lambda path: (
        seen.append(path) or document, 'config-pin', 'asset-pin', 'B2_SOAK_V1'))
    packet = {'resolved_config': '/pin/resolved.json', 'config_hash': 'config-pin',
        'asset_manifest_sha256': 'asset-pin'}
    assert packet_physics_step_ns(packet) == 10_000_000
    assert seen == [Path('/pin/resolved.json')]

    monkeypatch.setattr(contract, 'load_bound_config', lambda path: (
        document, 'wrong-config', 'asset-pin', 'B2_SOAK_V1'))
    with pytest.raises(ValueError, match='config/asset binding mismatch'):
        packet_physics_step_ns(packet)

    monkeypatch.setattr(contract, 'load_bound_config', lambda path: (
        {'training': {'local_training': {'physics_step_s': 0.0100000001}}},
        'config-pin', 'asset-pin', 'B2_SOAK_V1'))
    with pytest.raises(ValueError, match='integral nanoseconds'):
        packet_physics_step_ns(packet)


def test_d04_soak_schedule_and_unit_budget_are_exact():
    from mecanum_nav_rl.runtime_simulation.b23_runner import soak_action, service_properties_for
    assert soak_action(0, 1) == (0., 0., 0.)
    assert soak_action(0, 5) == (0., 0., 0.)
    assert soak_action(0, 6) == (0.40, 0., 0.)
    assert soak_action(1, 25) == (-0.40, 0., 0.)
    assert soak_action(5, 6) == (0.30, -0.25, 0.30)
    assert soak_action(29, 26) == (0., 0., 0.)
    assert len([soak_action(i, step) for i in range(30)
        for step in range(1, (34 if i < 10 else 33)+1)]) == 1000
    assert 'RuntimeMaxSec=180s' in service_properties_for(120)
    assert 'RuntimeMaxSec=960s' in service_properties_for(900)
    with pytest.raises(ValueError, match='active runtime budget'):
        service_properties_for(180)


def _write_complete_soak_ledgers(root):
    for name in ('policy_adapter_issued.jsonl','policy_final_published.jsonl',
                 'policy_backend_applied.jsonl','b1_transition_committed.jsonl'):
        (root / name).write_text(''.join(json.dumps({'facts': {
            'transition_id': f'transition-{index}'}}) + '\n' for index in range(1000)))


def test_r08_unfinished_scheduled_slots_are_collection_cutoffs_and_continue(tmp_path, monkeypatch):
    import asyncio
    from mecanum_nav_rl.runtime_simulation.b23_runner import _run_b2_soak

    run_root = tmp_path / 'run'
    run_root.mkdir()
    _write_complete_soak_ledgers(run_root)
    events = []
    sink_state = {'synced':False}
    original_read_counts = runner_module._soak_ledger_counts

    def read_counts_after_sync(root):
        assert sink_state['synced'], 'soak ledgers read before evidence sink sync'
        return original_read_counts(root)

    monkeypatch.setattr(runner_module, '_soak_ledger_counts', read_counts_after_sync)
    def no_physics_evidence(*_args, **_kwargs):
        raise RuntimeError('R08 worker Physics evidence unavailable: fake')
    monkeypatch.setattr(runner_module, '_r08_motion_coverage', no_physics_evidence)

    class FakeIO:
        deadline_ns = 10**30
        descriptor = {'run_root':str(run_root), 'invocation_id':'inv-test',
            'session_id':'session-test','config_hash':'config-test',
            'backend_instance_id':123}

        def __init__(self):
            self.episode_index = -1
            self.step_index = 0
            self.resets = []
            self.actions = []

        async def reset_episode(self, _b1, *, seed, target, paused_hold_s):
            self.episode_index += 1
            self.step_index = 0
            self.resets.append((seed, target, paused_hold_s))

        async def policy_step(self, _b1, action):
            self.step_index += 1
            self.actions.append((self.episode_index, self.step_index, action))
            return NS(termination=NS(terminated=False, truncated=False))

    io = FakeIO()
    monkeypatch.setattr(runner_module.time, 'monotonic_ns', lambda: 0)
    class FakeSink:
        def record(self, name, facts):
            events.append((name, facts))

        def sync(self):
            sink_state['synced'] = True

    with pytest.raises(RuntimeError, match='R08 worker Physics evidence unavailable'):
        asyncio.run(_run_b2_soak(io, object(), {
            'reset_target':{'x_m':0.,'y_m':0.,'z_m':0.,'yaw_rad':0.},
            'episode_seeds':[2026102900 + index for index in range(30)],
            'run_root':str(run_root), 'run_id':'R08-TEST'}, FakeSink()))

    cutoffs = [facts for name, facts in events if name == 'COLLECTION_CUTOFF']
    assert len(io.resets) == 30
    assert len(io.actions) == 1000
    assert [item['episode_index'] for item in cutoffs] == list(range(30))
    assert all(item['episode_complete'] is False for item in cutoffs)
    assert cutoffs[0]['reason'] == 'scheduled_slot_unfinished'
    assert cutoffs[-1]['reason'] == 'final_slot_unfinished'


def test_r08_task_terminal_before_final_slot_still_fails_schedule(tmp_path, monkeypatch):
    import asyncio
    from mecanum_nav_rl.runtime_simulation.b23_runner import _run_b2_soak

    class FakeIO:
        deadline_ns = 10**30
        descriptor = {'run_root':str(tmp_path)}

        def __init__(self):
            self.episode_index = -1
            self.step_index = 0

        async def reset_episode(self, _b1, *, seed, target, paused_hold_s):
            self.episode_index += 1
            self.step_index = 0

        async def policy_step(self, _b1, _action):
            self.step_index += 1
            terminal = self.episode_index == 0 and self.step_index == 34
            return NS(termination=NS(terminated=terminal, truncated=False))

    monkeypatch.setattr(runner_module.time, 'monotonic_ns', lambda: 0)
    with pytest.raises(RuntimeError, match='terminal before final episode invalidates fixed schedule'):
        asyncio.run(_run_b2_soak(FakeIO(), object(), {
            'reset_target':{'x_m':0.,'y_m':0.,'z_m':0.,'yaw_rad':0.},
            'episode_seeds':[2026102900 + index for index in range(30)],
            'run_root':str(tmp_path)}, NS(record=lambda *_args: None)))


def test_r05_native_mask_poll_waits_for_event_file_and_complete_record(tmp_path):
    from mecanum_nav_rl.runtime_simulation.b23_runner import r05_contact_coverage_mask_event

    path = tmp_path / 'native-events.jsonl'
    assert r05_contact_coverage_mask_event(path) is None
    path.write_bytes(b'{"kind":"B23_CONTACT_COVERAGE_MASKED","fields":')
    assert r05_contact_coverage_mask_event(path) is None
    path.write_bytes(path.read_bytes() + b'{"masked":"1"}}\n')
    assert r05_contact_coverage_mask_event(path) == {
        'kind': 'B23_CONTACT_COVERAGE_MASKED', 'fields': {'masked': '1'}}
    path.write_bytes(b'{broken}\n')
    with pytest.raises(json.JSONDecodeError):
        r05_contact_coverage_mask_event(path)


def test_r05_wait_tolerates_exact_fault_status_until_zero_override_is_published():
    worker = object.__new__(TrainingWorkerIO)
    worker.stop_requested = False
    worker.abort_requested = None
    worker.pump_error = None
    worker.now = lambda: 100
    worker.ros_now = lambda: 50
    worker.deadline_ns = 200
    worker.last_clock_ns = 50
    worker.last_clock_advance_ns = 99
    worker.expected_paused = False
    worker.ingress = NS(fault=None,
        backend_state=NS(fault_flags=16, local_zero_override=False))

    worker.check(expected_native_fault_flags=16)
    worker.ingress.backend_state.local_zero_override = True
    worker.check(expected_native_fault_flags=16)
    with pytest.raises(RuntimeError, match='native fault flags=16'):
        worker.check(expected_native_fault_flags=None)
    worker.ingress.backend_state.fault_flags = 8
    with pytest.raises(RuntimeError, match='native fault flags=8'):
        worker.check(expected_native_fault_flags=16)


def test_worker_check_accepts_only_packet_pinned_fault_transition_set():
    worker = object.__new__(TrainingWorkerIO)
    worker.stop_requested = False
    worker.abort_requested = None
    worker.pump_error = None
    worker.now = lambda: 100
    worker.ros_now = lambda: 50
    worker.deadline_ns = 200
    worker.last_clock_ns = 50
    worker.last_clock_advance_ns = 99
    worker.expected_paused = False
    worker.ingress = NS(fault=None, backend_state=NS(fault_flags=1))

    worker.check(expected_native_fault_flags=(1, 7))
    worker.ingress.backend_state.fault_flags = 7
    worker.check(expected_native_fault_flags=(1, 7))
    worker.ingress.backend_state.fault_flags = 3
    with pytest.raises(RuntimeError, match='native fault flags=3'):
        worker.check(expected_native_fault_flags=(1, 7))


def test_r02d_late_receipt_wait_requires_exact_old_sequence_gate_record(tmp_path):
    from mecanum_nav_rl.runtime_simulation.b23_runner import await_r02_late_receipt_close

    clock = {'steady_ns':100, 'pauses':0}
    state = NS(fault_flags=0, local_zero_override=False)
    native = tmp_path/'native-events.jsonl'
    native.write_text('')
    receipt = NS(final_publish_sequence=52)
    worker = object.__new__(TrainingWorkerIO)
    worker.stop_requested = False
    worker.abort_requested = None
    worker.pump_error = None
    worker.now = lambda: clock['steady_ns']
    worker.ros_now = lambda: 50
    worker.deadline_ns = 1_000
    worker.last_clock_ns = 50
    worker.last_clock_advance_ns = clock['steady_ns']
    worker.expected_paused = False
    worker.ingress = NS(fault=None, backend_state=state)
    release = {'observed':False}

    async def pause(_duration_s):
        clock['pauses'] += 1
        clock['steady_ns'] += 10
        if clock['pauses'] == 1:
            release['observed'] = True
            native.write_text(json.dumps({'kind':'B23_RECEIPT_GATE_RESULT','fields':{
                'disposition':'5','reason':'replay_or_old_sequence','key':'52','source':'1',
                'source_sequence':'1','watermark':'53','steady_ns':'130'}})+'\n')

    worker.pause = pause
    worker.descriptor = {'native_events_path':str(native)}
    result = asyncio.run(await_r02_late_receipt_close(
        worker, release_predicate=lambda: release['observed'], receipt=receipt,
        step_index=1, deadline_ns=900))

    assert result[0]['fields']['reason'] == 'replay_or_old_sequence'
    assert result[0]['fields']['key'] == '52'
    assert state.fault_flags == 0
    assert clock['pauses'] == 1


def test_r07c_owned_server_restart_scopes_expected_clock_stall():
    worker = object.__new__(TrainingWorkerIO)
    worker.stop_requested = False
    worker.abort_requested = None
    worker.pump_error = None
    worker.now = lambda: 1_500_000_001
    worker.ros_now = lambda: 10
    worker.deadline_ns = 10_000_000_000
    worker.last_clock_ns = 10
    worker.last_clock_advance_ns = 0
    worker.expected_paused = False
    worker._r07c_restart_clock_phase = 'restart_in_progress'
    worker._r07c_restart_clock_grace_deadline_ns = None
    worker._r07b_rollback_observed = None
    worker._r07b_rollback_pending_before_ns = None
    worker.ingress = NS(fault=None, backend_state=None)
    worker.emit = lambda *_: None

    worker.check()

    worker._r07c_restart_clock_phase = 'awaiting_clock'
    worker._r07c_restart_clock_grace_deadline_ns = 2_000_000_000
    worker.check()
    worker.now = lambda: 2_000_000_000
    with pytest.raises(RuntimeError, match='unexpected clock stall exceeded 1 s'):
        worker.check()


def test_r07c_clock_resume_restores_normal_one_second_stall_guard():
    worker = object.__new__(TrainingWorkerIO)
    worker.stop_requested = False
    worker.abort_requested = None
    worker.pump_error = None
    worker.now = lambda: 1_500_000_001
    worker.ros_now = lambda: 11
    worker.deadline_ns = 10_000_000_000
    worker.last_clock_ns = 10
    worker.last_clock_advance_ns = 0
    worker.expected_paused = False
    worker._r07c_restart_clock_phase = 'awaiting_clock'
    worker._r07c_restart_clock_grace_deadline_ns = 2_000_000_000
    worker._r07c_restart_started_ns = 1
    worker._r07b_rollback_observed = None
    worker._r07b_rollback_pending_before_ns = None
    worker.ingress = NS(fault=None, backend_state=None)
    events = []
    worker.emit = lambda name, facts: events.append((name, facts))

    worker.check()

    assert worker._r07c_restart_clock_phase == 'idle'
    assert worker._r07c_restart_clock_grace_deadline_ns is None
    assert events == [('B23_R07C_SIM_CLOCK_RESUMED_AFTER_BACKEND_RESTART', {
        'restart_started_ns':1,'clock_resumed_ns':1_500_000_001,'ros_time_ns':11})]
    worker.now = lambda: 2_500_000_002
    with pytest.raises(RuntimeError, match='unexpected clock stall exceeded 1 s'):
        worker.check()


def test_r07c_owned_server_restart_allows_one_clock_epoch_reset_only():
    worker = object.__new__(TrainingWorkerIO)
    worker.stop_requested = False
    worker.abort_requested = None
    worker.pump_error = None
    worker.now = lambda: 1_500_000_001
    worker.ros_now = lambda: 10
    worker.deadline_ns = 10_000_000_000
    worker.last_clock_ns = 20
    worker.last_clock_advance_ns = 0
    worker.expected_paused = False
    worker._r07c_restart_clock_phase = 'restart_in_progress'
    worker._r07c_restart_clock_grace_deadline_ns = None
    worker._r07c_restart_started_ns = 5
    worker._r07c_clock_rollback_observed = False
    worker._r07b_rollback_observed = None
    worker._r07b_rollback_pending_before_ns = None
    worker.ingress = NS(fault=None, backend_state=None)
    events = []
    worker.emit = lambda name, facts: events.append((name, facts))

    worker.check()

    assert worker.last_clock_ns == 10
    assert worker._r07c_clock_rollback_observed is True
    assert events[0] == ('B23_R07C_AUTHORIZED_CLOCK_EPOCH_RESET', {
        'previous_ros_ns':20,'current_ros_ns':10,'restart_started_ns':5,
        'observed_steady_ns':1_500_000_001})
    worker.ros_now = lambda: 9
    with pytest.raises(RuntimeError, match='more than one simulation clock rollback'):
        worker.check()


def test_r07c_restart_epoch_oracle_is_quarantined_before_ingress():
    from nav_msgs.msg import Odometry
    from rclpy.serialization import serialize_message
    worker = object.__new__(TrainingWorkerIO)
    worker.now = lambda: 100
    worker.emit = lambda name, facts: events.append((name, facts))
    worker._r07c_restart_started_ns = 50
    worker.descriptor = {'backend_instance_id':123}
    events = []
    delivered = []
    msg = Odometry()
    msg.header.stamp.sec = 0
    msg.header.stamp.nanosec = 7
    wire = serialize_message(msg)
    receive = worker.observed_callback(Odometry,
        '/mecanum/internal/ground_truth/odom', delivered.append)

    assert receive(wire, {}) is None
    assert delivered == []
    assert events[-1][0] == 'B23_R07C_RESTART_EPOCH_SAMPLE_QUARANTINED'
    assert events[-1][1]['topic'] == '/mecanum/internal/ground_truth/odom'
    assert events[-1][1]['source_stamp_ns'] == 7
    assert events[-1][1]['quarantined_before_ingress_validation'] is True


@pytest.mark.parametrize(('now_ns', 'period_ns', 'expected_ns'), [
    (891_000_000, 100_000_000, 900_000_000),
    (905_000_000, 100_000_000, 1_000_000_000),
    (1_099_000_000, 100_000_000, 1_100_000_000),
    (10, 16_000_000, 16_000_000),
])
def test_r02b_waits_for_next_scan_cutoff_before_binding(now_ns, period_ns, expected_ns):
    from mecanum_nav_rl.runtime_simulation.b23_runner import r02b_admission_release_target_ns

    assert r02b_admission_release_target_ns(now_ns, period_ns) == expected_ns
    with pytest.raises(ValueError, match='scan release phase'):
        r02b_admission_release_target_ns(now_ns, 0)


def test_r02b_releases_real_post_ack_admission_without_waiting_a_scan_period():
    from builtin_interfaces.msg import Time

    value, clock = worker()
    value.ros_now = clock.now
    value.deadline_ns = clock.ns + 200_000_000
    value.emit = lambda name, facts: events.append((name, facts))
    events = []
    published_at = []
    applied_stamp = Time(sec=0, nanosec=900_000_000)
    value.ingress = NS(pending_ack=NS(observed_steady_ns=clock.ns - 1,
        response=NS(applied_sim_stamp=applied_stamp)),
        last_published_sample_sequence=4, last_published_admission_state=1,
        admission_state=2, fault=None, backend_state=None,
        lock=threading.RLock(), admission_publication_enabled=False,
        emit=lambda *_: None)
    value.ingress._prepare_admission_publication = lambda sample, **kw: kw['deferred_publications'].append(sample)
    value.ingress._flush_safety_publications = lambda prepared, **kw: (
        published_at.append((clock.ns, value.ros_now(), prepared[0].output.snapshot.timestamp_ns)) or [5])
    sample = NS(output=NS(snapshot=NS(timestamp_ns=1_050_000_000)),
        received_steady_ns=clock.ns, lifecycle='bound-life')

    sequence = asyncio.run(value.publish_r02b_post_ack_admission(
        sample, deadline_ns=clock.ns + 200_000_000))

    assert sequence == 5
    assert len(published_at) == 1
    assert published_at[0] == (clock.ns, clock.ns, 1_050_000_000)
    event = next(facts for name, facts in events
        if name == 'R02B_ADMISSION_RELEASED_AFTER_ACK')
    assert event['applied_sim_stamp_ns'] == 900_000_000
    assert event['release_ros_ns'] == clock.ns
    assert event['sample_stamp_ns'] == 1_050_000_000


def test_r02b_production_path_releases_sample_before_refreshing_policy_issue():
    import inspect

    source = textwrap.dedent(inspect.getsource(TrainingWorkerIO.policy_step))
    tree = ast.parse(source)
    arm_pending = next(node for node in ast.walk(tree) if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute) and node.func.attr == 'arm_pending')
    admission_gate = next(item.value for item in arm_pending.keywords
        if item.arg == 'publish_admission')
    expected_gate = ast.parse('publish_admission', mode='eval').body
    assert ast.dump(admission_gate, include_attributes=False) == ast.dump(
        expected_gate, include_attributes=False)
    freeze_gate = next(item.value for item in arm_pending.keywords
        if item.arg == 'freeze_after_first')
    assert ast.dump(freeze_gate, include_attributes=False) == ast.dump(
        expected_gate, include_attributes=False)
    assert 'publish_admission = held_prebind is None and not align_admission_after_scan_boundary' in source
    release_at = source.index('publish_r02b_post_ack_admission')
    refreshed_issue_at = source.index('publish_policy_candidate(refresh_stamp=True)')
    safety_receive_at = source.index('R02b released admission delivered to Safety')
    assert release_at < refreshed_issue_at < safety_receive_at


@pytest.mark.parametrize(('initial_ros_ns', 'target_cutoff_ns'), [
    (3_420_000_000, 3_500_000_000),
    # The exact boundary is closed: Safety defers a tick stamped at cutoff.
    (3_500_000_000, 3_500_000_000),
])
def test_policy_step_waits_for_applied_zero_after_cutoff_when_bind_window_is_too_short(
        initial_ros_ns, target_cutoff_ns, tmp_path, monkeypatch):
    from mecanum_nav_rl.core.issued_command_cutoff import (
        IssuedCommandReceiptView, ReceiptSource,
    )
    from mecanum_nav_rl.core.lifecycle_types import EpisodeLifecycleIdentity
    from mecanum_nav_rl_interfaces.msg import FinalIssuedCommandReceipt

    worker = object.__new__(TrainingWorkerIO)
    clock = {'ros_ns':initial_ros_ns, 'steady_ns':50}
    status = NS(fault_flags=0, paused=False, local_zero_override=False,
        applied_receipt_valid=True, applied_final_publisher_instance_id=77,
        applied_final_publish_sequence=3, backend_instance_id=99,
        session_id='session', config_hash='a'*64,
        episode_generation=1, reset_epoch=2, runtime_generation=3)
    life = EpisodeLifecycleIdentity(1, 2, 3)
    def receipt(sequence, stamp):
        return IssuedCommandReceiptView(stamp,77,sequence,ReceiptSource.SAFE_STOP,
            88,sequence,0,'',life,'session','a'*64,(0.,0.,0.),sequence,'base_link',True)
    old = receipt(1,3_420_000_000)
    prior_window_same_phase = receipt(2,3_550_000_000)
    aligned = receipt(3,3_640_000_000)
    publications = {
        sequence:NS(final_publisher_instance_id=77,final_publish_sequence=sequence,
            source=FinalIssuedCommandReceipt.SOURCE_SAFE_STOP,
            final_command=NS(linear=NS(x=0.,y=0.),angular=NS(z=0.)))
    for sequence in (2,3)
    }
    native_path=tmp_path/'native-events.jsonl'
    applied_state = NS(fault_flags=0, paused=False, local_zero_override=False,
        applied_receipt_valid=True, applied_final_publisher_instance_id=77,
        applied_final_publish_sequence=3, backend_instance_id=99,
        session_id='session', config_hash='a'*64,
        episode_generation=1, reset_epoch=2, runtime_generation=3,
        applied_physics_iteration=365, applied_sim_stamp=NS(sec=3,nanosec=650_000_000))
    ingress = NS(receipts=[old], backend_state=status, lifecycle=life,
        application_for_receipt=lambda receipt: ({'state':applied_state,'received_ns':205}
            if receipt.final_publish_sequence == 3 else None),
        receipt_for_publication_sequence=lambda sequence: aligned if sequence == 3 else None)
    worker.ingress, worker.final = ingress, NS(publisher_instance_id=77,
        publication_for_source_sequence=lambda *,source,sequence: publications.get(sequence)
            if source == FinalIssuedCommandReceipt.SOURCE_SAFE_STOP else None)
    worker.descriptor={'run_id':'B23_TEST','session_id':'session','config_hash':'a'*64,'backend_instance_id':99,
        'native_events_path':str(native_path),'server_leader_pid':777,
        'invocation_id':'inv-1'}
    worker._native_offset, worker._native_partial = 0, b''
    worker._native_input_watermark = 0
    worker._native_safe_stop_ingress = {}
    worker.safety = NS(local_training=NS(scan_period_ns=100_000_000))
    worker.ros_now = lambda:clock['ros_ns']
    worker.now = lambda:clock['steady_ns']
    events=[]
    worker.emit=lambda name,facts:events.append((name,facts))
    waits=[]
    samples=[
        # Same modulo phase as the current clock, but one scan interval old.
        (3_650_000_000,100,prior_window_same_phase),
        (3_650_000_000,200,aligned),
    ]

    async def until(predicate, *, deadline_ns, phase, poll_interval_s=0.002):
        waits.append((deadline_ns,phase))
        if phase == 'post-cutoff native SAFE_STOP ingress with POLICY bind window':
            for stamp,steady,view in samples:
                clock.update(ros_ns=stamp,steady_ns=steady)
                ingress.receipts.append(view)
                fields={'publisher':'77','key':str(view.final_publish_sequence),
                    'source_sequence':str(view.source_sequence),'stamp_ns':str(view.publish_stamp_ns),
                    'receive_ns':str(steady)}
                with native_path.open('a') as stream:
                    stream.write(json.dumps({'kind':'B23_SAFE_STOP_RECEIPT_INGRESS',
                        'run_id':'B23_TEST',
                        'server_leader_pid':777,'invocation_id':'inv-1',
                        'fields':fields})+'\n')
                value=predicate()
                if value is not None:
                    return value
            raise AssertionError('eligible native-ingress receipt was not selected')
        assert phase == 'exact post-cutoff SAFE_STOP application in POLICY bind window'
        assert poll_interval_s == 0.0005
        clock['steady_ns']=210
        return predicate()

    worker.until=until
    monkeypatch.setattr(runner_module, 'complete_jsonl_rows',
        lambda _path: pytest.fail('POLICY bind polling must not reparse the full native log'))
    witness={'receipt':old,'state':status,'received_ns':90}
    async def early_bind(candidate):
        events.append(('EARLY_BIND_AFTER_NATIVE_INGRESS', {
            'source_sequence':candidate['receipt'].source_sequence}))
    result=asyncio.run(worker.align_policy_step_launch_window(
        deadline_ns=2_000_000_000,zero_witness=witness,
        launch_window_ns=(40_000_000, 60_000_000),
        after_native_ingress=early_bind))
    assert [phase for _,phase in waits] == [
        'post-cutoff native SAFE_STOP ingress with POLICY bind window',
        'exact post-cutoff SAFE_STOP application in POLICY bind window']
    assert result['receipt'] is aligned
    assert result['state'] is applied_state
    assert result['received_ns'] == 205
    assert [view.final_publish_sequence for view in ingress.receipts[-2:]] == [2,3]
    assert events[-3][0]=='POLICY_STEP_BIND_WINDOW_ALIGNED_AFTER_SCAN_CUTOFF'
    facts=events[-3][1]
    assert facts['target_cutoff_ns']==target_cutoff_ns
    assert facts['zero_publish_sequence']==3
    assert facts['zero_publish_stamp_ns']==3_640_000_000
    assert facts['native_receive_ns']==200
    assert facts['remaining_to_cutoff_ns']==50_000_000
    assert facts['prior_applied_zero_sequence']==1
    assert facts['prior_candidate_rejections']['not_current_scan_window'] >= 1
    assert facts['candidate_checks'] >= 2
    assert facts['remaining_to_next_cutoff_ns']==50_000_000
    assert facts['receipt_scan_window']==36
    assert facts['current_scan_window']==36
    assert facts['steady_ns']==200
    assert events[-1][0]=='POLICY_STEP_BIND_WINDOW_ZERO_APPLIED'
    event_names=[name for name,_ in events]
    assert event_names.index('POLICY_STEP_BIND_WINDOW_ALIGNED_AFTER_SCAN_CUTOFF') \
        < event_names.index('EARLY_BIND_AFTER_NATIVE_INGRESS') \
        < event_names.index('POLICY_STEP_BIND_WINDOW_ZERO_APPLIED')
    assert events[event_names.index('EARLY_BIND_AFTER_NATIVE_INGRESS')][1] == {
        'source_sequence':aligned.source_sequence}
    assert worker._native_offset == native_path.stat().st_size
    assert worker._native_safe_stop_ingress[
        ('77','3','3','3640000000')]['fields']['receive_ns'] == '200'


def test_policy_step_keeps_current_zero_witness_when_measured_launch_window_is_open():
    worker=object.__new__(TrainingWorkerIO)
    worker.ros_now=lambda:3_320_000_000
    worker.safety=NS(local_training=NS(scan_period_ns=100_000_000))
    worker.ingress=NS(receipts=[])
    witness={'bound':'actual zero witness'}
    async def unexpected_wait(*args,**kwargs):
        raise AssertionError('a full scan period remains; no alignment wait is needed')
    worker.until=unexpected_wait
    assert asyncio.run(worker.align_policy_step_launch_window(
        deadline_ns=2_000_000_000,zero_witness=witness)) is witness


def test_r08_forced_zero_tick_is_once_in_early_post_cutoff_window():
    from mecanum_nav_rl.runtime_simulation.b23_runner import (
        policy_bind_forced_safe_stop_tick_window,
    )

    target_cutoff = 3_500_000_000
    window = (90_000_000, 99_000_000)
    assert policy_bind_forced_safe_stop_tick_window(
        3_510_000_000, target_cutoff, 100_000_000,
        window_ns=window) == 35
    assert policy_bind_forced_safe_stop_tick_window(
        3_510_000_000, target_cutoff, 100_000_000,
        window_ns=window, already_ticked_window=35) is None
    assert policy_bind_forced_safe_stop_tick_window(
        target_cutoff, target_cutoff, 100_000_000,
        window_ns=window) is None
    assert policy_bind_forced_safe_stop_tick_window(
        3_530_000_000, target_cutoff, 100_000_000,
        window_ns=window) is None


def test_r08_forced_tick_compensates_safety_clock_lead_without_changing_acceptance():
    from mecanum_nav_rl.runtime_simulation.b23_runner import (
        R08_POLICY_BIND_WINDOW_NS, policy_bind_forced_tick_schedule_window,
    )

    assert R08_POLICY_BIND_WINDOW_NS == (25_000_000, 35_000_000)
    assert policy_bind_forced_tick_schedule_window(
        R08_POLICY_BIND_WINDOW_NS, 20_000_000, 100_000_000) == (
            45_000_000, 55_000_000)
    assert policy_bind_forced_tick_schedule_window(
        R08_POLICY_BIND_WINDOW_NS, 0, 100_000_000) == R08_POLICY_BIND_WINDOW_NS
    with pytest.raises(ValueError, match='clock-phase inputs'):
        policy_bind_forced_tick_schedule_window(
            R08_POLICY_BIND_WINDOW_NS, 70_000_000, 100_000_000)


def test_r08_alignment_realignment_preserves_forced_safe_stop_tick_window():
    import inspect
    import re
    from mecanum_nav_rl.runtime_simulation.b23_runner import TrainingWorkerIO

    source = inspect.getsource(TrainingWorkerIO.align_policy_step_launch_window)
    starts = [match.start() for match in re.finditer(
        'return await self.align_policy_step_launch_window\\(', source)]
    assert len(starts) == 3
    for call_start in starts:
        call_end = source.index('after_native_ingress=after_native_ingress)', call_start)
        retry_call = source[call_start:call_end]
        assert 'force_safe_stop_tick_window_ns=force_safe_stop_tick_window_ns' in retry_call


def test_r08_reuses_exact_applied_zero_without_refreshing_watchdog():
    from mecanum_nav_rl.core.issued_command_cutoff import (
        IssuedCommandReceiptView, ReceiptSource,
    )
    from mecanum_nav_rl.core.lifecycle_types import EpisodeLifecycleIdentity
    from mecanum_nav_rl_interfaces.msg import CommandEnvelope
    from mecanum_nav_rl.runtime_simulation.local_training_ingress import lifecycle_identity

    worker=object.__new__(TrainingWorkerIO)
    life=EpisodeLifecycleIdentity(1,2,3)
    receipt=IssuedCommandReceiptView(5_020_000_000,77,2,ReceiptSource.SAFE_STOP,
        88,2,0,'',life,'session','a'*64,(0.,0.,0.),95,'base_link',True)
    state=NS(fault_flags=0,paused=False,local_zero_override=False,
        applied_receipt_valid=True,applied_final_publisher_instance_id=77,
        applied_final_publish_sequence=2,backend_instance_id=99,
        session_id='session',config_hash='a'*64,episode_generation=1,
        reset_epoch=2,runtime_generation=3)
    worker.safety=NS(local_training=NS(set_stream_enabled=lambda enabled:
        setattr(worker.safety.local_training,'stream_enabled',enabled),stream_enabled=True))
    worker.descriptor={'run_id':'B23_TEST','session_id':'session','config_hash':'a'*64,
        'backend_instance_id':99}
    worker.ingress=NS(lifecycle=life,backend_state=state,backend_received_ns=95,
        receipt_for_publication_sequence=lambda sequence:receipt if sequence==2 else None,
        application_for_receipt=lambda _receipt:{'state':state,'received_ns':90})
    publication=NS(final_publisher_instance_id=77,final_publish_sequence=2,
        source=CommandEnvelope.SOURCE_SAFE_STOP,
        final_command=NS(linear=NS(x=0.,y=0.),angular=NS(z=0.)))
    worker.final=NS(publisher_instance_id=77,
        publication_for_source_sequence=lambda **_kwargs:publication)
    worker._native_safe_stop_ingress={('77','2','2','5020000000'):
        {'fields':{'receive_ns':'80'}}}
    worker.read_native_input_watermark=lambda:pytest.fail(
        'reuse must consume the exact native ingress witness already joined for this receipt')
    worker.now=lambda:100
    events=[]; worker.emit=lambda name,facts:events.append((name,facts))

    result=worker.reuse_exact_zero_before_pending_bind(
        zero_witness={'receipt':receipt,'state':state,'received_ns':90})
    assert result['receipt'] is receipt
    assert worker.safety.local_training.stream_enabled is False
    assert events[-1][0]=='POLICY_STEP_BIND_ZERO_WITNESS_REUSED_BEFORE_OP_BIND'
    assert events[-1][1]['native_age_ns']==20
    assert events[-1][1]['application_age_ns']==10
    worker.safety.local_training.stream_enabled=True
    result=worker.reuse_exact_zero_before_pending_bind(
        zero_witness={'receipt':receipt,'state':state,'received_ns':90},
        stop_stream=False,event_name='R08_LATEST_EXACT_ZERO_APPLICATION_REUSED_DURING_BIND')
    assert result['receipt'] is receipt
    assert worker.safety.local_training.stream_enabled is True
    assert events[-1][0]=='R08_LATEST_EXACT_ZERO_APPLICATION_REUSED_DURING_BIND'
    worker._native_safe_stop_ingress={}
    with pytest.raises(RuntimeError, match='lacks prevalidated native ingress evidence'):
        worker.reuse_exact_zero_before_pending_bind(
            zero_witness={'receipt':receipt,'state':state,'received_ns':90},
            stop_stream=False)


def test_r08_rejects_local_zero_override_and_records_current_state_snapshot():
    from mecanum_nav_rl.core.lifecycle_types import EpisodeLifecycleIdentity
    from mecanum_nav_rl.runtime_simulation.b23_runner import TrainingWorkerIO

    worker=object.__new__(TrainingWorkerIO)
    life=EpisodeLifecycleIdentity(1,2,3)
    state=NS(fault_flags=0,paused=False,local_zero_override=True,
        applied_receipt_valid=False,applied_final_publisher_instance_id=0,
        applied_final_publish_sequence=0,applied_physics_iteration=41,
        backend_instance_id=99,session_id='session',config_hash='a'*64,
        episode_generation=1,reset_epoch=2,runtime_generation=3,status_sequence=17)
    worker.safety=NS(local_training=NS(set_stream_enabled=lambda enabled:
        setattr(worker.safety.local_training,'stream_enabled',enabled),stream_enabled=True))
    worker.descriptor={'run_id':'B23_TEST','session_id':'session','config_hash':'a'*64,
        'backend_instance_id':99}
    worker.ingress=NS(lifecycle=life,backend_state=state,backend_received_ns=95)
    worker.now=lambda:100
    events=[]; worker.emit=lambda name,facts:events.append((name,facts))

    with pytest.raises(RuntimeError,match='latest backend state is not a fresh healthy zero'):
        worker.reuse_exact_zero_before_pending_bind(zero_witness={'receipt':object()})
    assert worker.safety.local_training.stream_enabled is False
    assert events==[('R08_PENDING_BIND_ZERO_STATE_REJECTED', {
        'state_present':True,'fault_flags':0,'paused':False,'local_zero_override':True,
        'session_matches':True,'config_matches':True,'backend_matches':True,
        'state_lifecycle':(1,2,3),'expected_lifecycle':(1,2,3),
        'applied_receipt_valid':False,'applied_publisher_instance_id':0,
        'applied_publish_sequence':0,'status_sequence':17,'physics_iteration':41,
        'backend_received_ns':95,'steady_ns':100,'backend_age_ns':5})]


def test_r08_waits_for_selected_safe_stop_application_after_reset_override_status():
    from builtin_interfaces.msg import Time
    from mecanum_nav_rl.core.issued_command_cutoff import (
        IssuedCommandReceiptView, ReceiptSource,
    )
    from mecanum_nav_rl.core.lifecycle_types import EpisodeLifecycleIdentity
    from mecanum_nav_rl_interfaces.msg import CommandEnvelope
    from mecanum_nav_rl.runtime_simulation.b23_runner import TrainingWorkerIO

    worker=object.__new__(TrainingWorkerIO)
    life=EpisodeLifecycleIdentity(1,2,3)
    receipt=IssuedCommandReceiptView(5_020_000_000,77,2,ReceiptSource.SAFE_STOP,
        88,2,0,'',life,'session','a'*64,(0.,0.,0.),95,'base_link',True)
    override=NS(fault_flags=0,paused=False,local_zero_override=True,
        applied_receipt_valid=False,applied_final_publisher_instance_id=0,
        applied_final_publish_sequence=0,applied_physics_iteration=0,
        applied_sim_stamp=Time(),backend_instance_id=99,session_id='session',
        config_hash='a'*64,episode_generation=1,reset_epoch=2,runtime_generation=3)
    applied=NS(fault_flags=0,paused=False,local_zero_override=False,
        applied_receipt_valid=True,applied_final_publisher_instance_id=77,
        applied_final_publish_sequence=2,applied_physics_iteration=12,
        applied_sim_stamp=Time(sec=5,nanosec=20),status_sequence=17,
        backend_instance_id=99,
        session_id='session',config_hash='a'*64,episode_generation=1,
        reset_epoch=2,runtime_generation=3)
    current=NS(fault_flags=0,paused=False,local_zero_override=False,
        applied_receipt_valid=True,applied_final_publisher_instance_id=77,
        applied_final_publish_sequence=3,applied_physics_iteration=13,
        applied_sim_stamp=Time(sec=5,nanosec=30),backend_instance_id=99,
        session_id='session',config_hash='a'*64,episode_generation=1,
        reset_epoch=2,runtime_generation=3)
    current_receipt=IssuedCommandReceiptView(5_030_000_000,77,3,ReceiptSource.SAFE_STOP,
        88,3,0,'',life,'session','a'*64,(0.,0.,0.),96,'base_link',True)
    publication=NS(source=CommandEnvelope.SOURCE_SAFE_STOP,source_instance_id=88,
        final_publisher_instance_id=77,final_publish_sequence=2,sequence=2,
        episode_generation=1,reset_epoch=2,runtime_generation=3,
        final_command=NS(linear=NS(x=0.,y=0.,z=0.),angular=NS(x=0.,y=0.,z=0.)))
    worker.final=NS(publisher_instance_id=77,
        publication_for_source_sequence=lambda **_kwargs:publication)
    worker.descriptor={'session_id':'session','config_hash':'a'*64,'backend_instance_id':99}
    worker.ingress=NS(lifecycle=life,backend_state=override,backend_received_ns=95,
        application=None,
        application_for_receipt=lambda _receipt:worker.ingress.application,
        receipt_for_publication_sequence=lambda sequence:current_receipt if sequence==3 else None)
    worker.native_safe_stop_ingress_for_receipt=lambda _receipt:{'fields':{'receive_ns':'90'}}
    worker.now=lambda:100
    events=[];worker.emit=lambda name,facts:events.append((name,facts))

    async def wait_until(predicate, *, deadline_ns, phase, poll_interval_s):
        assert deadline_ns==1_000 and 'exact native application' in phase
        assert poll_interval_s==0.0005
        assert predicate() is None  # the reset override is not an application fact
        worker.ingress.backend_state=current
        worker.ingress.application={'state':applied,'received_ns':109}
        worker.now=lambda:110
        return predicate()
    worker.until=wait_until

    witness=asyncio.run(worker.await_exact_r08_zero_application(receipt,deadline_ns=1_000))
    assert witness['receipt'] is receipt
    assert witness['state'] is applied
    assert witness['native_age_ns']==20
    assert witness['age_ns']==15
    assert events[-1][0]=='R08_SELECTED_SAFE_STOP_APPLICATION_OBSERVED'


def test_r08_accepts_exact_safe_stop_application_with_later_inhibited_zero_status():
    from builtin_interfaces.msg import Time
    from mecanum_nav_rl.core.issued_command_cutoff import (
        IssuedCommandReceiptView, ReceiptSource,
    )
    from mecanum_nav_rl.core.lifecycle_types import EpisodeLifecycleIdentity
    from mecanum_nav_rl_interfaces.msg import CommandEnvelope
    from mecanum_nav_rl.runtime_simulation.b23_runner import TrainingWorkerIO

    worker=object.__new__(TrainingWorkerIO)
    life=EpisodeLifecycleIdentity(1,2,3)
    receipt=IssuedCommandReceiptView(5_020_000_000,77,2,ReceiptSource.SAFE_STOP,
        88,2,0,'',life,'session','a'*64,(0.,0.,0.),95,'base_link',True)
    applied=NS(fault_flags=0,paused=False,local_zero_override=False,
        applied_receipt_valid=True,applied_final_publisher_instance_id=77,
        applied_final_publish_sequence=2,applied_physics_iteration=12,
        applied_sim_stamp=Time(sec=5,nanosec=20),status_sequence=17,
        backend_instance_id=99,
        session_id='session',config_hash='a'*64,episode_generation=1,
        reset_epoch=2,runtime_generation=3)
    override=NS(fault_flags=0,paused=False,local_zero_override=True,
        actuator_inhibited=True,applied_receipt_valid=False,
        applied_final_publisher_instance_id=0,applied_final_publish_sequence=0,
        applied_physics_iteration=13,backend_instance_id=99,session_id='session',
        config_hash='a'*64,episode_generation=1,reset_epoch=2,runtime_generation=3)
    publication=NS(source=CommandEnvelope.SOURCE_SAFE_STOP,source_instance_id=88,
        final_publisher_instance_id=77,final_publish_sequence=2,sequence=2,
        episode_generation=1,reset_epoch=2,runtime_generation=3,
        final_command=NS(linear=NS(x=0.,y=0.,z=0.),angular=NS(x=0.,y=0.,z=0.)))
    worker.final=NS(publisher_instance_id=77,
        publication_for_source_sequence=lambda **_kwargs:publication)
    worker.descriptor={'session_id':'session','config_hash':'a'*64,
        'backend_instance_id':99}
    worker.ingress=NS(lifecycle=life,backend_state=override,backend_received_ns=95,
        application_for_receipt=lambda _receipt:{'state':applied,'received_ns':98},
        receipt_for_publication_sequence=lambda _sequence:None)
    stream={'enabled':True}
    worker.safety=NS(local_training=NS(set_stream_enabled=lambda enabled:
        stream.update(enabled=enabled)))
    worker.native_safe_stop_ingress_for_receipt=lambda _receipt:{
        'fields':{'receive_ns':'90'}}
    worker.now=lambda:100
    events=[];worker.emit=lambda name,facts:events.append((name,facts))
    async def observe(predicate, *, deadline_ns, phase, poll_interval_s):
        worker.ingress.r08_selected_application_callback(applied)
        value=predicate()
        assert value is not None
        return value
    worker.until=observe

    witness=asyncio.run(worker.await_exact_r08_zero_application(
        receipt,deadline_ns=1_000))
    assert worker.ingress.r08_selected_application_callback is None
    assert witness['state'] is applied
    assert stream['enabled'] is False
    assert [name for name,_facts in events] == [
        'R08_ZERO_STREAM_CLOSED_AT_EXACT_APPLICATION',
        'R08_SELECTED_SAFE_STOP_APPLICATION_OBSERVED',
    ]


def test_r08_late_exact_application_keeps_zero_stream_open_for_realign():
    from builtin_interfaces.msg import Time
    from mecanum_nav_rl.core.issued_command_cutoff import (
        IssuedCommandReceiptView, ReceiptSource,
    )
    from mecanum_nav_rl.core.lifecycle_types import EpisodeLifecycleIdentity
    from mecanum_nav_rl_interfaces.msg import CommandEnvelope
    from mecanum_nav_rl.runtime_simulation.b23_runner import TrainingWorkerIO

    worker=object.__new__(TrainingWorkerIO)
    life=EpisodeLifecycleIdentity(1,2,3)
    receipt=IssuedCommandReceiptView(5_020_000_000,77,2,ReceiptSource.SAFE_STOP,
        88,2,0,'',life,'session','a'*64,(0.,0.,0.),95_000_000,'base_link',True)
    applied=NS(fault_flags=0,paused=False,local_zero_override=False,
        applied_receipt_valid=True,applied_final_publisher_instance_id=77,
        applied_final_publish_sequence=2,applied_physics_iteration=12,
        applied_sim_stamp=Time(sec=5,nanosec=20),status_sequence=17,
        backend_instance_id=99,session_id='session',config_hash='a'*64,
        episode_generation=1,reset_epoch=2,runtime_generation=3)
    current=NS(fault_flags=0,paused=False,local_zero_override=False,
        applied_receipt_valid=True,applied_final_publisher_instance_id=77,
        applied_final_publish_sequence=2,applied_physics_iteration=12,
        applied_sim_stamp=Time(sec=5,nanosec=20),status_sequence=17,
        backend_instance_id=99,session_id='session',config_hash='a'*64,
        episode_generation=1,reset_epoch=2,runtime_generation=3)
    publication=NS(source=CommandEnvelope.SOURCE_SAFE_STOP,source_instance_id=88,
        final_publisher_instance_id=77,final_publish_sequence=2,sequence=2,
        episode_generation=1,reset_epoch=2,runtime_generation=3,
        final_command=NS(linear=NS(x=0.,y=0.,z=0.),angular=NS(x=0.,y=0.,z=0.)))
    worker.final=NS(publisher_instance_id=77,
        publication_for_source_sequence=lambda **_kwargs:publication)
    worker.descriptor={'session_id':'session','config_hash':'a'*64,
        'backend_instance_id':99}
    worker.ingress=NS(lifecycle=life,backend_state=current,backend_received_ns=180_000_000,
        application={'state':applied,'received_ns':170_000_000},
        application_for_receipt=lambda _receipt:worker.ingress.application,
        receipt_for_publication_sequence=lambda _sequence:receipt)
    stream={'enabled':True}
    worker.safety=NS(local_training=NS(set_stream_enabled=lambda enabled:
        stream.update(enabled=enabled)))
    worker.native_safe_stop_ingress_for_receipt=lambda _receipt:{
        'fields':{'receive_ns':'90_000_000'}}
    worker.now=lambda:180_000_000
    events=[];worker.emit=lambda name,facts:events.append((name,facts))
    async def observe(predicate, **_kwargs):
        worker.ingress.r08_selected_application_callback(applied)
        assert stream['enabled'] is True
        return predicate()
    worker.until=observe

    witness=asyncio.run(worker.await_exact_r08_zero_application(
        receipt,deadline_ns=1_000_000_000))
    assert witness['retry_alignment'] is True
    assert witness['native_age_ns']==90_000_000
    assert stream['enabled'] is True
    assert [name for name,_facts in events] == [
        'R08_SELECTED_SAFE_STOP_APPLICATION_REQUIRES_REALIGNMENT']


def test_local_training_ingress_dispatches_r08_application_hook_after_state_callback():
    from mecanum_nav_rl.runtime_simulation.local_training_ingress import LocalTrainingIngress

    ingress=object.__new__(LocalTrainingIngress)
    events=[]
    ingress.now=lambda:10
    ingress.emit=lambda name,facts:events.append((name,facts))
    ingress._on_backend=lambda _msg,pair_evidence,_deferred_events,**_kwargs: (
        events.append(('backend_state_updated',{})), 'processed')[1]
    ingress.r08_selected_application_callback=lambda _msg:events.append(
        ('selected_application_callback',{}))

    result=ingress.on_backend(object())
    assert result=='processed'
    assert [name for name,_facts in events] == [
        'backend_state_updated','selected_application_callback']


def test_r08_selected_receipt_freshness_expiry_returns_for_realignment():
    from mecanum_nav_rl.core.issued_command_cutoff import (
        IssuedCommandReceiptView, ReceiptSource,
    )
    from mecanum_nav_rl.core.lifecycle_types import EpisodeLifecycleIdentity
    from mecanum_nav_rl_interfaces.msg import CommandEnvelope
    from mecanum_nav_rl.runtime_simulation.b23_runner import TrainingWorkerIO

    worker=object.__new__(TrainingWorkerIO)
    life=EpisodeLifecycleIdentity(1,2,3)
    receipt=IssuedCommandReceiptView(5_020_000_000,77,2,ReceiptSource.SAFE_STOP,
        88,2,0,'',life,'session','a'*64,(0.,0.,0.),95_000_000,'base_link',True)
    publication=NS(source=CommandEnvelope.SOURCE_SAFE_STOP,source_instance_id=88,
        final_publisher_instance_id=77,final_publish_sequence=2,sequence=2,
        episode_generation=1,reset_epoch=2,runtime_generation=3,
        final_command=NS(linear=NS(x=0.,y=0.,z=0.),angular=NS(x=0.,y=0.,z=0.)))
    worker.final=NS(publisher_instance_id=77,
        publication_for_source_sequence=lambda **_kwargs:publication)
    worker.descriptor={'session_id':'session','config_hash':'a'*64,
        'backend_instance_id':99}
    worker.ingress=NS(lifecycle=life,backend_state=None,
        application_for_receipt=lambda _receipt:pytest.fail('stale receipt must expire before join'))
    worker.native_safe_stop_ingress_for_receipt=lambda _receipt:{
        'fields':{'receive_ns':'90000000'}}
    worker.now=lambda:200_000_000
    events=[];worker.emit=lambda name,facts:events.append((name,facts))
    async def observe(predicate, **_kwargs):
        return predicate()
    worker.until=observe

    result=asyncio.run(worker.await_exact_r08_zero_application(
        receipt,deadline_ns=1_000))
    assert result['freshness_expired'] is True
    assert result['native_age_ns']==110_000_000
    assert events[-1][0]=='R08_SELECTED_SAFE_STOP_APPLICATION_EXPIRED_BEFORE_JOIN'
    assert events[-1][1]['last_observation']['rejection'] == (
        'selected_safe_stop_freshness_expired_before_exact_application_join')
    assert events[-1][1]['last_observation']['freshness_deadline_ns'] == 190_000_000
    assert worker.ingress.r08_selected_application_callback is None


def test_r08_reuses_exact_witness_when_latest_status_is_inhibited_zero():
    from mecanum_nav_rl.core.issued_command_cutoff import (
        IssuedCommandReceiptView, ReceiptSource,
    )
    from mecanum_nav_rl.core.lifecycle_types import EpisodeLifecycleIdentity
    from mecanum_nav_rl_interfaces.msg import CommandEnvelope
    from mecanum_nav_rl.runtime_simulation.local_training_ingress import lifecycle_identity

    worker=object.__new__(TrainingWorkerIO)
    life=EpisodeLifecycleIdentity(1,2,3)
    receipt=IssuedCommandReceiptView(5_020_000_000,77,2,ReceiptSource.SAFE_STOP,
        88,2,0,'',life,'session','a'*64,(0.,0.,0.),95,'base_link',True)
    applied=NS(fault_flags=0,paused=False,local_zero_override=False,
        applied_receipt_valid=True,applied_final_publisher_instance_id=77,
        applied_final_publish_sequence=2,backend_instance_id=99,
        session_id='session',config_hash='a'*64,episode_generation=1,
        reset_epoch=2,runtime_generation=3)
    override=NS(fault_flags=0,paused=False,local_zero_override=True,
        actuator_inhibited=True,applied_receipt_valid=False,
        applied_final_publisher_instance_id=0,applied_final_publish_sequence=0,
        backend_instance_id=99,session_id='session',config_hash='a'*64,
        episode_generation=1,reset_epoch=2,runtime_generation=3,status_sequence=17)
    worker.safety=NS(local_training=NS(set_stream_enabled=lambda enabled:
        setattr(worker.safety.local_training,'stream_enabled',enabled),stream_enabled=True))
    worker.descriptor={'session_id':'session','config_hash':'a'*64,
        'backend_instance_id':99}
    worker.ingress=NS(lifecycle=life,backend_state=override,backend_received_ns=95,
        application_for_receipt=lambda _receipt:{'state':applied,'received_ns':90})
    publication=NS(final_publisher_instance_id=77,final_publish_sequence=2,
        source=CommandEnvelope.SOURCE_SAFE_STOP,
        final_command=NS(linear=NS(x=0.,y=0.),angular=NS(z=0.)))
    worker.final=NS(publisher_instance_id=77,
        publication_for_source_sequence=lambda **_kwargs:publication)
    worker._native_safe_stop_ingress={('77','2','2','5020000000'):
        {'fields':{'receive_ns':'80'}}}
    worker.read_native_input_watermark=lambda:None
    worker.now=lambda:100
    worker.emit=lambda *_args:None

    result=worker.reuse_exact_zero_before_pending_bind(
        zero_witness={'receipt':receipt,'state':applied,'received_ns':90})
    assert result['receipt'] is receipt
    assert result['state'] is applied
    assert worker.safety.local_training.stream_enabled is False


def test_policy_bind_selects_safe_stop_before_required_application_window(tmp_path):
    """Select receipt early enough that its exact application remains in the bind window."""
    from mecanum_nav_rl.core.issued_command_cutoff import (
        IssuedCommandReceiptView, ReceiptSource,
    )
    from mecanum_nav_rl.core.lifecycle_types import EpisodeLifecycleIdentity
    from mecanum_nav_rl_interfaces.msg import FinalIssuedCommandReceipt
    from mecanum_nav_rl.runtime_simulation.local_training_ingress import lifecycle_identity

    worker=object.__new__(TrainingWorkerIO)
    clock={'ros_ns':4_950_000_000,'steady_ns':500}
    life=EpisodeLifecycleIdentity(1,2,3)
    identity=lifecycle_identity(life)
    def receipt(sequence,stamp):
        return IssuedCommandReceiptView(stamp,77,sequence,ReceiptSource.SAFE_STOP,
            88,sequence,0,'',life,'session','a'*64,(0.,0.,0.),sequence,'base_link',True)
    old,selected=receipt(1,4_940_000_000),receipt(2,5_020_000_000)
    applied_receipt=receipt(3,5_025_000_000)
    state=NS(fault_flags=0,paused=False,local_zero_override=False,
        applied_receipt_valid=True,applied_final_publisher_instance_id=77,
        applied_final_publish_sequence=2,backend_instance_id=99,
        session_id='session',config_hash='a'*64,episode_generation=1,
        reset_epoch=2,runtime_generation=3,applied_physics_iteration=503,
        physics_iteration=503,applied_sim_stamp=NS(sec=5,nanosec=30_000_000),
        header=NS(stamp=NS(sec=5,nanosec=30_000_000)))
    applied_state=NS(fault_flags=0,paused=False,local_zero_override=False,
        applied_receipt_valid=True,applied_final_publisher_instance_id=77,
        applied_final_publish_sequence=3,backend_instance_id=99,
        session_id='session',config_hash='a'*64,episode_generation=1,
        reset_epoch=2,runtime_generation=3,applied_physics_iteration=504,
        physics_iteration=504,applied_sim_stamp=NS(sec=5,nanosec=40_000_000),
        header=NS(stamp=NS(sec=5,nanosec=40_000_000)))
    publication=NS(final_publisher_instance_id=77,final_publish_sequence=2,
        source=FinalIssuedCommandReceipt.SOURCE_SAFE_STOP,
        final_command=NS(linear=NS(x=0.,y=0.),angular=NS(z=0.)))
    ingress=NS(receipts=[old],backend_state=state,lifecycle=life,
        application_for_receipt=lambda view:({'state':state,'received_ns':600}
            if view.final_publish_sequence==2 else None),
        receipt_for_publication_sequence=lambda seq:selected if seq==2 else None)
    worker.ingress=ingress
    worker.final=NS(publisher_instance_id=77,
        publication_for_source_sequence=lambda *,source,sequence:publication
            if source==FinalIssuedCommandReceipt.SOURCE_SAFE_STOP and sequence==2 else None)
    native_path=tmp_path/'native-events.jsonl'
    worker.descriptor={'run_id':'B23_TEST','session_id':'session','config_hash':'a'*64,
        'backend_instance_id':99,'native_events_path':str(native_path),
        'server_leader_pid':777,'invocation_id':'inv-1'}
    worker._native_offset=0; worker._native_partial=b''
    worker._native_input_watermark=0; worker._native_safe_stop_ingress={}
    worker.safety=NS(local_training=NS(scan_period_ns=100_000_000))
    worker.ros_now=lambda:clock['ros_ns']; worker.now=lambda:clock['steady_ns']
    events=[]; worker.emit=lambda name,facts:events.append((name,facts))
    waits=[]

    async def until(predicate,*,deadline_ns,phase,poll_interval_s=0.002):
        waits.append(phase)
        if phase=='post-cutoff native SAFE_STOP ingress with POLICY bind window':
            clock.update(ros_ns=5_030_000_000,steady_ns=550)
            ingress.receipts.append(selected)
            row={'kind':'B23_SAFE_STOP_RECEIPT_INGRESS','run_id':'B23_TEST',
                'server_leader_pid':777,
                'invocation_id':'inv-1','fields':{'publisher':'77','key':'2',
                'source_sequence':'2','stamp_ns':'5020000000','receive_ns':'550'}}
            native_path.write_text(json.dumps(row)+'\n')
            value=predicate()
            assert value is not None, events[-1] if events else None
            return value
        assert phase=='exact post-cutoff SAFE_STOP application in POLICY bind window'
        # Safety tick scheduling puts the receipt 20 ms into the scan interval.
        # Native callback handling observes it at 70 ms remaining: receipt
        # selection keeps its stricter window while bind uses its own window.
        worker.native_safe_stop_ingress_for_receipt = lambda _receipt: pytest.fail(
            'the selected exact native record must not be reparsed during application wait')
        clock.update(ros_ns=5_030_000_000,steady_ns=600)
        value=predicate()
        # The bind is already in flight while its application callback
        # completes across the next scan scheduling edge.
        clock['ros_ns']=5_070_000_000
        return value

    async def after_native_ingress(candidate):
        assert candidate['receipt'] is selected
        applied_zero={'receipt':applied_receipt,'state':applied_state,
            'application':{'state':applied_state,'received_ns':600},
            'received_ns':600,'native_receive_ns':560}
        # The final closed output can advance beyond the selected ingress. Its
        # exact healthy application is the fresher pre-bind witness. OP_BIND
        # then deliberately moves the backend to its inhibited local-zero state.
        ingress.backend_state=NS(fault_flags=0,paused=False,local_zero_override=True,
            applied_receipt_valid=False,applied_final_publisher_instance_id=0,
            applied_final_publish_sequence=0,backend_instance_id=99,
            session_id='session',config_hash='a'*64,
            episode_generation=1,reset_epoch=2,runtime_generation=3)
        return {'selected_receipt':selected,'applied_zero_witness':applied_zero}

    worker.until=until
    result=asyncio.run(worker.align_policy_step_launch_window(
        deadline_ns=2_000_000_000,zero_witness={'receipt':old,'state':state,
            'received_ns':450},launch_window_ns=(70_000_000,99_000_000),
        receipt_window_ns=(80_000_000,99_000_000),force_alignment=True,
        after_native_ingress=after_native_ingress))
    assert result['receipt'] is applied_receipt
    assert result['selected_receipt'] is selected
    assert result['state'] is applied_state
    assert result['received_ns']==600
    assert waits==[
        'post-cutoff native SAFE_STOP ingress with POLICY bind window',
        'exact post-cutoff SAFE_STOP application in POLICY bind window']
    aligned_facts=next(f for name,f in events
        if name=='POLICY_STEP_BIND_WINDOW_ALIGNED_AFTER_SCAN_CUTOFF')
    assert aligned_facts['remaining_to_cutoff_ns']==70_000_000
    assert aligned_facts['receipt_selection_window_ns']==[80_000_000,99_000_000]
    assert aligned_facts['application_bind_window_ns']==[70_000_000,99_000_000]
    retained=next(f for name,f in events
        if name=='R08_PREBIND_ZERO_WITNESS_RETAINED_AFTER_PENDING_BIND_START')
    assert retained['selected_publish_sequence']==2
    assert retained['applied_zero_publish_sequence']==3
    assert retained['application_age_ns']==0
    assert result['receipt'] is applied_receipt
    late=next(f for name,f in events
        if name=='POLICY_STEP_BIND_WINDOW_LATE_AFTER_PENDING_BIND_STARTED')
    assert late['remaining_to_cutoff_ns']==30_000_000
    assert late['window_ns']==[70_000_000,99_000_000]


def test_policy_bind_realigns_after_exact_zero_application_is_observed_late(
        tmp_path):
    from mecanum_nav_rl.core.issued_command_cutoff import (
        IssuedCommandReceiptView, ReceiptSource,
    )
    from mecanum_nav_rl.core.lifecycle_types import EpisodeLifecycleIdentity
    from mecanum_nav_rl_interfaces.msg import FinalIssuedCommandReceipt

    worker=object.__new__(TrainingWorkerIO)
    clock={'ros_ns':3_420_000_000,'steady_ns':100}
    life=EpisodeLifecycleIdentity(1,2,3)
    def receipt(sequence,stamp):
        return IssuedCommandReceiptView(stamp,77,sequence,ReceiptSource.SAFE_STOP,
            88,sequence,0,'',life,'session','a'*64,(0.,0.,0.),sequence,'base_link',True)
    old,first,second=receipt(1,3_420_000_000),receipt(2,3_540_000_000),receipt(3,3_640_000_000)
    def state(sequence,stamp,iteration):
        return NS(fault_flags=0,paused=False,local_zero_override=False,
            applied_receipt_valid=True,applied_final_publisher_instance_id=77,
            applied_final_publish_sequence=sequence,backend_instance_id=99,
            session_id='session',config_hash='a'*64,episode_generation=1,
            reset_epoch=2,runtime_generation=3,applied_physics_iteration=iteration,
            applied_sim_stamp=NS(sec=stamp//1_000_000_000,
                nanosec=stamp%1_000_000_000),physics_iteration=iteration)
    first_state=state(2,3_550_000_000,355)
    second_state=state(3,3_650_000_000,365)
    applications={
        2:{'state':first_state,'received_ns':250},
        3:{'state':second_state,'received_ns':550},
    }
    publications={sequence:NS(final_publisher_instance_id=77,
        final_publish_sequence=sequence,source=FinalIssuedCommandReceipt.SOURCE_SAFE_STOP,
        final_command=NS(linear=NS(x=0.,y=0.),angular=NS(z=0.))) for sequence in (2,3)}
    ingress=NS(receipts=[old],backend_state=first_state,lifecycle=life,
        application_for_receipt=lambda view:applications.get(view.final_publish_sequence),
        receipt_for_publication_sequence=lambda sequence:{2:first,3:second}.get(sequence))
    worker.ingress=ingress
    worker.final=NS(publisher_instance_id=77,
        publication_for_source_sequence=lambda *,source,sequence:publications.get(sequence)
            if source==FinalIssuedCommandReceipt.SOURCE_SAFE_STOP else None)
    native_path=tmp_path/'native-events.jsonl'
    worker.descriptor={'run_id':'B23_TEST','session_id':'session','config_hash':'a'*64,
        'backend_instance_id':99,'native_events_path':str(native_path),
        'server_leader_pid':777,'invocation_id':'inv-1'}
    worker._native_offset=0; worker._native_partial=b''
    worker._native_input_watermark=0; worker._native_safe_stop_ingress={}
    worker.safety=NS(local_training=NS(scan_period_ns=100_000_000))
    worker.ros_now=lambda:clock['ros_ns']; worker.now=lambda:clock['steady_ns']
    events=[]; worker.emit=lambda name,facts:events.append((name,facts))
    waits=[]; deadline=2_000_000_000

    def write_native(view,receive_ns):
        row={'kind':'B23_SAFE_STOP_RECEIPT_INGRESS','run_id':'B23_TEST',
            'server_leader_pid':777,
            'invocation_id':'inv-1','fields':{'publisher':'77',
                'key':str(view.final_publish_sequence),
                'source_sequence':str(view.source_sequence),
                'stamp_ns':str(view.publish_stamp_ns),'receive_ns':str(receive_ns)}}
        with native_path.open('ab') as stream:
            stream.write((json.dumps(row)+'\n').encode())

    async def until(predicate,*,deadline_ns,phase,poll_interval_s=0.002):
        waits.append((deadline_ns,phase))
        assert deadline_ns==deadline
        if phase=='exact post-cutoff SAFE_STOP application in POLICY bind window':
            assert poll_interval_s==0.0005
        if phase=='post-cutoff native SAFE_STOP ingress with POLICY bind window':
            if len(waits)==1:
                clock.update(ros_ns=3_540_000_000,steady_ns=201)
                ingress.receipts.append(first); ingress.backend_state=first_state
                write_native(first,201)
            else:
                assert len(waits)==3
                clock.update(ros_ns=3_640_000_000,steady_ns=501)
                ingress.receipts.append(second); ingress.backend_state=second_state
                write_native(second,501)
            value=predicate()
            assert value is not None
            return value
        assert phase=='exact post-cutoff SAFE_STOP application in POLICY bind window'
        if len(waits)==2:
            # Exact receipt 2 was applied at 3.55 s, but the worker observes
            # the application at 3.57 s, outside the unchanged 40-60 ms band.
            clock.update(ros_ns=3_570_000_000,steady_ns=300)
            return predicate()
        assert len(waits)==4
        clock.update(ros_ns=3_650_000_000,steady_ns=600)
        return predicate()

    worker.until=until
    witness={'receipt':old,'state':state(1,3_420_000_000,342),'received_ns':90}
    result=asyncio.run(worker.align_policy_step_launch_window(
        deadline_ns=deadline,zero_witness=witness,
        launch_window_ns=(40_000_000, 60_000_000)))
    assert result['receipt'] is second
    assert result['state'] is second_state
    assert result['received_ns']==550
    assert [phase for _,phase in waits]==[
        'post-cutoff native SAFE_STOP ingress with POLICY bind window',
        'exact post-cutoff SAFE_STOP application in POLICY bind window',
        'post-cutoff native SAFE_STOP ingress with POLICY bind window',
        'exact post-cutoff SAFE_STOP application in POLICY bind window']
    assert all(bound==deadline for bound,_ in waits)
    assert [name for name,_ in events]==[
        'POLICY_STEP_BIND_WINDOW_ALIGNED_AFTER_SCAN_CUTOFF',
        'POLICY_STEP_BIND_WINDOW_APPLICATION_OBSERVED_LATE',
        'POLICY_STEP_BIND_WINDOW_ALIGNED_AFTER_SCAN_CUTOFF',
        'POLICY_STEP_BIND_WINDOW_ZERO_APPLIED']
    assert events[1][1]['remaining_to_cutoff_ns']==30_000_000
    assert events[1][1]['final_publish_sequence']==2
    assert events[3][1]['remaining_to_cutoff_ns']==50_000_000
    assert events[3][1]['final_publish_sequence']==3
    assert worker._native_safe_stop_ingress[('77','2','2','3540000000')]['fields']['receive_ns']=='201'
    assert worker._native_safe_stop_ingress[('77','3','3','3640000000')]['fields']['receive_ns']=='501'


@pytest.mark.parametrize('missing_first_application', [False, True])
def test_policy_bind_realigns_when_selected_native_zero_expires_freshness(
        tmp_path, missing_first_application):
    from mecanum_nav_rl.core.issued_command_cutoff import (
        IssuedCommandReceiptView, ReceiptSource,
    )
    from mecanum_nav_rl.core.lifecycle_types import EpisodeLifecycleIdentity
    from mecanum_nav_rl_interfaces.msg import FinalIssuedCommandReceipt

    worker=object.__new__(TrainingWorkerIO)
    clock={'ros_ns':3_420_000_000,'steady_ns':1_000_000_000}
    life=EpisodeLifecycleIdentity(1,2,3)
    from mecanum_nav_rl.runtime_simulation.local_training_ingress import lifecycle_identity
    identity=lifecycle_identity(life)
    def receipt(sequence,stamp):
        return IssuedCommandReceiptView(stamp,77,sequence,ReceiptSource.SAFE_STOP,
            88,sequence,0,'',life,'session','a'*64,(0.,0.,0.),sequence,'base_link',True)
    old,first,second=receipt(1,3_420_000_000),receipt(2,3_550_000_000),receipt(3,3_650_000_000)

    def state(sequence,stamp,iteration):
        return NS(fault_flags=0,paused=False,local_zero_override=False,
            applied_receipt_valid=True,applied_final_publisher_instance_id=77,
            applied_final_publish_sequence=sequence,backend_instance_id=99,
            session_id='session',config_hash='a'*64,episode_generation=1,
            reset_epoch=2,runtime_generation=3,applied_physics_iteration=iteration,
            applied_sim_stamp=NS(sec=stamp//1_000_000_000,
                nanosec=stamp%1_000_000_000),physics_iteration=iteration)
    first_state=state(2,3_560_000_000,356)
    second_state=state(3,3_660_000_000,366)
    applications={
        2:{'state':first_state,'received_ns':1_010_000_000},
        3:{'state':second_state,'received_ns':1_205_000_000},
    }
    if missing_first_application:
        del applications[2]
    publications={sequence:NS(final_publisher_instance_id=77,
        final_publish_sequence=sequence,source=FinalIssuedCommandReceipt.SOURCE_SAFE_STOP,
        final_command=NS(linear=NS(x=0.,y=0.),angular=NS(z=0.))) for sequence in (2,3)}
    ingress=NS(receipts=[old],backend_state=first_state,lifecycle=life,
        application_for_receipt=lambda view:applications.get(view.final_publish_sequence),
        receipt_for_publication_sequence=lambda sequence:{2:first,3:second}.get(sequence))
    worker.ingress=ingress
    worker.final=NS(publisher_instance_id=77,
        publication_for_source_sequence=lambda *,source,sequence:publications.get(sequence)
            if source==FinalIssuedCommandReceipt.SOURCE_SAFE_STOP else None)
    native_path=tmp_path/'native-events.jsonl'
    worker.descriptor={'run_id':'B23_TEST','session_id':'session','config_hash':'a'*64,
        'backend_instance_id':99,'native_events_path':str(native_path),
        'server_leader_pid':777,'invocation_id':'inv-1'}
    worker._native_offset=0; worker._native_partial=b''
    worker._native_input_watermark=0; worker._native_safe_stop_ingress={}
    worker.safety=NS(local_training=NS(scan_period_ns=100_000_000))
    worker.ros_now=lambda:clock['ros_ns']; worker.now=lambda:clock['steady_ns']
    events=[]; worker.emit=lambda name,facts:events.append((name,facts))
    waits=[]; deadline=2_000_000_000

    def write_native(view,receive_ns):
        row={'kind':'B23_SAFE_STOP_RECEIPT_INGRESS','run_id':'B23_TEST',
            'server_leader_pid':777,
            'invocation_id':'inv-1','fields':{'publisher':'77',
                'key':str(view.final_publish_sequence),
                'source_sequence':str(view.source_sequence),
                'stamp_ns':str(view.publish_stamp_ns),'receive_ns':str(receive_ns)}}
        with native_path.open('ab') as stream:
            stream.write((json.dumps(row)+'\n').encode())

    async def until(predicate,*,deadline_ns,phase,poll_interval_s=0.002):
        waits.append((deadline_ns,phase))
        assert deadline_ns==deadline
        if phase=='exact post-cutoff SAFE_STOP application in POLICY bind window':
            assert poll_interval_s==0.0005
        if phase=='post-cutoff native SAFE_STOP ingress with POLICY bind window':
            sequence=2 if len(waits)==1 else 3
            view=first if sequence==2 else second
            receive_ns=1_000_000_000 if sequence==2 else 1_200_000_000
            clock.update(ros_ns=view.publish_stamp_ns,steady_ns=receive_ns)
            ingress.receipts.append(view); ingress.backend_state=first_state if sequence==2 else second_state
            write_native(view,receive_ns)
            result=predicate()
            assert result is not None
            return result
        assert phase=='exact post-cutoff SAFE_STOP application in POLICY bind window'
        if len(waits)==2:
            # The first selected receipt's exact application arrives after its
            # native-ingress freshness window; it must not be accepted.
            clock['steady_ns']=1_101_000_001
            result=predicate()
            if result is None:
                raise TimeoutError('exact SAFE_STOP application did not arrive before fake wait deadline')
            return result
        assert len(waits)==4
        clock['steady_ns']=1_210_000_000
        result=predicate()
        if result is None:
            raise TimeoutError('fresh exact SAFE_STOP application was not observed')
        return result

    worker.until=until
    witness={'receipt':old,'state':state(1,3_420_000_000,342),
        'received_ns':999_000_000}
    result=asyncio.run(worker.align_policy_step_launch_window(
        deadline_ns=deadline,zero_witness=witness,
        launch_window_ns=(40_000_000, 60_000_000)))
    assert result['receipt'] is second
    assert result['state'] is second_state
    assert result['received_ns']==1_205_000_000
    assert [phase for _,phase in waits]==[
        'post-cutoff native SAFE_STOP ingress with POLICY bind window',
        'exact post-cutoff SAFE_STOP application in POLICY bind window',
        'post-cutoff native SAFE_STOP ingress with POLICY bind window',
        'exact post-cutoff SAFE_STOP application in POLICY bind window']
    assert all(bound==deadline for bound,_ in waits)
    assert [name for name,_ in events]==[
        'POLICY_STEP_BIND_WINDOW_ALIGNED_AFTER_SCAN_CUTOFF',
        'POLICY_STEP_BIND_WINDOW_ZERO_RECEIPT_FRESHNESS_EXPIRED',
        'POLICY_STEP_BIND_WINDOW_ALIGNED_AFTER_SCAN_CUTOFF',
        'POLICY_STEP_BIND_WINDOW_ZERO_APPLIED']
    assert events[1][1]['final_publish_sequence']==2
    assert events[1][1]['native_age_ns']>100_000_000
    assert events[3][1]['final_publish_sequence']==3
    assert result['native_age_ns']<=100_000_000
    assert worker._native_safe_stop_ingress[('77','2','2','3550000000')]['fields']['receive_ns']=='1000000000'
    assert worker._native_safe_stop_ingress[('77','3','3','3650000000')]['fields']['receive_ns']=='1200000000'


def test_prebind_zero_refresh_requires_new_identity_bound_native_application():
    from mecanum_nav_rl.core.issued_command_cutoff import IssuedCommandReceiptView, ReceiptSource
    from mecanum_nav_rl_interfaces.msg import CommandEnvelope
    value=object.__new__(TrainingWorkerIO)
    value.now=lambda:1_000_000_000
    life=NS(episode_generation=2, reset_epoch=3, runtime_generation=4)
    from mecanum_nav_rl.runtime_simulation.local_training_ingress import lifecycle_identity
    identity=lifecycle_identity(life)
    receipt=IssuedCommandReceiptView(publish_stamp_ns=900,
        final_publisher_instance_id=77, final_publish_sequence=101,
        source=ReceiptSource.SAFE_STOP, source_instance_id=88,
        source_sequence=12, step_index=0, transition_id='', lifecycle=identity,
        session_id='session-a', ingress_config_hash='a'*64,
        final_command=(0.0,0.0,0.0), received_steady_ns=990_000_000,
        frame_id='base_link', admission_valid=True)
    state=NS(session_id='session-a', config_hash='a'*64, backend_instance_id=99,
        episode_generation=2, reset_epoch=3, runtime_generation=4,
        fault_flags=0, paused=False, local_zero_override=False,
        applied_receipt_valid=True, applied_final_publisher_instance_id=77,
        applied_final_publish_sequence=101, applied_physics_iteration=12,
        applied_sim_stamp=NS(sec=0,nanosec=900), physics_iteration=12)
    publication=NS(final_publisher_instance_id=77, final_publish_sequence=101,
        source=CommandEnvelope.SOURCE_SAFE_STOP, sequence=12,
        final_command=NS(linear=NS(x=0.0,y=0.0,z=0.0),
            angular=NS(x=0.0,y=0.0,z=0.0)))
    value.safety=NS(local_training=NS(safe_stop_sequence=11))
    value.ingress=NS(lifecycle=life, safe_stop_source_id=88, receipts=[receipt],
        backend_state=state, application_for_receipt=lambda _receipt:{'state':state,'received_ns':990_000_000},
        receipt_for_publication_sequence=lambda seq:receipt if seq==101 else None)
    value.final=NS(publisher_instance_id=77,
        publication_for_source_sequence=lambda *,source,sequence:
            publication if source==CommandEnvelope.SOURCE_SAFE_STOP and sequence==12 else None)
    value.descriptor={'session_id':'session-a','config_hash':'a'*64,'backend_instance_id':99}
    value.native_safe_stop_ingress_for_receipt=lambda _receipt:{'fields':{'receive_ns':'995000000'}}
    events=[]
    value.emit=lambda name,facts:events.append((name,facts))
    async def until(predicate, *, deadline_ns, phase):
        assert phase=='new exact SAFE_STOP application before pending POLICY bind'
        result=predicate()
        assert result is not None
        return result
    value.until=until

    result=asyncio.run(value.refresh_zero_before_pending_bind(deadline_ns=2_000_000_000))
    assert result['receipt'] is receipt
    assert result['application']['state'] is state
    assert result['age_ns']==10_000_000
    assert events[-1][0]=='POLICY_STEP_BIND_ZERO_REFRESH_APPLIED'
    assert events[-1][1]['source_sequence']==12
    assert events[-1][1]['final_publish_sequence']==101
    # Once Safety has reached the old witness sequence, that already applied
    # receipt must not be reclassified as a watchdog refresh. A later exact
    # zero publication/application is required before the pending POLICY bind.
    # The local adapter snapshot can trail an already observed witness by one.
    value.safety.local_training.safe_stop_sequence=11
    fresh=IssuedCommandReceiptView(publish_stamp_ns=901,
        final_publisher_instance_id=77, final_publish_sequence=102,
        source=ReceiptSource.SAFE_STOP, source_instance_id=88,
        source_sequence=13, step_index=0, transition_id='', lifecycle=identity,
        session_id='session-a', ingress_config_hash='a'*64,
        final_command=(0.0,0.0,0.0), received_steady_ns=998_000_000,
        frame_id='base_link', admission_valid=True)
    fresh_state=NS(session_id='session-a', config_hash='a'*64, backend_instance_id=99,
        episode_generation=2, reset_epoch=3, runtime_generation=4,
        fault_flags=0, paused=False, local_zero_override=False,
        applied_receipt_valid=True, applied_final_publisher_instance_id=77,
        applied_final_publish_sequence=102, applied_physics_iteration=13,
        applied_sim_stamp=NS(sec=0,nanosec=901), physics_iteration=13)
    fresh_publication=NS(final_publisher_instance_id=77, final_publish_sequence=102,
        source=CommandEnvelope.SOURCE_SAFE_STOP, sequence=13,
        final_command=NS(linear=NS(x=0.0,y=0.0,z=0.0),
            angular=NS(x=0.0,y=0.0,z=0.0)))
    value.ingress.receipts=[receipt,fresh]
    value.ingress.backend_state=fresh_state
    value.ingress.application_for_receipt=lambda item: (
        {'state':fresh_state,'received_ns':998_000_000}
        if item is fresh else {'state':state,'received_ns':990_000_000})
    value.ingress.receipt_for_publication_sequence=lambda seq:{101:receipt,102:fresh}.get(seq)
    value.final.publication_for_source_sequence=lambda *,source,sequence: (
        {12:publication,13:fresh_publication}.get(sequence))
    value.native_safe_stop_ingress_for_receipt=lambda item:{'fields':{'receive_ns':
        '998000000' if item is fresh else '995000000'}}
    reused=asyncio.run(value.refresh_zero_before_pending_bind(
        deadline_ns=2_000_000_000,zero_witness=result))
    assert reused['receipt'] is fresh
    assert reused['state'] is fresh_state
    assert reused['age_ns']==2_000_000
    assert events[-2][0]=='POLICY_STEP_BIND_ZERO_WITNESS_NOT_REUSED'
    assert events[-2][1]['reason']=='fresh_native_safe_stop_application_required_before_pending_bind'
    assert events[-1][1]['baseline_safe_stop_sequence']==12
    assert 'reused_exact_scan_window_application' not in events[-1][1]


def test_prebind_zero_refresh_normalizes_exact_generated_receipt_to_ingress_view():
    from mecanum_nav_rl.core.issued_command_cutoff import IssuedCommandReceiptView, ReceiptSource
    from mecanum_nav_rl_interfaces.msg import CommandEnvelope, FinalIssuedCommandReceipt
    from mecanum_nav_rl.runtime_simulation.local_training_ingress import lifecycle_identity

    value=object.__new__(TrainingWorkerIO)
    value.now=lambda:1_000_000_000
    life=NS(episode_generation=2, reset_epoch=3, runtime_generation=4)
    identity=lifecycle_identity(life)
    retained=IssuedCommandReceiptView(publish_stamp_ns=900,
        final_publisher_instance_id=77, final_publish_sequence=102,
        source=ReceiptSource.SAFE_STOP, source_instance_id=88,
        source_sequence=13, step_index=0, transition_id='', lifecycle=identity,
        session_id='session-a', ingress_config_hash='a'*64,
        final_command=(0.0,0.0,0.0), received_steady_ns=990_000_000,
        frame_id='base_link', admission_valid=True)
    generated=FinalIssuedCommandReceipt()
    generated.header.frame_id='base_link'
    generated.header.stamp.sec=0
    generated.header.stamp.nanosec=900
    generated.episode_generation=2
    generated.reset_epoch=3
    generated.runtime_generation=4
    generated.step_index=0
    generated.transition_id=''
    generated.source=FinalIssuedCommandReceipt.SOURCE_SAFE_STOP
    generated.sequence=12
    generated.source_instance_id=88
    generated.final_publisher_instance_id=77
    generated.final_publish_sequence=101
    state=NS(session_id='session-a', config_hash='a'*64, backend_instance_id=99,
        episode_generation=2, reset_epoch=3, runtime_generation=4,
        fault_flags=0, paused=False, local_zero_override=False,
        applied_receipt_valid=True, applied_final_publisher_instance_id=77,
        applied_final_publish_sequence=102, applied_physics_iteration=12,
        applied_sim_stamp=NS(sec=0,nanosec=900))
    latest=NS(session_id='session-a', config_hash='a'*64, backend_instance_id=99,
        episode_generation=2, reset_epoch=3, runtime_generation=4,
        fault_flags=0, paused=False, local_zero_override=False,
        applied_receipt_valid=True, applied_final_publisher_instance_id=77,
        applied_final_publish_sequence=102, applied_physics_iteration=12,
        applied_sim_stamp=NS(sec=0,nanosec=900), physics_iteration=13)
    value.safety=NS(local_training=NS(safe_stop_sequence=11))
    value.ingress=NS(lifecycle=life, safe_stop_source_id=88, receipts=[retained],
        backend_state=latest,
        application_for_receipt=lambda _receipt:{'state':state,'received_ns':990_000_000},
        receipt_for_publication_sequence=lambda seq:retained if seq==102 else None)
    publication=NS(final_publisher_instance_id=77, final_publish_sequence=102,
        source=CommandEnvelope.SOURCE_SAFE_STOP, sequence=13,
        final_command=NS(linear=NS(x=0.0,y=0.0,z=0.0),
            angular=NS(x=0.0,y=0.0,z=0.0)))
    value.final=NS(publisher_instance_id=77,
        publication_for_source_sequence=lambda *,source,sequence:publication if sequence==13 else None)
    value.descriptor={'session_id':'session-a','config_hash':'a'*64,
        'backend_instance_id':99}
    value.native_safe_stop_ingress_for_receipt=lambda _receipt:{'fields':{'receive_ns':'1000000000'}}
    events=[]
    value.emit=lambda name,facts:events.append((name,facts))
    async def until(predicate, *, deadline_ns, phase):
        assert phase=='new exact SAFE_STOP application before pending POLICY bind'
        result=predicate()
        assert result is not None
        return result
    value.until=until

    result=asyncio.run(value.refresh_zero_before_pending_bind(deadline_ns=2_000_000_000,
        zero_witness={'receipt':generated,'state':state,'received_ns':990_000_000,
            'application':{'state':state,'received_ns':990_000_000}}))
    assert result['receipt'] is retained
    assert result['application']['state'] is state
    assert result['age_ns']==10_000_000
    assert events[-1][0]=='POLICY_STEP_BIND_ZERO_REFRESH_APPLIED'
    assert events[-1][1]['source_sequence']==13
    assert events[-1][1]['final_publish_sequence']==102
    assert events[-1][0]=='POLICY_STEP_BIND_ZERO_REFRESH_APPLIED'
    assert events[0][0]=='POLICY_STEP_BIND_ZERO_WITNESS_NOT_REUSED'
    assert 'reused_exact_scan_window_application' not in events[-1][1]

    newer_policy=IssuedCommandReceiptView(publish_stamp_ns=1_000,
        final_publisher_instance_id=77, final_publish_sequence=103,
        source=ReceiptSource.POLICY, source_instance_id=90,
        source_sequence=1, step_index=1, transition_id='step-1', lifecycle=identity,
        session_id='session-a', ingress_config_hash='a'*64,
        final_command=(0.1,0.0,0.0), received_steady_ns=995_000_000,
        frame_id='base_link', admission_valid=True)
    latest.applied_receipt_valid=True
    latest.applied_final_publisher_instance_id=77
    latest.applied_final_publish_sequence=103
    latest.applied_physics_iteration=14
    latest.applied_sim_stamp=NS(sec=0,nanosec=1_000)
    value.ingress.receipt_for_publication_sequence=lambda seq: {
        102:retained,103:newer_policy}.get(seq)
    with pytest.raises(RuntimeError,match='not a SAFE_STOP zero'):
        asyncio.run(value.refresh_zero_before_pending_bind(deadline_ns=2_000_000_000,
            zero_witness={'receipt':generated,'state':state,'received_ns':990_000_000,
                'application':{'state':state,'received_ns':990_000_000}}))


def test_prebind_zero_refresh_waits_when_safety_has_published_a_newer_zero():
    import asyncio
    from mecanum_nav_rl.core.issued_command_cutoff import IssuedCommandReceiptView, ReceiptSource
    from mecanum_nav_rl_interfaces.msg import CommandEnvelope
    from mecanum_nav_rl.runtime_simulation.b23_runner import TrainingWorkerIO
    from mecanum_nav_rl.runtime_simulation.local_training_ingress import lifecycle_identity

    value=object.__new__(TrainingWorkerIO)
    value.now=lambda:1_000_000_000
    life=NS(episode_generation=2,reset_epoch=3,runtime_generation=4)
    identity=lifecycle_identity(life)
    def receipt(publish_sequence, source_sequence, received_ns):
        return IssuedCommandReceiptView(publish_stamp_ns=900+publish_sequence,
            final_publisher_instance_id=77,final_publish_sequence=publish_sequence,
            source=ReceiptSource.SAFE_STOP,source_instance_id=88,
            source_sequence=source_sequence,step_index=0,transition_id='',lifecycle=identity,
            session_id='session-a',ingress_config_hash='a'*64,
            final_command=(0.0,0.0,0.0),received_steady_ns=received_ns,
            frame_id='base_link',admission_valid=True)
    old=receipt(101,12,990_000_000)
    fresh=receipt(102,14,995_000_000)
    old_state=NS(session_id='session-a',config_hash='a'*64,backend_instance_id=99,
        episode_generation=2,reset_epoch=3,runtime_generation=4,fault_flags=0,
        paused=False,local_zero_override=False,applied_receipt_valid=True,
        applied_final_publisher_instance_id=77,applied_final_publish_sequence=101,
        applied_physics_iteration=12,applied_sim_stamp=NS(sec=0,nanosec=1_001),
        physics_iteration=12)
    fresh_state=NS(session_id='session-a',config_hash='a'*64,backend_instance_id=99,
        episode_generation=2,reset_epoch=3,runtime_generation=4,fault_flags=0,
        paused=False,local_zero_override=False,applied_receipt_valid=True,
        applied_final_publisher_instance_id=77,applied_final_publish_sequence=102,
        applied_physics_iteration=13,applied_sim_stamp=NS(sec=0,nanosec=1_002),
        physics_iteration=13)
    publications={
        12:NS(final_publisher_instance_id=77,final_publish_sequence=101,
            source=CommandEnvelope.SOURCE_SAFE_STOP,sequence=12,
            final_command=NS(linear=NS(x=0.0,y=0.0,z=0.0),
                angular=NS(x=0.0,y=0.0,z=0.0))),
        14:NS(final_publisher_instance_id=77,final_publish_sequence=102,
            source=CommandEnvelope.SOURCE_SAFE_STOP,sequence=14,
            final_command=NS(linear=NS(x=0.0,y=0.0,z=0.0),
                angular=NS(x=0.0,y=0.0,z=0.0))),
    }
    applications={old:{'state':old_state,'received_ns':990_000_000},
        fresh:{'state':fresh_state,'received_ns':995_000_000}}
    value.safety=NS(local_training=NS(safe_stop_sequence=13))
    value.ingress=NS(lifecycle=life,safe_stop_source_id=88,receipts=[old,fresh],
        backend_state=old_state,application_for_receipt=lambda item:applications.get(item),
        receipt_for_publication_sequence=lambda sequence:{101:old,102:fresh}.get(sequence))
    value.final=NS(publisher_instance_id=77,
        publication_for_source_sequence=lambda *,source,sequence:publications.get(sequence))
    value.descriptor={'session_id':'session-a','config_hash':'a'*64,'backend_instance_id':99}
    value.descriptor.update({'native_events_path':'/unused/native-events.jsonl',
        'server_leader_pid':777,'invocation_id':'inv-1'})
    value.read_native_input_watermark=lambda:None
    value._native_safe_stop_ingress={
        ('77','101','12','1001'):{'fields':{'receive_ns':'880000000'}},
        ('77','102','14','1002'):{'fields':{'receive_ns':'995000000'}}}
    events=[]; waits=[]
    value.emit=lambda name,facts:events.append((name,facts))
    async def until(predicate, *, deadline_ns, phase):
        waits.append((deadline_ns,phase))
        assert phase=='new exact SAFE_STOP application before pending POLICY bind'
        value.ingress.backend_state=fresh_state
        result=predicate()
        assert result is not None
        return result
    value.until=until

    result=asyncio.run(value.refresh_zero_before_pending_bind(deadline_ns=2_000_000_000,
        zero_witness={'receipt':old,'state':old_state,'received_ns':990_000_000,
            'application':applications[old]}))

    assert len(waits)==1
    assert result['receipt'] is fresh
    assert result['state'] is fresh_state
    assert events[0][0]=='POLICY_STEP_BIND_ZERO_WITNESS_NOT_REUSED'
    assert events[0][1]['reason']=='fresh_native_safe_stop_application_required_before_pending_bind'
    assert events[0][1]['witness_source_sequence']==12
    assert events[-1][0]=='POLICY_STEP_BIND_ZERO_REFRESH_APPLIED'
    assert events[-1][1]['baseline_safe_stop_sequence']==13
    assert events[-1][1]['source_sequence']==14
    assert result['native_receive_ns']==995_000_000
    assert result['native_age_ns']==5_000_000


def test_prebind_zero_override_waits_for_new_exact_safe_stop_application():
    import asyncio
    from mecanum_nav_rl.core.issued_command_cutoff import IssuedCommandReceiptView, ReceiptSource
    from mecanum_nav_rl_interfaces.msg import CommandEnvelope
    from mecanum_nav_rl.runtime_simulation.b23_runner import TrainingWorkerIO
    from mecanum_nav_rl.runtime_simulation.local_training_ingress import lifecycle_identity

    value=object.__new__(TrainingWorkerIO)
    value.now=lambda:1_010_000_000
    life=NS(episode_generation=2, reset_epoch=3, runtime_generation=4)
    identity=lifecycle_identity(life)
    def receipt(pub, source_seq):
        return IssuedCommandReceiptView(publish_stamp_ns=1_000+pub,
            final_publisher_instance_id=77, final_publish_sequence=pub,
            source=ReceiptSource.SAFE_STOP, source_instance_id=88,
            source_sequence=source_seq, step_index=0, transition_id='', lifecycle=identity,
            session_id='session-a', ingress_config_hash='a'*64,
            final_command=(0.0,0.0,0.0), received_steady_ns=1_000_000_000+pub,
            frame_id='base_link', admission_valid=True)
    old=receipt(101,12)
    fresh=receipt(102,13)
    old_state=NS(session_id='session-a',config_hash='a'*64,backend_instance_id=99,
        episode_generation=2,reset_epoch=3,runtime_generation=4,fault_flags=0,
        paused=False,local_zero_override=False,applied_final_publisher_instance_id=77,
        applied_final_publish_sequence=101,applied_physics_iteration=12,
        applied_sim_stamp=NS(sec=1,nanosec=101))
    invalidated=NS(session_id='session-a',config_hash='a'*64,backend_instance_id=99,
        episode_generation=2,reset_epoch=3,runtime_generation=4,fault_flags=0,
        paused=False,local_zero_override=True,applied_receipt_valid=False,
        applied_final_publisher_instance_id=0,applied_final_publish_sequence=0,
        applied_physics_iteration=0,applied_sim_stamp=NS(sec=0,nanosec=0),
        physics_iteration=13)
    fresh_state=NS(session_id='session-a',config_hash='a'*64,backend_instance_id=99,
        episode_generation=2,reset_epoch=3,runtime_generation=4,fault_flags=0,
        paused=False,local_zero_override=False,applied_receipt_valid=True,
        applied_final_publisher_instance_id=77,applied_final_publish_sequence=102,
        applied_physics_iteration=14,applied_sim_stamp=NS(sec=1,nanosec=102),
        physics_iteration=14)
    publication=NS(final_publisher_instance_id=77,final_publish_sequence=102,
        source=CommandEnvelope.SOURCE_SAFE_STOP,sequence=13,
        final_command=NS(linear=NS(x=0.0,y=0.0,z=0.0),
            angular=NS(x=0.0,y=0.0,z=0.0)))
    values={101:old,102:fresh}
    value.safety=NS(local_training=NS(safe_stop_sequence=12))
    value.ingress=NS(lifecycle=life,safe_stop_source_id=88,backend_state=invalidated,
        receipts=[old,fresh],
        receipt_for_publication_sequence=lambda seq:values.get(seq),
        application_for_receipt=lambda current:{'state':fresh_state,'received_ns':1_005_000_000}
            if current is fresh else None)
    value.final=NS(publisher_instance_id=77,
        publication_for_source_sequence=lambda *,source,sequence:publication
            if source==CommandEnvelope.SOURCE_SAFE_STOP and sequence==13 else None)
    value.descriptor={'session_id':'session-a','config_hash':'a'*64,'backend_instance_id':99}
    value.native_safe_stop_ingress_for_receipt=lambda _receipt:{'fields':{'receive_ns':'990000000'}}
    events=[]; waits=[]
    value.emit=lambda name,facts:events.append((name,facts))
    async def until(predicate, *, deadline_ns, phase):
        waits.append((deadline_ns,phase))
        assert phase=='new exact SAFE_STOP application before pending POLICY bind'
        value.ingress.backend_state=fresh_state
        result=predicate()
        assert result is not None
        return result
    value.until=until

    result=asyncio.run(value.refresh_zero_before_pending_bind(deadline_ns=2_000_000_000,
        zero_witness={'receipt':old,'state':old_state,'received_ns':1_000_000_000,
            'application':{'state':old_state,'received_ns':1_000_000_000}}))

    assert len(waits)==1 and waits[0][1]=='new exact SAFE_STOP application before pending POLICY bind'
    assert result['receipt'] is fresh
    assert result['state'] is fresh_state
    assert result['received_ns']==fresh.received_steady_ns
    assert result['age_ns']==value.now()-fresh.received_steady_ns
    assert events[0][0]=='POLICY_STEP_BIND_ZERO_WITNESS_NOT_REUSED'
    assert events[0][1]['reason']=='fresh_native_safe_stop_application_required_before_pending_bind'
    assert events[-1][0]=='POLICY_STEP_BIND_ZERO_REFRESH_APPLIED'
    assert events[-1][1]['source_sequence']==13
    assert events[-1][1]['final_publish_sequence']==102
    assert 'reused_exact_scan_window_application' not in events[-1][1]


def test_prebind_zero_refresh_rejects_stale_or_mismatched_evidence():
    from mecanum_nav_rl.core.issued_command_cutoff import IssuedCommandReceiptView, ReceiptSource
    from mecanum_nav_rl_interfaces.msg import CommandEnvelope
    value=object.__new__(TrainingWorkerIO)
    value.now=lambda:1_000_000_000
    life=NS(episode_generation=2, reset_epoch=3, runtime_generation=4)
    from mecanum_nav_rl.runtime_simulation.local_training_ingress import lifecycle_identity
    identity=lifecycle_identity(life)
    receipt=IssuedCommandReceiptView(publish_stamp_ns=900,
        final_publisher_instance_id=77, final_publish_sequence=101,
        source=ReceiptSource.SAFE_STOP, source_instance_id=88,
        source_sequence=12, step_index=0, transition_id='', lifecycle=identity,
        session_id='wrong-session', ingress_config_hash='a'*64,
        final_command=(0.0,0.0,0.0), received_steady_ns=880_000_000,
        frame_id='base_link', admission_valid=True)
    state=NS(session_id='session-a', config_hash='a'*64, backend_instance_id=99,
        episode_generation=2, reset_epoch=3, runtime_generation=4,
        fault_flags=0, paused=False, local_zero_override=False,
        applied_receipt_valid=True, applied_final_publisher_instance_id=77,
        applied_final_publish_sequence=101, applied_physics_iteration=12,
        applied_sim_stamp=NS(sec=0,nanosec=900))
    publication=NS(final_publisher_instance_id=77, final_publish_sequence=101,
        source=CommandEnvelope.SOURCE_SAFE_STOP, sequence=12,
        final_command=NS(linear=NS(x=0.0,y=0.0,z=0.0),
            angular=NS(x=0.0,y=0.0,z=0.0)))
    value.safety=NS(local_training=NS(safe_stop_sequence=11))
    value.ingress=NS(lifecycle=life, safe_stop_source_id=88, receipts=[receipt],
        backend_state=state, application_for_receipt=lambda _receipt:{'state':state,'received_ns':880_000_000},
        receipt_for_publication_sequence=lambda seq:receipt if seq==101 else None)
    value.final=NS(publisher_instance_id=77,
        publication_for_source_sequence=lambda *,source,sequence:
            publication if source==CommandEnvelope.SOURCE_SAFE_STOP and sequence==12 else None)
    value.descriptor={'session_id':'session-a','config_hash':'a'*64,'backend_instance_id':99}
    value.native_safe_stop_ingress_for_receipt=lambda _receipt:{'fields':{'receive_ns':'990000000'}}
    value.emit=lambda *_args:None
    async def until(predicate, *, deadline_ns, phase):
        assert predicate() is None
        raise TimeoutError('expected stale or mismatched pre-bind zero to remain ineligible')
    value.until=until

    with pytest.raises(TimeoutError,match='remain ineligible'):
        asyncio.run(value.refresh_zero_before_pending_bind(deadline_ns=2_000_000_000))


def test_case_hook_and_assessment_are_bound_to_packet_case():
    assert case_fault_hooks('R01a') == []
    assert case_fault_hooks('R01b') == ['external_pause_after_w1_before_native_dispatch']
    assert case_fault_hooks('R01c') == ['delay_native_pause_ack_1500ms_once']
    assert case_fault_hooks('R01d') == ['drop_native_pause_ack_once']
    assert case_fault_hooks('R01e') == ['pause_request_replay_after_terminal']
    assert case_fault_hooks('R02a') == []
    assert case_fault_hooks('R02b') == ['native_hold_admission_until_receipt']
    assert case_fault_hooks('R02c') == ['hold_policy_receipt_until_safe_stop']
    assert case_fault_hooks('R02d') == ['hold_policy_receipt_until_admission_inhibited']
    assert case_fault_hooks('R02e') == ['pre_bind_admission_sample']
    assert case_fault_hooks('R02f') == ['safety_hold_after_adapter_issuance']
    assert case_fault_hooks('R02g') == ['closing_paths_after_policy_nonzero']
    assert case_fault_hooks('R03a') == ['drop_native_policy_receipt_once']
    assert case_fault_hooks('R03b') == ['mutate_native_policy_transition_id_once']
    assert case_fault_hooks('R04a') == ['delay_noisy_odometry_delivery_300ms_once']
    assert case_fault_hooks('R04b') == ['drop_policy_noisy_odometry_delivery']
    assert case_fault_hooks('R04c') == ['delay_scan_delivery_650ms_once']
    assert case_fault_hooks('R04d') == ['delay_lifecycle_delivery_650ms_once']
    assert case_fault_hooks('R05') == ['mask_contact_coverage_after_verified']
    assert case_fault_hooks('R06a') == ['set_pose_ack_with_wrong_target']
    assert case_fault_hooks('R06b') == ['omit_one_settle_physics_iteration']
    assert case_fault_hooks('R06c') == ['hold_observation0_adjacent_receipt_until_reset_deadline']
    assert case_fault_hooks('R07a') == ['unexpected_pause_during_active_session']
    assert case_fault_hooks('R07b') == ['time_only_rollback_after_contact_proof']
    assert case_fault_hooks('R09a') == []
    assert case_fault_hooks('R09b') == []
    from mecanum_nav_rl.runtime_simulation.b23_runner import CASE_SCENARIOS
    assert CASE_SCENARIOS['R09a'] == ('sim_train_local_training_goal_settle.resolved.json', 'B2_GOAL_SETTLE_V1.json')
    assert CASE_SCENARIOS['R09b'] == ('sim_train_local_training_contact.resolved.json', 'B2_CONTACT_V1.json')
    assert case_environment('R02b',case_fault_hooks('R02b')) == {
        'B23_ADMISSION_ORDER_FAULT':'receipt_before_admission'}
    assert case_environment('R02c', case_fault_hooks('R02c')) == {
        'B23_RECEIPT_FAULT':'hold_policy_until_safe_stop'}
    assert case_environment('R02d', case_fault_hooks('R02d')) == {
        'B23_RECEIPT_FAULT':'hold_policy_until_inhibit'}
    assert case_environment('R01c', case_fault_hooks('R01c')) == {
        'B23_PAUSE_ACK_FAULT':'delay_1500ms_once'}
    assert case_environment('R01d', case_fault_hooks('R01d')) == {
        'B23_PAUSE_ACK_FAULT':'drop_once'}
    assert case_environment('R03a', case_fault_hooks('R03a')) == {
        'B23_RECEIPT_FAULT':'drop_policy_until_watchdog'}
    assert case_environment('R03b', case_fault_hooks('R03b')) == {
        'B23_RECEIPT_FAULT':'mutate_policy_transition_id_once'}
    assert case_environment('R05', case_fault_hooks('R05')) == {
        'B23_CONTACT_COVERAGE_FAULT':'mask_coverage_after_verified'}
    assert case_environment('R01a', []) == {}
    with pytest.raises(ValueError, match='not approved for campaign case'):
        case_fault_hooks('R01a', 'pause_request_replay_after_terminal')
    assert technical_outcome('R01a', True) == 'R01a_COMPLETED'
    assert technical_outcome('R09a', True) == 'R09a_COMPLETED'
    assert technical_outcome('R01e', True) == 'R01e_COMPLETED'
    assert technical_outcome('R01e', False) == 'INCOMPLETE'


def test_r09_task_verifiers_require_b1_goal_and_contact_facts():
    from mecanum_nav_rl.termination.manager import TerminationReason
    transition_id = NS(transition_id='transition-1')
    goal = NS(termination=NS(terminated=True, reason=TerminationReason.GOAL),
        goal_settle_result=NS(healthy=True, success=True, distance_m=0.0),
        command_history=(0.,0.,0.), transition_identity=transition_id)
    assert verify_r09a_goal_settle(goal) == {'goal_settled':True,
        'goal_distance_m':0.0,'zero_command':True,'transition_id':'transition-1'}
    with pytest.raises(RuntimeError, match='healthy zero-command B1 goal settle'):
        verify_r09a_goal_settle(NS(**{**vars(goal), 'command_history':(0.1,0.,0.)}))
    contact = NS(termination=NS(terminated=True, reason=TerminationReason.COLLISION),
        transition_identity=transition_id)
    state = NS(source_healthy=True, contact_active=True, collision_pulse_pending=False,
        consumed_transition_ids=('transition-1',))
    assert verify_r09b_task_contact(contact, state) == {
        'task_contact_committed':True,'contact_active_at_commit':True,
        'contact_pulse_consumed_by_b1':True,'transition_id':'transition-1'}
    with pytest.raises(RuntimeError, match='B1-committed task contact terminal'):
        verify_r09b_task_contact(contact, NS(source_healthy=True,
            contact_active=False,collision_pulse_pending=False,consumed_transition_ids=()))


def test_r09b_task_fixture_is_exact_and_pinned_to_existing_world_model():
    from mecanum_nav_rl.runtime_simulation.b23_runner import (
        R09B_TASK_FIXTURE, validate_r09b_task_fixture,
    )
    assert validate_r09b_task_fixture(dict(R09B_TASK_FIXTURE)) == R09B_TASK_FIXTURE
    changed = dict(R09B_TASK_FIXTURE)
    changed['contact_pose'] = {**changed['contact_pose'], 'x_m': 0.4}
    with pytest.raises(ValueError, match='approved packet'):
        validate_r09b_task_fixture(changed)


def test_r07b_and_r09b_packets_pin_exact_api_pose_zero_and_stop_conditions():
    from mecanum_nav_rl.runtime_simulation.b23_runner import (
        R07B_CONTROL_WORLD_PARAMETERS, R09B_TASK_PARAMETERS,
        case_runtime_parameters,
    )

    r07b = case_runtime_parameters('R07b')
    assert r07b == R07B_CONTROL_WORLD_PARAMETERS
    assert r07b['api_type'] == 'ros_gz_interfaces/srv/ControlWorld'
    assert r07b['target'] == '/world/b2_training_arena/control'
    assert r07b['request'] == {
        'world_control.pause':False,
        'world_control.reset.time_only':True,
        'world_control.reset.all':False,
        'world_control.reset.model_only':False,
    }
    assert r07b['stop_condition']['require_clock_delta_ns'] == '<0'
    assert r07b['stop_condition']['clock_observation_deadline_ns'] == 1_000_000_000

    r09b = case_runtime_parameters('R09b')
    assert r09b == R09B_TASK_PARAMETERS
    assert r09b['api_type'] == 'ros_gz_interfaces/srv/SetEntityPose'
    assert r09b['target'] == '/world/b2_training_arena/set_pose'
    assert r09b['world'] == 'b2_training_arena'
    assert r09b['fixture']['entity_name'] == 'obstacle_0'
    assert r09b['fixture']['frame'] == 'world'
    assert r09b['fixture']['contact_pose'] == {
        'x_m':0.27,'y_m':0.0,'z_m':0.5,'yaw_rad':0.0}
    assert r09b['fixture']['initial_pose'] == {
        'x_m':2.5,'y_m':0.0,'z_m':0.5,'yaw_rad':0.0}
    assert r09b['zero_condition']['required_final_command'] == [0.0,0.0,0.0]
    assert r09b['contact_proof']['required_contact_active'] is True
    assert r09b['contact_proof']['required_contact_inactive_after_restore'] is True
    r09b['fixture']['contact_pose']['x_m'] = 99.0
    assert R09B_TASK_PARAMETERS['fixture']['contact_pose']['x_m'] == 0.27
    assert case_runtime_parameters('R01a') is None


def test_runtime_packet_ament_prefix_places_exact_install_before_underlays(tmp_path):
    import os
    from mecanum_nav_rl.runtime_simulation.b23_runner import bind_install_ament_prefix
    install = tmp_path/'install'; install.mkdir()
    other = tmp_path/'other'; other.mkdir()
    bound = bind_install_ament_prefix(
        {'AMENT_PREFIX_PATH':os.pathsep.join((str(other), str(install), '/opt/ros/jazzy')),
         'PYTHONPATH':'kept'}, install)
    assert bound['AMENT_PREFIX_PATH'].split(os.pathsep) == [
        str(install.resolve()), str(other), '/opt/ros/jazzy']
    assert bound['PYTHONPATH'] == 'kept'


@pytest.mark.parametrize('source_name', ['policy', 'safe_stop'])
def test_r09b_fixture_set_pose_uses_zero_bound_robot_and_exact_entity(source_name):
    import asyncio
    from mecanum_nav_rl.runtime_simulation.b23_runner import (
        R09B_TASK_FIXTURE, TrainingWorkerIO,
    )
    from mecanum_nav_rl_interfaces.msg import (
        FinalIssuedCommandReceipt, SimulationContactState,
    )
    from ros_gz_interfaces.msg import Entity
    from ros_gz_interfaces.srv import SetEntityPose

    io = object.__new__(TrainingWorkerIO)
    io.descriptor = {'task_fixture':dict(R09B_TASK_FIXTURE),
        'backend_instance_id':12,'session_id':'session-1','config_hash':'c'*64}
    io.final = NS(publisher_instance_id=34)
    io.ingress = NS(backend_state=SimulationContactState())
    state = io.ingress.backend_state
    state.backend_instance_id=12; state.session_id='session-1'; state.config_hash='c'*64
    state.applied_receipt_valid=True; state.applied_final_publisher_instance_id=34
    state.applied_final_publish_sequence=88; state.fault_flags=0; state.paused=False
    state.actuator_inhibited=False; state.local_zero_override=False
    receipt = FinalIssuedCommandReceipt()
    receipt.final_publisher_instance_id=34; receipt.final_publish_sequence=88
    receipt.source=(FinalIssuedCommandReceipt.SOURCE_POLICY if source_name == 'policy'
        else FinalIssuedCommandReceipt.SOURCE_SAFE_STOP)
    receipt.final_command.linear.x=receipt.final_command.linear.y=0.0
    receipt.final_command.angular.z=0.0
    io.pose_type=SetEntityPose; io.pose_client=object(); io.now=lambda:100
    emitted=[]; calls=[]
    io.emit=lambda event,facts: emitted.append((event,facts))
    async def call(client,request,**kwargs):
        calls.append((client,request,kwargs))
        response=SetEntityPose.Response(); response.success=True
        return response
    io.call=call
    asyncio.run(io.set_r09b_task_fixture_pose(
        pose_name='contact_pose',deadline_ns=1_000_000_000,zero_receipt=receipt))
    assert len(calls)==1
    req=calls[0][1]
    assert req.entity.name=='obstacle_0'
    assert req.entity.type==Entity.MODEL
    assert (req.pose.position.x,req.pose.position.y,req.pose.position.z)==(.27,0.,.5)
    assert req.pose.position.x-.1 < .2  # fixture overlaps the base front edge
    assert req.pose.position.x-.1-(-.031765) > .1  # lidar return is outside range_min
    assert any(name=='R09B_FIXTURE_POSE_APPLIED' for name,_ in emitted)
    receipt.final_command.linear.x=.01
    with pytest.raises(RuntimeError,match='bound zero final command'):
        asyncio.run(io.set_r09b_task_fixture_pose(
            pose_name='initial_pose',deadline_ns=1_000_000_000,zero_receipt=receipt))
    assert len(calls)==1


def test_r09b_contact_pulse_is_captured_and_fixture_cleared_before_cutoff():
    import asyncio
    from mecanum_nav_rl.runtime_simulation.b23_runner import (
        R09B_TASK_FIXTURE, restore_r09b_fixture_after_contact_pulse,
    )
    def status(sequence, iteration, active, *, backend=12):
        return NS(backend_instance_id=backend, session_id='session-1', config_hash='c'*64,
            coverage_complete=True, contact_source_healthy=True, required_collision_mask=3,
            observed_collision_mask=3, fault_flags=0, paused=False,
            status_sequence=sequence, physics_iteration=iteration, contact_active=active,
            header=NS(stamp=NS(sec=1, nanosec=iteration*10_000_000)))
    wrong = status(9, 90, True, backend=99)
    contact = status(10, 100, True)
    stale_empty = status(10, 100, False)
    empty = status(13, 103, False)
    batches = [[wrong, contact], [stale_empty, empty]]
    timeline = []
    io = NS(descriptor={'backend_instance_id':12, 'session_id':'session-1',
            'config_hash':'c'*64, 'task_fixture':dict(R09B_TASK_FIXTURE)},
        ingress=NS(backend_state=None), now=lambda: 500)
    async def until(predicate, *, deadline_ns, phase):
        assert deadline_ns == 1000
        timeline.append(('wait', phase))
        for candidate in batches.pop(0):
            io.ingress.backend_state = candidate
            value = predicate()
            if value is not None:
                return value
        raise AssertionError('finite fake observations exhausted: '+phase)
    zero_receipt = NS(final_publish_sequence=88)
    zero_applied_state = status(8, 80, False)
    async def set_pose(*, pose_name, deadline_ns, zero_receipt=None,
            applied_zero_witness=None):
        timeline.append(('set_pose', pose_name, deadline_ns, zero_receipt,
            applied_zero_witness))
    def emit(event, facts):
        timeline.append((event, facts))
    io.until, io.set_r09b_task_fixture_pose, io.emit = until, set_pose, emit
    result = asyncio.run(restore_r09b_fixture_after_contact_pulse(io, deadline_ns=1000,
        after_status_sequence=8, after_physics_iteration=80,
        zero_receipt=zero_receipt, zero_applied_state=zero_applied_state,
        zero_applied_received_ns=400))
    assert result['contact']['status_sequence'] == 10
    assert result['restored_empty']['status_sequence'] == 13
    tags = [row[0] for row in timeline]
    assert tags.index('R09B_FIXTURE_CONTACT_PULSE_OBSERVED') < tags.index('set_pose')
    assert timeline[tags.index('set_pose')][1] == 'initial_pose'
    assert timeline[tags.index('set_pose')][3:] == (None, None)
    assert tags.index('set_pose') < tags.index('R09B_FIXTURE_RESTORED_COVERED_EMPTY')
    assert len(batches) == 0


def test_r09b_pending_step_uses_exact_zero_application_not_latest_physics_iteration():
    import asyncio
    from mecanum_nav_rl.runtime_simulation.b23_runner import TrainingWorkerIO
    from mecanum_nav_rl_interfaces.msg import (
        FinalIssuedCommandReceipt, LocalTrainingSafetyInput, SimulationContactState,
    )
    from mecanum_nav_rl_interfaces.srv import LocalTrainingBackendControl as Control

    def state(iteration):
        value=SimulationContactState()
        value.backend_instance_id=12; value.session_id='session-1'; value.config_hash='c'*64
        value.applied_receipt_valid=True; value.local_zero_override=False
        value.applied_final_publisher_instance_id=34; value.applied_final_publish_sequence=88
        value.applied_physics_iteration=100; value.physics_iteration=iteration
        value.applied_sim_stamp.sec=1; value.applied_sim_stamp.nanosec=0
        value.header.stamp.sec=1; value.header.stamp.nanosec=(iteration-100)*10_000_000
        value.coverage_complete=True; value.contact_source_healthy=True
        value.required_collision_mask=3; value.observed_collision_mask=3
        value.fault_flags=0; value.paused=False; value.actuator_inhibited=False
        value.contact_active=False
        return value

    receipt=FinalIssuedCommandReceipt()
    receipt.final_publisher_instance_id=34; receipt.final_publish_sequence=88
    receipt.source=receipt.SOURCE_SAFE_STOP
    latest=state(104)
    applied=state(100)
    request=Control.Request(); request.operation=request.OP_BIND_PENDING_STEP
    request.pending_step_index=1; request.pending_transition_id='transition-1'
    response=Control.Response(); response.result=response.RESULT_APPLIED
    response.pending_admission_token=[7]*16
    io=object.__new__(TrainingWorkerIO)
    io.descriptor={'backend_instance_id':12,'session_id':'session-1','config_hash':'c'*64}
    io.final=NS(publisher_instance_id=34,last_publication=receipt)
    io.ingress=NS(pending_ack=NS(request=request,response=response),
        admission_state=LocalTrainingSafetyInput.ADMISSION_POLICY_OPEN,
        backend_state=latest,application_for_receipt=lambda found: (
            {'state':applied,'received_ns':950_000_000} if found is receipt else None))
    io.now=lambda:1_000_000_000
    async def until(predicate,*,deadline_ns,phase):
        assert deadline_ns==2_000_000_000
        assert phase=='R09b exact applied SAFE_STOP zero before fixture task'
        return predicate()
    io.until=until
    token=NS(step_index=1,transition_id='transition-1')
    result=asyncio.run(io.wait_r09b_pending_step_zero_witness(token,deadline_ns=2_000_000_000))
    assert result==(receipt,applied,950_000_000)


def test_r09b_waits_for_post_restore_clear_scan_and_applied_zero_before_pending_bind():
    import asyncio
    from mecanum_nav_rl.runtime_simulation.b23_runner import TrainingWorkerIO

    def stamp(value):
        return value.sec * 1_000_000_000 + value.nanosec
    def state(sequence, sim_ns):
        return NS(status_sequence=sequence, fault_flags=0, paused=False,
            contact_active=False, coverage_complete=True, contact_source_healthy=True,
            episode_generation=1, reset_epoch=2, runtime_generation=3,
            backend_instance_id=12, session_id='session-r09b', config_hash='c'*64,
            applied_receipt_valid=True, local_zero_override=False,
            applied_final_publisher_instance_id=34, applied_final_publish_sequence=99,
            applied_physics_iteration=123,
            applied_sim_stamp=NS(sec=sim_ns//1_000_000_000,
                nanosec=sim_ns%1_000_000_000),
            header=NS(stamp=NS(sec=sim_ns//1_000_000_000,
                nanosec=sim_ns%1_000_000_000)))

    restored=state(10,1_000_000_000)
    applied=state(13,1_130_000_000)
    scan=NS(header=NS(stamp=NS(sec=1,nanosec=120_000_000)))
    life=NS(episode_generation=1,reset_epoch=2,runtime_generation=3)
    events=[]
    adapter=NS(scan=None,scan_received=0,life=life,
        stamp=lambda value: stamp(value), identity=lambda value: (
            value.episode_generation,value.reset_epoch,value.runtime_generation))
    receipt=NS(final_publisher_instance_id=34,final_publish_sequence=99,
        final_command=NS(linear=NS(x=0.,y=0.),angular=NS(z=0.)))
    application={'state':applied,'received_ns':900}
    io=object.__new__(TrainingWorkerIO)
    io.descriptor={'backend_instance_id':12,'session_id':'session-r09b','config_hash':'c'*64}
    io.safety=NS(local_training=adapter)
    io.ingress=NS(backend_state=restored,application_for_receipt=lambda found:
        application if found is receipt else None)
    io.final=NS(publisher_instance_id=34,publication_for_source_sequence=lambda **kwargs:
        receipt if kwargs=={'source':4,'sequence':7} else None)
    io.events=events
    io.now=lambda:1_500
    emitted=[]
    io.emit=lambda name,facts:emitted.append((name,facts))
    waits=[]

    async def until(predicate,*,deadline_ns,phase):
        assert deadline_ns==2_000
        waits.append(phase)
        if phase=='R09b post-restore scan clear and Safety zero tick':
            io.ingress.backend_state=state(11,1_110_000_000)
            adapter.scan=NS(header=NS(stamp=NS(sec=1,nanosec=100_000_000)))
            assert predicate() is None, 'pre-restore scan must not qualify'
            adapter.scan=scan; adapter.scan_received=1_400
            events.append(('SAFETY_REJECTED', {'source':4,'sequence':7,
                'ros_ns':1_120_000_000,'reasons':['POLICY_HELD','STOPPING_ENVELOPE_OCCUPIED']}))
            assert predicate() is None, 'occupied stopping envelope must keep waiting'
            events.append(('SAFETY_REJECTED', {'source':4,'sequence':7,
                'ros_ns':1_120_000_000,'reasons':['POLICY_HELD']}))
            return predicate()
        value=predicate()
        assert value is not None, f'expected evidence missing at {phase}'
        return value
    io.until=until

    result=asyncio.run(io.wait_r09b_restored_scan_zero_before_bind(deadline_ns=2_000))
    assert result==(receipt,applied,900)
    assert waits==[
        'R09b post-restore scan clear and Safety zero tick',
        'R09b exact post-clear SAFE_STOP receipt',
        'R09b exact post-clear zero application']
    assert emitted[0][0]=='R09B_STOPPING_ENVELOPE_CLEAR_ZERO_APPLIED'
    assert emitted[0][1]['restored_status_sequence']==10
    assert emitted[0][1]['clear_scan_stamp_ns']==1_120_000_000


def test_r09b_fixture_refreshes_only_inhibited_admission():
    from mecanum_nav_rl_interfaces.msg import LocalTrainingSafetyInput
    io, _clock = worker()
    from mecanum_nav_rl.runtime_simulation.local_training_ingress import LocalTrainingIngress
    calls = []
    io.ingress = NS(lock=threading.RLock(), pending_ack=None,
        admission_state=LocalTrainingSafetyInput.ADMISSION_INHIBITED,
        admission_publication_enabled=False, _freeze_after_first_policy_admission=False,
        _admission_context_revision=0)
    io.ingress.resume_fixture_inhibited_admission = (
        LocalTrainingIngress.resume_fixture_inhibited_admission.__get__(io.ingress))
    io.resume_r09b_fixture_inhibited_admission()
    assert io.ingress.admission_publication_enabled
    assert io.ingress._admission_context_revision == 1
    io.ingress.pending_ack = object()
    with pytest.raises(RuntimeError, match='inhibited'):
        io.resume_r09b_fixture_inhibited_admission()
    assert io.ingress._admission_context_revision == 1


def test_r09b_fixture_pose_waits_for_current_receipt_keyed_zero_application():
    import asyncio
    from mecanum_nav_rl.runtime_simulation.b23_runner import R09B_TASK_FIXTURE, TrainingWorkerIO
    from mecanum_nav_rl_interfaces.msg import FinalIssuedCommandReceipt, SimulationContactState
    from ros_gz_interfaces.srv import SetEntityPose

    receipt=FinalIssuedCommandReceipt()
    receipt.final_publisher_instance_id=34; receipt.final_publish_sequence=88
    receipt.source=receipt.SOURCE_SAFE_STOP
    state=SimulationContactState()
    state.backend_instance_id=12; state.session_id='session-1'; state.config_hash='c'*64
    state.episode_generation=1; state.reset_epoch=2; state.runtime_generation=3
    state.applied_receipt_valid=True; state.applied_final_publisher_instance_id=34
    state.applied_final_publish_sequence=88; state.fault_flags=0; state.paused=False
    # Native may hold actuator_inhibited while applying the exact SAFE_STOP
    # receipt. That is a valid zero proof for this fixture-only operation.
    state.local_zero_override=False; state.actuator_inhibited=True
    state.coverage_complete=True; state.contact_source_healthy=True
    state.required_collision_mask=3; state.observed_collision_mask=3
    io=object.__new__(TrainingWorkerIO)
    io.descriptor={'task_fixture':dict(R09B_TASK_FIXTURE),'backend_instance_id':12,
        'session_id':'session-1','config_hash':'c'*64}
    io.final=NS(publisher_instance_id=34,last_publication=receipt)
    io.ingress=NS(backend_state=state,
        application_for_receipt=lambda candidate: {'state':state,'received_ns':90}
            if candidate is receipt else None)
    io.pose_type=SetEntityPose; io.pose_client=object(); io.now=lambda:100
    waits=[]; calls=[]; emitted=[]
    async def until(predicate, *, deadline_ns, phase):
        waits.append((deadline_ns,phase))
        return predicate()
    async def call(_client,request,**kwargs):
        calls.append((request,kwargs)); response=SetEntityPose.Response()
        response.success=True; return response
    io.until=until; io.call=call
    io.emit=lambda event,facts:emitted.append((event,facts))
    asyncio.run(io.set_r09b_task_fixture_pose(pose_name='contact_pose',
        deadline_ns=1_000_000_000,zero_receipt=None))
    assert waits==[(1_000_000_000,'R09b current applied SAFE_STOP before fixture pose')]
    assert len(calls)==1
    facts=next(facts for event,facts in emitted if event=='R09B_FIXTURE_POSE_REQUESTED')
    assert facts['zero_receipt_sequence']==88
    assert facts['zero_receipt_source']==receipt.SOURCE_SAFE_STOP
    assert facts['zero_applied'] is True
    assert facts['actuator_inhibited'] is True
    assert facts['recent_zero_witness_used'] is False


@pytest.mark.parametrize('mutation', ['receipt_sequence','application_age','contact_coverage'])
def test_r09b_fixture_pose_rejects_unverified_current_zero(mutation):
    import asyncio
    from mecanum_nav_rl.runtime_simulation.b23_runner import R09B_TASK_FIXTURE, TrainingWorkerIO
    from mecanum_nav_rl_interfaces.msg import FinalIssuedCommandReceipt, SimulationContactState
    from ros_gz_interfaces.srv import SetEntityPose

    receipt=FinalIssuedCommandReceipt()
    receipt.final_publisher_instance_id=34; receipt.final_publish_sequence=88
    receipt.source=receipt.SOURCE_SAFE_STOP
    state=SimulationContactState()
    state.backend_instance_id=12; state.session_id='session-1'; state.config_hash='c'*64
    state.episode_generation=1; state.reset_epoch=2; state.runtime_generation=3
    state.applied_receipt_valid=True; state.applied_final_publisher_instance_id=34
    state.applied_final_publish_sequence=88; state.fault_flags=0; state.paused=False
    state.local_zero_override=False; state.actuator_inhibited=False
    state.coverage_complete=True; state.contact_source_healthy=True
    state.required_collision_mask=3; state.observed_collision_mask=3
    if mutation=='receipt_sequence':
        state.applied_final_publish_sequence=87
    elif mutation=='contact_coverage':
        state.observed_collision_mask=1
    io=object.__new__(TrainingWorkerIO)
    io.descriptor={'task_fixture':dict(R09B_TASK_FIXTURE),'backend_instance_id':12,
        'session_id':'session-1','config_hash':'c'*64}
    io.final=NS(publisher_instance_id=34,last_publication=receipt)
    received_ns=90 if mutation!='application_age' else -600_000_000
    io.ingress=NS(backend_state=state,
        application_for_receipt=lambda candidate: {'state':state,'received_ns':received_ns}
            if candidate is receipt else None)
    io.pose_type=SetEntityPose; io.pose_client=object(); io.now=lambda:100
    calls=[]
    async def until(predicate, *, deadline_ns, phase):
        assert phase=='R09b current applied SAFE_STOP before fixture pose'
        if predicate() is None:
            raise TimeoutError('current applied zero was not observed')
        raise AssertionError('invalid current-zero fixture unexpectedly passed')
    async def call(_client,request,**kwargs):
        calls.append(request); response=SetEntityPose.Response()
        response.success=True; return response
    io.until=until; io.call=call; io.emit=lambda *_args:None
    with pytest.raises(TimeoutError,match='current applied zero'):
        asyncio.run(io.set_r09b_task_fixture_pose(pose_name='contact_pose',
            deadline_ns=1_000_000_000,zero_receipt=None))
    assert calls==[]


def test_r09_scenario_identity_reads_ready_loader_artifact():
    import json
    from mecanum_nav_rl.tasks.scenario_artifact import (
        ScenarioArtifactLoader, ScenarioArtifactLoadStatus,
    )
    root = Path(__file__).parents[1] / 'scenarios' / 'local_training'
    for filename, expected in (
        ('B2_GOAL_SETTLE_V1.json', 'B2_GOAL_SETTLE_V1'),
        ('B2_CONTACT_V1.json', 'B2_CONTACT_V1'),
    ):
        raw = json.loads((root / filename).read_text())
        source_identity = raw['identity']
        result = ScenarioArtifactLoader(
            expected_gazebo_world_name=source_identity['gazebo_world_name'],
            expected_world_file_sha256=source_identity['world_file_sha256'],
        ).load(json.dumps(raw))
        assert result.status is ScenarioArtifactLoadStatus.READY
        assert require_r09_scenario(result, expected).scenario_id == expected
        with pytest.raises(RuntimeError, match='scenario identity mismatch'):
            require_r09_scenario(result, 'wrong-scenario')


def test_r07a_allows_timer_republication_but_rejects_new_policy_step_identity():
    from mecanum_nav_rl.core.issued_command_cutoff import ReceiptSource
    from mecanum_nav_rl.core.lifecycle_types import EpisodeLifecycleIdentity

    world = True
    state = NS(fault_flags=1, local_zero_override=True, actuator_inhibited=True)
    lifecycle = EpisodeLifecycleIdentity(1, 2, 3)
    def receipt(sequence, step, transition):
        return NS(source=ReceiptSource.POLICY, session_id='session-1',
            ingress_config_hash='a'*64, lifecycle=lifecycle,
            source_instance_id=91, source_sequence=sequence, step_index=step,
            transition_id=transition, final_publish_sequence=sequence+100)
    issued = receipt(1, 1, 'transition-1')
    repeated = receipt(1, 1, 'transition-1')
    pre_keys = policy_step_identities([issued])
    post_keys = policy_step_identities([issued, repeated])
    result = verify_r07a_unexpected_pause(world_ack=world, world_pause_state=True, backend_state=state,
        pre_pause_policy_step_identities=pre_keys, post_pause_policy_step_identities=post_keys,
        reset_count_before='reset-0', reset_count_after='reset-0')
    assert result['world_pause_state'] is True
    assert result['native_zero_override']
    with pytest.raises(RuntimeError, match='new POLICY step identity'):
        verify_r07a_unexpected_pause(world_ack=world, world_pause_state=True, backend_state=state,
            pre_pause_policy_step_identities=pre_keys,
            post_pause_policy_step_identities=policy_step_identities(
                [issued, repeated, receipt(2, 2, 'transition-2')]),
            reset_count_before='reset-0', reset_count_after='reset-0')
    with pytest.raises(RuntimeError, match='did not observe its committed POLICY step'):
        verify_r07a_unexpected_pause(world_ack=world, world_pause_state=True, backend_state=state,
            pre_pause_policy_step_identities=frozenset(), post_pause_policy_step_identities=frozenset(),
            reset_count_before='reset-0', reset_count_after='reset-0')
    with pytest.raises(RuntimeError, match='native unexpected-pause'):
        verify_r07a_unexpected_pause(world_ack=world, world_pause_state=True,
            backend_state=NS(fault_flags=0, local_zero_override=False, actuator_inhibited=False),
            pre_pause_policy_step_identities=pre_keys, post_pause_policy_step_identities=post_keys,
            reset_count_before='reset-0', reset_count_after='reset-0')
    with pytest.raises(RuntimeError, match='pause ACK/state'):
        verify_r07a_unexpected_pause(world_ack=world, world_pause_state=False,
            backend_state=state, pre_pause_policy_step_identities=pre_keys,
            post_pause_policy_step_identities=post_keys, reset_count_before='reset-0',
            reset_count_after='reset-0')


def test_r07a_resume_requires_exact_invalidated_gate_fault_and_zero_inhibit():
    from mecanum_nav_rl_interfaces.msg import SimulationContactState
    expected_faults = (SimulationContactState.FAULT_CONTEXT |
        SimulationContactState.FAULT_COMMAND_SEQUENCE |
        SimulationContactState.FAULT_COMMAND_STALE)
    identity = frozenset({('session-1', 'step-1')})
    state = NS(paused=False, fault_flags=expected_faults,
        local_zero_override=True, actuator_inhibited=True,
        status_sequence=81, physics_iteration=126)
    result = verify_r07a_resumed_inhibition(backend_state=state,
        pre_pause_policy_step_identities=identity,
        post_resume_policy_step_identities=identity,
        reset_count_before='reset-1', reset_count_after='reset-1')
    assert result['resumed_fault_flags'] == expected_faults
    assert result['gate_invalidation_and_zero_inhibit_verified']

    for bad_state in (
        NS(paused=False, fault_flags=SimulationContactState.FAULT_CONTEXT,
            local_zero_override=True, actuator_inhibited=True,
            status_sequence=81, physics_iteration=126),
        NS(paused=False, fault_flags=expected_faults | SimulationContactState.FAULT_CLOCK,
            local_zero_override=True, actuator_inhibited=True,
            status_sequence=81, physics_iteration=126),
        NS(paused=False, fault_flags=expected_faults,
            local_zero_override=False, actuator_inhibited=True,
            status_sequence=81, physics_iteration=126),
    ):
        with pytest.raises(RuntimeError, match='resumed backend'):
            verify_r07a_resumed_inhibition(backend_state=bad_state,
                pre_pause_policy_step_identities=identity,
                post_resume_policy_step_identities=identity,
                reset_count_before='reset-1', reset_count_after='reset-1')
    with pytest.raises(RuntimeError, match='new POLICY step identity'):
        verify_r07a_resumed_inhibition(backend_state=state,
            pre_pause_policy_step_identities=identity,
            post_resume_policy_step_identities=identity | {('session-1','step-2')},
            reset_count_before='reset-1', reset_count_after='reset-1')
    with pytest.raises(RuntimeError, match='reset/observation0 advanced'):
        verify_r07a_resumed_inhibition(backend_state=state,
            pre_pause_policy_step_identities=identity,
            post_resume_policy_step_identities=identity,
            reset_count_before='reset-1', reset_count_after='reset-2')


def test_policy_receipt_counter_uses_copied_receipt_source_enum():
    from mecanum_nav_rl.core.issued_command_cutoff import ReceiptSource
    # The production IssuedCommandReceiptView has a source enum field but no
    # generated ROS constant such as SOURCE_POLICY on each instance.
    receipts = [NS(source=ReceiptSource.POLICY), NS(source=ReceiptSource.SAFE_STOP),
        NS(source=ReceiptSource.POLICY)]
    assert policy_receipt_count(receipts) == 2


def test_paused_state_poll_accepts_only_packet_expected_native_fault_code():
    worker = object.__new__(TrainingWorkerIO)
    worker.now = lambda: 100
    worker.last_clock_advance_ns = 0
    worker.expected_paused = False
    status = NS(paused=True, status_sequence=9, physics_iteration=44,
        fault_flags=1, local_zero_override=True)
    worker.ingress = NS(backend_state=status)
    events = []
    worker.emit = lambda name, facts: events.append((name, facts))
    observed = {}
    async def fake_until(predicate, *, deadline_ns, phase, expected_native_fault_flags=None):
        observed.update(deadline_ns=deadline_ns, phase=phase,
            expected_native_fault_flags=expected_native_fault_flags)
        return predicate()
    worker.until = fake_until
    assert asyncio.run(worker.paused_state(True, 1.0,
        expected_native_fault_flags=1)) is True
    assert observed == {'deadline_ns':1_000_000_100,'phase':'paused',
        'expected_native_fault_flags':1}
    assert events[-1][1]['paused'] is True


def test_r07a_resumed_state_poll_accepts_only_exact_gate_invalidation_transition():
    worker = object.__new__(TrainingWorkerIO)
    worker.now = lambda: 100
    worker.last_clock_advance_ns = 0
    worker.expected_paused = True
    status = NS(paused=False, status_sequence=10, physics_iteration=45,
        fault_flags=7, local_zero_override=True)
    worker.ingress = NS(backend_state=status)
    events = []
    worker.emit = lambda name, facts: events.append((name, facts))
    observed = {}
    async def fake_until(predicate, *, deadline_ns, phase, expected_native_fault_flags=None):
        observed.update(deadline_ns=deadline_ns, phase=phase,
            expected_native_fault_flags=expected_native_fault_flags)
        return predicate()
    worker.until = fake_until
    assert asyncio.run(worker.paused_state(False, 1.0,
        expected_native_fault_flags=(1, 7))) is True
    assert observed == {'deadline_ns':1_000_000_100,'phase':'resumed',
        'expected_native_fault_flags':(1, 7)}
    assert worker.last_clock_advance_ns == 100
    assert events[-1][1]['paused'] is False


def test_control_world_records_success_without_nonexistent_response_pause_field():
    from ros_gz_interfaces.srv import ControlWorld
    worker = object.__new__(TrainingWorkerIO)
    worker.control_world_type = ControlWorld
    worker.world_client = object()
    worker.now = lambda: 123
    events = []
    worker.emit = lambda name, facts: events.append((name, facts))
    response = ControlWorld.Response(success=True)
    async def fake_call(client, request, *, timeout_s, phase):
        assert client is worker.world_client
        assert timeout_s == 1.0 and phase == 'world_pause'
        assert request.world_control.pause is True
        return response
    worker.call = fake_call
    result = asyncio.run(worker.control_world(world_name='b2_training_arena', pause=True,
        timeout_s=1.0))
    assert result is True
    assert events[0][0] == 'WORLD_PAUSE_CONTROL'
    assert events[0][1]['requested_pause'] is True
    assert events[0][1]['response_success'] is True
    assert 'response_pause' not in events[0][1]


def test_r07a_pause_and_resume_control_rpc_tolerate_only_the_pinned_native_fault():
    from ros_gz_interfaces.srv import ControlWorld

    class Future:
        def __init__(self, response):
            self.response = response
        def done(self):
            return True
        def result(self):
            return self.response
        def cancel(self):
            raise AssertionError('completed service future must not be cancelled')

    class Client:
        def __init__(self):
            self.requests = []
        def service_is_ready(self):
            return True
        def call_async(self, request):
            self.requests.append(request)
            return Future(ControlWorld.Response(success=True))

    def worker_with_expected_fault():
        worker = object.__new__(TrainingWorkerIO)
        worker.control_world_type = ControlWorld
        worker.world_client = Client()
        worker.deadline_ns = 500
        worker.now = lambda: 100
        worker.ros_now = lambda: 50
        worker.last_clock_ns = 50
        worker.last_clock_advance_ns = 99
        worker.expected_paused = False
        worker.stop_requested = False
        worker.abort_requested = None
        worker.pump_error = None
        worker.calls = []
        worker.ingress = NS(fault=None,
            backend_state=NS(fault_flags=1, local_zero_override=True))
        worker.emit = lambda *_: None
        return worker

    # Các RPC thông thường vẫn fail-closed khi native đã báo fault.
    ordinary = worker_with_expected_fault()
    with pytest.raises(RuntimeError, match='native fault flags=1'):
        asyncio.run(ordinary.control_world(world_name='b2_training_arena',
            pause=False, timeout_s=0.25))
    assert ordinary.world_client.requests == []

    # The R07a external pause can produce FAULT_CONTEXT before ControlWorld's
    # success ACK arrives. Only this packet-pinned pause RPC accepts that bit.
    r07a_pause = worker_with_expected_fault()
    assert asyncio.run(r07a_pause.control_world(world_name='b2_training_arena',
        pause=True, timeout_s=0.25,
        expected_native_fault_flags=1)) is True
    assert len(r07a_pause.world_client.requests) == 1
    assert r07a_pause.world_client.requests[0].world_control.pause is True

    # R07a đã xác minh đúng FAULT_CONTEXT=1; đường resume chịu được cờ đó
    # trong cả service-ready và ACK polling của chính RPC này.
    r07a = worker_with_expected_fault()
    assert asyncio.run(r07a.control_world(world_name='b2_training_arena',
        pause=False, timeout_s=0.25,
        expected_native_fault_flags=1)) is True
    assert len(r07a.world_client.requests) == 1
    assert r07a.world_client.requests[0].world_control.pause is False

    # Không mở rộng sự khoan dung sang cờ khác.
    r07a.ingress.backend_state.fault_flags = 65
    r07a.world_client.requests.clear()
    with pytest.raises(RuntimeError, match='native fault flags=65'):
        asyncio.run(r07a.control_world(world_name='b2_training_arena',
            pause=False, timeout_s=0.25,
            expected_native_fault_flags=1))
    assert r07a.world_client.requests == []


def test_r07b_time_only_reset_accepts_real_controlworld_response_shape():
    from ros_gz_interfaces.srv import ControlWorld
    from mecanum_nav_rl.runtime_simulation.b23_runner import r07b_post_rollback_fault_flags
    worker = object.__new__(TrainingWorkerIO)
    worker.control_world_type = ControlWorld
    worker.world_client = object()
    worker.fault_hooks = {'time_only_rollback_after_contact_proof'}
    worker._r07b_rollback_pending_before_ns = None
    worker._r07b_rollback_observed = None
    worker._r07b_request_started_ns = None
    worker.ros_now = iter((200, 330)).__next__
    worker.now = lambda: 321
    worker.deadline_ns = 2_000_000_000
    events = []
    worker.emit = lambda name, facts: events.append((name, facts))
    response = ControlWorld.Response(success=True)
    async def fake_call(client, request, *, timeout_s, phase, before_submit=None):
        assert client is worker.world_client
        assert phase == 'R07b_world_time_only_rollback'
        assert request.world_control.pause is False
        assert request.world_control.reset.time_only is True
        assert request.world_control.reset.all is False
        assert request.world_control.reset.model_only is False
        assert before_submit is not None
        before_submit(321)
        worker._r07b_rollback_observed = {
            'request_baseline_ns':200,'request_started_ns':321,
            'delta_ns':-200,'observed_steady_ns':322}
        return response
    worker.call = fake_call
    async def fake_until(predicate, **kwargs):
        assert kwargs['phase'] == 'R07b ROS clock rollback event'
        assert kwargs['expected_native_fault_flags'] == r07b_post_rollback_fault_flags()
        return predicate()
    worker.until = fake_until
    before, after, jump = asyncio.run(worker.reset_world_time_only(timeout_s=1.0))
    assert (before, after) == (200, 330)
    assert jump['delta_ns'] == -200
    assert [event[0] for event in events] == [
        'B23_R07B_CLOCK_ROLLBACK_OBSERVED','B23_R07B_TIME_ONLY_RESET']
    assert events[1][1]['response_success'] is True
    assert 'response_pause' not in events[1][1]


def test_r07b_rollback_disposition_requires_post_rollback_native_clock_fault():
    from mecanum_nav_rl.runtime_simulation.b23_runner import (
        r07b_post_rollback_backend_disposition,
        r07b_post_rollback_fault_flags,
        wait_r07b_post_rollback_backend_disposition,
    )
    from mecanum_nav_rl_interfaces.msg import SimulationContactState
    old_id = 101
    state = NS(backend_instance_id=old_id, session_id='r07b-session',
        config_hash='a'*64, status_sequence=8, physics_iteration=50,
        fault_flags=SimulationContactState.FAULT_CLOCK,
        local_zero_override=True, actuator_inhibited=True)
    io = NS(descriptor={'backend_instance_id':old_id,'session_id':'r07b-session',
        'config_hash':'a'*64}, ingress=NS(backend_state=state,
        backend_received_ns=1_999), _r07b_replacement_backend_statuses=[])
    # A CLOCK fault status that predates the observed rollback cannot authorize QUERY.
    assert r07b_post_rollback_backend_disposition(io,
        old_backend_instance_id=old_id, rollback_observed_ns=2_000) is None
    io.ingress.backend_received_ns = 2_001
    disposition = r07b_post_rollback_backend_disposition(io,
        old_backend_instance_id=old_id, rollback_observed_ns=2_000)
    assert disposition == {
        'kind':'pinned_backend_clock_fault','backend_instance_id':old_id,
        'status_sequence':8,'physics_iteration':50,
        'fault_flags':SimulationContactState.FAULT_CLOCK,
        'local_zero_override':True,'actuator_inhibited':True,'received_ns':2_001}
    io.ingress.backend_received_ns = 2_002
    io.ingress.backend_state.fault_flags = 0
    assert r07b_post_rollback_backend_disposition(io,
        old_backend_instance_id=old_id, rollback_observed_ns=2_000) is None
    io.ingress.backend_state.fault_flags = (
        SimulationContactState.FAULT_CLOCK
        | SimulationContactState.FAULT_CONTACT_COVERAGE
        | SimulationContactState.FAULT_COMMAND_STALE
        | SimulationContactState.FAULT_COMMAND_SEQUENCE
        | SimulationContactState.FAULT_CONTEXT)
    assert io.ingress.backend_state.fault_flags in r07b_post_rollback_fault_flags()
    assert r07b_post_rollback_backend_disposition(io,
        old_backend_instance_id=old_id, rollback_observed_ns=2_000)['fault_flags'] == 87
    io.ingress.backend_state.fault_flags |= 128
    assert r07b_post_rollback_backend_disposition(io,
        old_backend_instance_id=old_id, rollback_observed_ns=2_000) is None
    io.ingress.backend_state.fault_flags = 87
    async def fake_until(predicate, **kwargs):
        assert kwargs == {'deadline_ns':3_000,
            'phase':'R07b native post-rollback disposition',
            'expected_native_fault_flags':r07b_post_rollback_fault_flags()}
        return predicate()
    io.until = fake_until
    waited = asyncio.run(wait_r07b_post_rollback_backend_disposition(io,
        old_backend_instance_id=old_id, rollback_observed_ns=2_000,
        deadline_ns=3_000))
    assert waited['fault_flags'] == 87 and waited['local_zero_override']


def test_r07b_rollback_disposition_accepts_only_bound_replacement_zero_status():
    from mecanum_nav_rl.runtime_simulation.b23_runner import r07b_post_rollback_backend_disposition
    io = NS(descriptor={'backend_instance_id':101,'session_id':'r07b-session',
        'config_hash':'a'*64}, ingress=NS(backend_state=None,
        backend_received_ns=-1), _r07b_replacement_backend_statuses=[{
            'backend_instance_id':202,'session_id':'r07b-session','config_hash':'a'*64,
            'status_sequence':4,'physics_iteration':9,'fault_flags':272,
            'local_zero_override':True,'actuator_inhibited':True,'received_ns':3_001}])
    got = r07b_post_rollback_backend_disposition(io,
        old_backend_instance_id=101, rollback_observed_ns=3_000)
    assert got['kind'] == 'replacement_backend'
    assert got['backend_instance_id'] == 202
    assert got['fault_flags'] == 272
    io._r07b_replacement_backend_statuses[0]['session_id'] = 'other-session'
    assert r07b_post_rollback_backend_disposition(io,
        old_backend_instance_id=101, rollback_observed_ns=3_000) is None


def test_r07b_verifier_requires_exact_rollback_and_both_queries_revoked():
    from mecanum_nav_rl_interfaces.srv import LocalTrainingBackendControl as Control
    original = NS(request_bytes=b'original-query',
        response_bytes=b'verified-query',
        request=NS(operation=Control.Request.OP_VERIFY_CONTACT_CAPABILITY),
        response=NS(contact_capability_state=Control.Response.CAPABILITY_VERIFIED))
    def revoked(request_bytes=b'original-query'):
        return NS(request_bytes=request_bytes, response_bytes=b'revoked-query',
            request=NS(operation=Control.Request.OP_VERIFY_CONTACT_CAPABILITY),
            response=NS(result=Control.Response.RESULT_REJECTED,
                reason_code=Control.Response.REASON_CONTACT_PROBE_FAILED,
                contact_capability_state=Control.Response.CAPABILITY_FAILED,
                proof_backend_instance_id=0, proof_session_id='', proof_config_hash='',
                proof_asset_manifest_sha256=''))
    inhibit = NS(request=NS(operation=Control.Request.OP_INHIBIT, request_sequence=7),
        response=NS(result=Control.Response.RESULT_APPLIED,
            reason_code=Control.Response.REASON_NONE, applied_binding_revision=3))
    result = verify_r07b_revocation(response=revoked().response,
        original_proof=original, sim_before_ns=900, sim_after_ns=930,
        sim_time_jump_delta_ns=-900,
        replay_ack=revoked(), fresh_ack=revoked(b'new-query'), inhibit_ack=inhibit)
    assert result['query_replay_revoked'] and result['fresh_query_revoked']
    assert result['simulation_time_jump_delta_ns'] == -900
    with pytest.raises(RuntimeError, match='replayed QUERY exposed proof'):
        stale_response = NS(result=Control.Response.RESULT_APPLIED,
            reason_code=Control.Response.REASON_NONE,
            contact_capability_state=Control.Response.CAPABILITY_VERIFIED,
            proof_backend_instance_id=8, proof_session_id='session',
            proof_config_hash='a'*64, proof_asset_manifest_sha256='b'*64)
        verify_r07b_revocation(response=original.response, original_proof=original,
            sim_before_ns=900, sim_after_ns=930, sim_time_jump_delta_ns=-900,
            replay_ack=NS(**{**revoked().__dict__, 'response_bytes':b'verified-query',
                'response':stale_response}), fresh_ack=revoked(), inhibit_ack=inhibit)


def test_r07b_worker_clock_monitor_keeps_packet_armed_window_until_native_disposition():
    worker = object.__new__(TrainingWorkerIO)
    worker.stop_requested = False
    worker.abort_requested = None
    worker.pump_error = None
    worker.deadline_ns = 1000
    worker.now = lambda: 20
    worker.ros_now = lambda: 5
    worker.last_clock_ns = 10
    worker.last_clock_advance_ns = 10
    worker.expected_paused = False
    worker._r07b_rollback_pending_before_ns = 15
    worker._r07b_request_started_ns = 15
    worker._r07b_rollback_observed = None
    events = []
    worker.emit = lambda kind, facts: events.append((kind, facts))
    worker.ingress = NS(fault=None, backend_state=None)
    worker._on_r07b_clock_jump(NS(delta=NS(nanoseconds=-5)))
    worker.check()
    assert worker._r07b_rollback_observed == {
        'request_baseline_ns':15,'request_started_ns':15,
        'delta_ns':-5,'observed_steady_ns':20}
    assert worker._r07b_rollback_pending_before_ns == 15
    worker.ros_now = lambda: 4
    worker.check()
    assert worker.last_clock_ns == 4
    assert worker._r07b_rollback_pending_before_ns == 15
    assert events[-1][0] == 'B23_R07B_AUTHORIZED_CLOCK_ROLLBACK_SAMPLE'
    worker._r07b_rollback_pending_before_ns = None
    worker.ros_now = lambda: 4
    with pytest.raises(RuntimeError, match='ROS clock rolled backward'):
        worker.last_clock_ns = 5
        worker.check()


def test_r07b_clock_jump_threshold_matches_jazzy_backward_duration_contract():
    from rclpy.clock import JumpThreshold
    from rclpy.duration import Duration

    threshold = JumpThreshold(min_forward=None,
        min_backward=Duration(nanoseconds=-1), on_clock_change=False)
    assert threshold.min_backward.nanoseconds == -1


def test_owned_restart_request_is_pinned_to_run_case_role_and_exact_identity():
    identity = {'pid':101,'uid':1000,'start_ticks':77,'argv':['gz','sim'],
        'pgid':101,'sid':101}
    request = {'schema':'b23_owned_restart_request/v1','run_id':'B23_R07C_TEST',
        'invocation_id':'a'*32,'case':'R07c','operation':'restart_owned_process',
        'target_role':'server','identity':identity}
    assert verify_owned_restart_request(request, run_id='B23_R07C_TEST',
        invocation_id='a'*32, case='R07c', role='server',
        process_identity_record=identity)
    for changes in ({'invocation_id':'b'*32}, {'target_role':'final'},
                    {'identity':dict(identity, start_ticks=78)},
                    {'case':'R07d'}):
        with pytest.raises(ValueError, match='identity mismatch|not authorized'):
            verify_owned_restart_request({**request, **changes}, run_id='B23_R07C_TEST',
                invocation_id='a'*32, case='R07c', role='server',
                process_identity_record=identity)


def test_owned_restart_request_ignores_mutable_proc_snapshot_but_pins_identity_tuple():
    identity = {'pid':101,'uid':1000,'start_ticks':77,
        'argv':['/usr/bin/gz','sim','--headless-rendering'],
        'pgid':101,'sid':101,'state':'R','ppid':90,
        'raw_hex':{'stat':'aa','status':'bb','cmdline':'cc','cgroup':'dd'}}
    request = {'schema':'b23_owned_restart_request/v1','run_id':'B23_R07C_TEST',
        'invocation_id':'a'*32,'case':'R07c','operation':'restart_owned_process',
        'target_role':'server','identity':identity}
    current = {**identity,'state':'S','ppid':99,
        'raw_hex':{'stat':'11','status':'22','cmdline':'cc','cgroup':'ee'}}
    assert verify_owned_restart_request(request, run_id='B23_R07C_TEST',
        invocation_id='a'*32, case='R07c', role='server',
        process_identity_record=current)
    for field, value in (('pid',102),('uid',1001),('start_ticks',78),
                         ('argv',['/usr/bin/gz','sim','different']),
                         ('pgid',102),('sid',102)):
        changed = {**current,field:value}
        with pytest.raises(ValueError, match='identity mismatch'):
            verify_owned_restart_request(request, run_id='B23_R07C_TEST',
                invocation_id='a'*32, case='R07c', role='server',
                process_identity_record=changed)


def _owned_restart_ack_test_io(tmp_path, identity, response_identity,
        *, group_absent=True, exit_status=0):
    import asyncio
    import hashlib
    import json
    from mecanum_nav_rl.runtime_simulation.b23_runner import TrainingWorkerIO

    tmp_path.mkdir(parents=True, exist_ok=True)
    request_path = tmp_path/'restart-request.json'
    response_path = tmp_path/'restart-response.json'
    io = object.__new__(TrainingWorkerIO)
    io.descriptor = {
        'run_id':'B23_R07C_RESPONSE_BINDING', 'invocation_id':'a'*32,
        'server_identity':identity, 'server_leader_pid':101,
        'backend_instance_id':11,
        'owned_restart_request_path':str(request_path),
        'owned_restart_response_path':str(response_path),
    }
    io.now = lambda:100
    io.emit = lambda *_args, **_kwargs: None
    io.deadline_ns = 1000
    io._r07c_restart_started_ns = None
    io._r07c_restart_clock_phase = 'idle'
    io._r07c_clock_rollback_observed = False

    async def until(predicate, *, deadline_ns, phase):
        assert deadline_ns == 1000
        assert phase == 'R07c owned process restart ACK'
        request = json.loads(request_path.read_bytes())
        response_path.write_text(json.dumps({
            'schema':'b23_owned_restart_response/v1',
            'run_id':request['run_id'],
            'invocation_id':request['invocation_id'],
            'case':'R07c', 'target_role':'server',
            'request_sha256':hashlib.sha256(request_path.read_bytes()).hexdigest(),
            'old_process':{'identity':response_identity,'pid':101,
                           'exit_status':exit_status,'group_absent':group_absent},
            'replacement':{'pid':202,'backend_instance_id':22},
            'completed_ns':200,
        }))
        return predicate()

    io.until = until
    return io


def test_owned_restart_ack_accepts_changed_mutable_proc_snapshot(tmp_path):
    """A process may change state/proc metadata while retaining its identity."""
    import asyncio
    from mecanum_nav_rl.runtime_simulation.b23_runner import TrainingWorkerIO

    identity = {
        'pid':101, 'uid':1000, 'start_ticks':77, 'pgid':101, 'sid':101,
        'argv':['gz', 'sim', '--headless-rendering'], 'state':'S',
        'ppid':90, 'raw_hex':{'stat':'aa','status':'bb','cmdline':'cc','cgroup':'dd'},
    }
    response_identity = {
        **identity, 'state':'Z', 'ppid':1,
        'raw_hex':{'stat':'11','status':'22','cmdline':'cc','cgroup':'ee'},
    }
    io = _owned_restart_ack_test_io(tmp_path, identity, response_identity)
    response = asyncio.run(io.request_owned_restart(case='R07c', target_role='server'))
    assert response['old_process']['identity']['pid'] == 101
    assert response['old_process']['identity']['start_ticks'] == 77
    assert response['old_process']['identity']['state'] == 'Z'


def test_owned_restart_ack_rejects_changed_identity_or_live_group(tmp_path):
    """A replacement ACK must retain identity and prove the old group absent."""
    import asyncio
    import pytest

    identity = {
        'pid':101, 'uid':1000, 'start_ticks':77, 'pgid':101, 'sid':101,
        'argv':['gz', 'sim', '--headless-rendering'], 'state':'S',
        'ppid':90, 'raw_hex':{'stat':'aa','status':'bb','cmdline':'cc','cgroup':'dd'},
    }
    bad_cases = (
        ({**identity, 'start_ticks':78}, True),
        (identity, False),
    )
    for index, (response_identity, group_absent) in enumerate(bad_cases):
        io = _owned_restart_ack_test_io(
            tmp_path/str(index), identity, response_identity,
            group_absent=group_absent,
        )
        with pytest.raises(RuntimeError, match='owned restart response binding mismatch'):
            asyncio.run(io.request_owned_restart(case='R07c', target_role='server'))


def test_r07c_owned_backend_restart_requires_new_identity_old_rejection_and_inhibit():
    from mecanum_nav_rl_interfaces.srv import LocalTrainingBackendControl as Control
    old_id, new_id = 11, 22
    original = NS(response=NS(contact_capability_state=Control.Response.CAPABILITY_VERIFIED))
    old_rejection = NS(request=NS(operation=Control.Request.OP_INHIBIT), response=NS(
        result=Control.Response.RESULT_REJECTED,
        reason_code=Control.Response.REASON_IDENTITY_MISMATCH,
        backend_instance_id=new_id))
    query = NS(request=NS(operation=Control.Request.OP_VERIFY_CONTACT_CAPABILITY), response=NS(
        result=Control.Response.RESULT_REJECTED,
        reason_code=Control.Response.REASON_CONTACT_PROBE_NOT_READY,
        contact_capability_state=Control.Response.CAPABILITY_FAILED,
        proof_backend_instance_id=0,proof_session_id='',proof_config_hash='',
        proof_asset_manifest_sha256=''))
    inhibit = NS(request=NS(operation=Control.Request.OP_INHIBIT), response=NS(
        result=Control.Response.RESULT_APPLIED,reason_code=Control.Response.REASON_NONE))
    status = {'backend_instance_id':new_id,'local_zero_override':True,
        'actuator_inhibited':True,'fault_flags':0}
    result = verify_r07c_backend_restart(original_proof=original,
        old_backend_instance_id=old_id, old_process={'pid':101,'group_absent':True},
        replacement={'pid':202,'backend_instance_id':new_id},
        old_identity_rejection=old_rejection, query_ack=query,
        inhibit_ack=inhibit, replacement_status=status)
    assert result['backend_restarted'] is True
    assert result['contact_proof_not_inherited'] is True
    assert result['replacement_inhibit_applied'] is True
    with pytest.raises(RuntimeError, match='did not remain natively inhibited'):
        verify_r07c_backend_restart(original_proof=original,
            old_backend_instance_id=old_id, old_process={'pid':101,'group_absent':True},
            replacement={'pid':202,'backend_instance_id':new_id},
            old_identity_rejection=old_rejection, query_ack=query,
            inhibit_ack=inhibit, replacement_status={**status,'local_zero_override':False})
    with pytest.raises(RuntimeError, match='old backend control'):
        verify_r07c_backend_restart(original_proof=original,
            old_backend_instance_id=old_id, old_process={'pid':101,'group_absent':True},
            replacement={'pid':202,'backend_instance_id':new_id},
            old_identity_rejection=NS(**{**old_rejection.__dict__,'response':NS(
                result=Control.Response.RESULT_APPLIED,
                reason_code=Control.Response.REASON_NONE,backend_instance_id=old_id)}),
            query_ack=query,inhibit_ack=inhibit,replacement_status=status)


def test_r07c_worker_finalization_uses_verified_replacement_backend():
    """R07c's final cleanup must inhibit the replacement, not stale control."""
    import asyncio
    from mecanum_nav_rl.runtime_simulation.b23_runner import TrainingWorkerIO

    calls = []
    class Control:
        def __init__(self, name, backend_instance_id):
            self.name = name
            self.identity = NS(backend_instance_id=backend_instance_id)
            self.owned_calls = []
        async def inhibit(self, *, deadline_ns): calls.append((self.name, deadline_ns))
        def cancel_pending_calls(self): pass
    class Gate:
        def set_policy_hold(self, value): pass
        def set_stream_enabled(self, value): pass
    class Ingress:
        def inhibit(self): pass
        def pause_admission_publication(self): pass
    io = TrainingWorkerIO.__new__(TrainingWorkerIO)
    io.safety = NS(local_training=Gate())
    io.ingress = Ingress()
    io.subscriptions = []
    io.pump_task = None
    io.calls = []
    io.control = Control('stale', 11)
    io._r07b_cleanup_control = None
    replacement = Control('replacement', 22)
    io.pin_replacement_backend_for_cleanup(replacement, 22)
    with pytest.raises(RuntimeError, match='identity mismatch'):
        io.pin_replacement_backend_for_cleanup(Control('wrong', 33), 22)
    io.now = lambda: 100
    io.close_context = lambda: []
    io.emit = lambda *args: None
    io.cleanup_errors = ()
    io.deadline_ns = 1_000
    assert asyncio.run(io.stop(deadline_ns=1_000)) is True
    assert [name for name, _ in calls] == ['replacement']


def test_r07d_establishes_real_episode_before_native_inhibited_drain():
    """Production helper resets noisy lifecycle before waiting for native input."""
    calls = []

    class IO:
        def __init__(self):
            self.deadline_ns = 9_000_000_000
            self.ingress = NS(_noise_ready=False, lifecycle=None)
        async def reset_episode(self, b1, *, seed, target, paused_hold_s):
            calls.append(('reset', b1, seed, target, paused_hold_s))
            self.ingress._noise_ready = True
            self.ingress.lifecycle = NS(episode_generation=1, reset_epoch=1,
                runtime_generation=1)
        async def inhibit_and_drain(self, *, deadline_ns):
            calls.append(('drain', deadline_ns))
            assert self.ingress._noise_ready is True
            assert self.ingress.lifecycle.episode_generation == 1
            self.ingress.last_published_sample_sequence = 7
            return 7
        async def freeze_admission(self, *, deadline_ns):
            calls.append(('freeze_admission', deadline_ns,
                self.ingress.last_published_sample_sequence))
        def emit(self, event, facts):
            calls.append((event, facts))
        def now(self):
            return 123

    packet = {'episode_seeds':[2026102900],
        'reset_target':{'x_m':0.0,'y_m':0.0,'z_m':0.1,'yaw_rad':0.0}}
    io = IO()
    result = asyncio.run(prepare_r07d_final_publisher_restart(io, object(), packet))
    assert result == 7
    assert calls[0][0] == 'reset'
    assert calls[0][2] == 2026102900
    assert calls[0][3].x_m == 0.0
    assert calls[0][4] == .250
    assert calls[1] == ('B23_R07D_ACTIVE_CONTEXT_READY', {
        'episode_generation':1,'reset_epoch':1,'runtime_generation':1,'steady_ns':123})
    assert calls[2] == ('drain', io.deadline_ns)
    assert calls[3] == ('freeze_admission', io.deadline_ns, 7)


def test_r07d_parent_pins_initial_final_instance_for_owned_restart():
    descriptor = {'run_id':'B23_R07D_TEST','invocation_id':'a'*32}
    boot = {'run_id':'B23_R07D_TEST','invocation_id':'a'*32,
        'publisher_instance_id':77,'identity':{'pid':101}}
    assert pin_initial_final_publisher_identity(descriptor, boot, 101) == 77
    assert descriptor['final_publisher_instance_id'] == 77
    assert descriptor['final_publisher_pid'] == 101
    with pytest.raises(RuntimeError, match='cannot be pinned'):
        pin_initial_final_publisher_identity(descriptor, {**boot,
            'publisher_instance_id':78}, 102)


def test_worker_waits_for_backend_service_before_control_rpc():
    import asyncio
    from mecanum_nav_rl.runtime_simulation.b23_runner import TrainingWorkerIO

    clock = {'ns':100}
    events = []
    class Client:
        def __init__(self, ready_after): self.calls, self.ready_after = 0, ready_after
        def service_is_ready(self):
            self.calls += 1
            return self.ready_after is not None and self.calls >= self.ready_after
    class PauseControl:
        async def __call__(self, seconds): clock['ns'] += int(seconds * 1e9)
    def io_for(client):
        io = TrainingWorkerIO.__new__(TrainingWorkerIO)
        io.deadline_ns = 100_000_000
        io.now = lambda: clock['ns']
        io.pause = PauseControl()
        io.check = lambda **_kwargs: None
        io.emit = lambda name, facts: events.append((name, facts))
        return io

    ready_client = Client(3)
    control = NS(_port=NS(_client=ready_client))
    reached = asyncio.run(io_for(ready_client).wait_backend_control_ready(
        control, timeout_ns=20_000_000, phase='fake replacement service'))
    assert ready_client.calls == 3
    assert reached == clock['ns']
    assert events[-1][0] == 'BACKEND_CONTROL_SERVICE_READY'
    assert events[-1][1]['phase'] == 'fake replacement service'

    clock['ns'] = 100
    unavailable = Client(None)
    with pytest.raises(TimeoutError, match='fake unavailable service: deadline expired'):
        asyncio.run(io_for(unavailable).wait_backend_control_ready(
            NS(_port=NS(_client=unavailable)), timeout_ns=5_000_000,
            phase='fake unavailable service'))
    with pytest.raises(RuntimeError, match='readiness API unavailable'):
        asyncio.run(io_for(object()).wait_backend_control_ready(
            NS(_port=object()), timeout_ns=5_000_000, phase='missing API'))


def test_contact_start_waits_for_all_native_probe_services_within_contact_budget():
    import asyncio
    import inspect
    from mecanum_nav_rl.runtime_simulation.b23_runner import TrainingWorkerIO

    clock = {'ns':100}
    events = []
    class Client:
        def __init__(self, ready_after): self.calls, self.ready_after = 0, ready_after
        def service_is_ready(self):
            self.calls += 1
            return self.ready_after is not None and self.calls >= self.ready_after
    class PauseControl:
        async def __call__(self, seconds): clock['ns'] += int(seconds * 1e9)

    io = TrainingWorkerIO.__new__(TrainingWorkerIO)
    io.deadline_ns = 100_000_000
    io.now = lambda: clock['ns']
    io.pause = PauseControl()
    io.check = lambda **_kwargs: None
    io.emit = lambda name, facts: events.append((name, facts))
    io.probe_spawn_client = Client(1)
    io.pose_client = Client(2)
    io.probe_remove_client = Client(3)

    reached = asyncio.run(io.wait_contact_probe_services_ready(deadline_ns=20_000_000))
    assert reached == clock['ns']
    assert [io.probe_spawn_client.calls, io.pose_client.calls,
        io.probe_remove_client.calls] == [4, 4, 3]
    assert events[0][0] == 'CONTACT_PROBE_SERVICE_READINESS_WAIT'
    assert events[-1] == ('CONTACT_PROBE_SERVICES_READY', {'services':[
        'create','remove','set_pose'], 'steady_ns':clock['ns']})

    clock['ns'] = 100
    io.probe_remove_client = Client(None)
    with pytest.raises(TimeoutError, match='contact probe Gazebo services readiness: deadline expired'):
        asyncio.run(io.wait_contact_probe_services_ready(deadline_ns=5_000_000))

    method = ast.parse(textwrap.dedent(inspect.getsource(TrainingWorkerIO.contact_capability)))
    calls = sorted((node for node in ast.walk(method) if isinstance(node, ast.Await)
        and isinstance(node.value, ast.Call)), key=lambda node: node.lineno)
    wait_index = next(i for i, node in enumerate(calls)
        if isinstance(node.value.func, ast.Attribute)
        and node.value.func.attr == 'wait_contact_probe_services_ready')
    start_index = next(i for i, node in enumerate(calls)
        if isinstance(node.value.func, ast.Attribute)
        and node.value.func.attr == 'transact'
        and any(isinstance(arg, ast.Attribute) and arg.attr == 'OP_VERIFY_CONTACT_CAPABILITY'
            for arg in node.value.args))
    assert wait_index < start_index


def test_r07d_final_restart_requires_reaped_old_and_unbound_zero_replacement():
    from mecanum_nav_rl_interfaces.srv import LocalTrainingBackendControl as Control
    from mecanum_nav_rl_interfaces.msg import SimulationContactState
    inhibit = NS(request=NS(operation=Control.Request.OP_INHIBIT), response=NS(
        result=Control.Response.RESULT_APPLIED))
    old = {'pid':303,'group_absent':True}
    replacement = {'pid':404,'publisher_instance_id':55,'binding_ack_exists':False}
    backend = {'local_zero_override':True,'actuator_inhibited':True,'fault_flags':0}
    result = verify_r07d_final_publisher_restart(old_publisher_instance_id=44,
        old_process=old,replacement=replacement,backend_status=backend,
        inhibit_ack=inhibit,new_receipts=[])
    assert result['replacement_unbound'] is True
    assert result['native_zero_inhibited'] is True
    assert result['native_fault_flags'] == 0
    expected_watchdog = verify_r07d_final_publisher_restart(
        old_publisher_instance_id=44,old_process=old,replacement=replacement,
        backend_status={**backend,'fault_flags':SimulationContactState.FAULT_COMMAND_STALE},
        inhibit_ack=inhibit,new_receipts=[])
    assert expected_watchdog['native_fault_flags'] == SimulationContactState.FAULT_COMMAND_STALE
    expected_gate_invalidation = verify_r07d_final_publisher_restart(
        old_publisher_instance_id=44,old_process=old,replacement=replacement,
        backend_status={**backend,'fault_flags':(
            SimulationContactState.FAULT_COMMAND_SEQUENCE
            | SimulationContactState.FAULT_COMMAND_STALE)},
        inhibit_ack=inhibit,new_receipts=[])
    assert expected_gate_invalidation['native_fault_flags'] == 6
    with pytest.raises(RuntimeError, match='replacement/binding boundary'):
        verify_r07d_final_publisher_restart(old_publisher_instance_id=44,
            old_process=old,replacement={**replacement,'publisher_instance_id':44},
            backend_status=backend,inhibit_ack=inhibit,new_receipts=[])
    with pytest.raises(RuntimeError, match='zero/inhibit'):
        verify_r07d_final_publisher_restart(old_publisher_instance_id=44,
            old_process=old,replacement=replacement,
            backend_status={**backend,'actuator_inhibited':False},
            inhibit_ack=inhibit,new_receipts=[])
    with pytest.raises(RuntimeError, match='zero/inhibit'):
        verify_r07d_final_publisher_restart(old_publisher_instance_id=44,
            old_process=old,replacement=replacement,
            backend_status={**backend,'fault_flags':SimulationContactState.FAULT_COMMAND_SEQUENCE},
            inhibit_ack=inhibit,new_receipts=[])
    with pytest.raises(RuntimeError, match='zero/inhibit'):
        verify_r07d_final_publisher_restart(old_publisher_instance_id=44,
            old_process=old,replacement=replacement,
            backend_status={**backend,'fault_flags':(
                SimulationContactState.FAULT_CONTEXT
                | SimulationContactState.FAULT_COMMAND_STALE)},
            inhibit_ack=inhibit,new_receipts=[])


def test_r07d_restart_poll_accepts_only_stale_and_exact_gate_invalidation(tmp_path, monkeypatch):
    import asyncio
    import hashlib
    import json
    import mecanum_nav_rl.runtime_simulation.b23_runner as runner
    from mecanum_nav_rl_interfaces.msg import SimulationContactState

    identity = {'pid':101,'uid':1000,'start_ticks':77,'pgid':101,'sid':101,
        'argv':['python','final','--descriptor','/run/final.json']}
    monkeypatch.setattr(runner,'process_identity',lambda _pid: identity)
    request_path=tmp_path/'restart-request.json'; response_path=tmp_path/'restart-response.json'
    io=object.__new__(runner.TrainingWorkerIO)
    io.descriptor={'run_id':'B23_R07D_FLAGS','invocation_id':'a'*32,
        'final_publisher_pid':101,'final_publisher_instance_id':44,
        'owned_restart_request_path':str(request_path),
        'owned_restart_response_path':str(response_path)}
    io.now=lambda:100; io.emit=lambda *_args,**_kwargs:None; io.deadline_ns=1000
    async def fake_until(predicate,*,deadline_ns,phase,expected_native_fault_flags=None):
        assert deadline_ns==1000 and phase=='R07d owned process restart ACK'
        assert expected_native_fault_flags==(SimulationContactState.FAULT_COMMAND_STALE,
            SimulationContactState.FAULT_COMMAND_SEQUENCE|SimulationContactState.FAULT_COMMAND_STALE)
        request=json.loads(request_path.read_bytes())
        response_path.write_text(json.dumps({'schema':'b23_owned_restart_response/v1',
            'run_id':request['run_id'],'invocation_id':request['invocation_id'],
            'case':'R07d','target_role':'final',
            'request_sha256':hashlib.sha256(request_path.read_bytes()).hexdigest(),
            'old_process':{'identity':identity,'pid':101,'exit_status':0,'group_absent':True},
            'replacement':{'pid':202,'publisher_instance_id':55},'completed_ns':200}))
        return predicate()
    io.until=fake_until
    response=asyncio.run(io.request_owned_restart(case='R07d',target_role='final'))
    assert response['old_process']['group_absent'] is True
    assert runner.r07d_restart_fault_flags()==(SimulationContactState.FAULT_COMMAND_STALE,
        SimulationContactState.FAULT_COMMAND_SEQUENCE|SimulationContactState.FAULT_COMMAND_STALE)


def test_r07d_post_restart_zero_uses_ingress_receive_timestamp_after_inhibit_ack():
    from mecanum_nav_rl.runtime_simulation.b23_runner import r07d_post_restart_zero_status
    ack=NS(observed_steady_ns=100)
    state=NS(local_zero_override=True,actuator_inhibited=True)
    ingress=NS(backend_state=state,backend_received_ns=99)
    assert r07d_post_restart_zero_status(ingress,ack) is None
    ingress.backend_received_ns=101
    assert r07d_post_restart_zero_status(ingress,ack) is state
    ingress.backend_received_ns=None
    assert r07d_post_restart_zero_status(ingress,ack) is None
    ingress.backend_received_ns=102; state.actuator_inhibited=False
    assert r07d_post_restart_zero_status(ingress,ack) is None


def test_r07d_backend_status_record_uses_ingress_timestamp_not_ros_message_field():
    from mecanum_nav_rl.runtime_simulation.b23_runner import r07d_backend_status_record
    from mecanum_nav_rl_interfaces.msg import SimulationContactState

    state = SimulationContactState()
    assert not hasattr(state, 'received_steady_ns')
    state.backend_instance_id = 19
    state.local_zero_override = True
    state.actuator_inhibited = True
    state.fault_flags = 6
    state.status_sequence = 42
    record = r07d_backend_status_record(state, 123456789)
    assert record == {'backend_instance_id':19,'local_zero_override':True,
        'actuator_inhibited':True,'fault_flags':6,'status_sequence':42,
        'received_ns':123456789}
    with pytest.raises(ValueError, match='ingress receive timestamp'):
        r07d_backend_status_record(state, None)


def test_r07d_process_identity_ignores_volatile_proc_state_but_pins_stable_fields():
    expected = {'pid':41,'uid':1000,'ppid':8,'pgid':41,'sid':41,'start_ticks':900,
        'argv':['python','final','--descriptor','/run/final.json'],'state':'S',
        'raw_hex':{'cmdline':'6172677600','cgroup':'2f736572766963650a',
            'stat':'old-stat-snapshot','status':'old-status-snapshot'}}
    observed = {**expected,'state':'R','raw_hex':{
        **expected['raw_hex'],'stat':'new-stat-snapshot','status':'new-status-snapshot'}}
    assert same_process_identity(expected, observed)
    for changes in (
        {'start_ticks':901}, {'uid':1001}, {'pgid':99}, {'sid':99},
        {'argv':['python','other']},
    ):
        assert not same_process_identity(expected, {**observed, **changes})
    changed_cgroup = {**observed,'raw_hex':{**observed['raw_hex'],'cgroup':'2f6f746865720a'}}
    assert not same_process_identity(expected, changed_cgroup)


def test_r07b_backend_restart_requires_old_identity_rejection_new_inhibit_and_proof_free_query():
    from mecanum_nav_rl_interfaces.srv import LocalTrainingBackendControl as Control
    old_id, new_id = 101, 202
    session, config, assets = 'session-r07b', 'a'*64, 'b'*64
    original = NS(request=NS(session_id=session), response=NS(
        contact_capability_state=Control.Response.CAPABILITY_VERIFIED), request_bytes=b'original-query')
    old_rejection = NS(
        request=NS(operation=Control.Request.OP_INHIBIT,
            expected_backend_instance_id=old_id, session_id=session,
            request_sequence=10, config_hash=config),
        response=NS(result=Control.Response.RESULT_REJECTED,
            reason_code=Control.Response.REASON_IDENTITY_MISMATCH,
            backend_instance_id=new_id, request_sequence=10))
    inhibit = NS(observed_steady_ns=400, request=NS(
        operation=Control.Request.OP_INHIBIT, expected_backend_instance_id=new_id,
        session_id=session, request_sequence=1), response=NS(
            result=Control.Response.RESULT_APPLIED, reason_code=Control.Response.REASON_NONE,
            backend_instance_id=new_id, request_sequence=1,
            applied_binding_revision=1,
            contact_capability_state=Control.Response.CAPABILITY_FAILED,
            proof_backend_instance_id=0, proof_session_id=''))
    fresh_query = NS(request=NS(operation=Control.Request.OP_VERIFY_CONTACT_CAPABILITY,
            probe_action=Control.Request.PROBE_ACTION_QUERY,
            expected_backend_instance_id=new_id, session_id=session, request_sequence=2),
        response=NS(result=Control.Response.RESULT_REJECTED,
            reason_code=Control.Response.REASON_CONTACT_PROBE_NOT_READY,
            backend_instance_id=new_id, request_sequence=2,
            contact_capability_state=Control.Response.CAPABILITY_FAILED,
            proof_backend_instance_id=0, proof_session_id='',
            proof_config_hash='', proof_asset_manifest_sha256=''))
    status = {'backend_instance_id':new_id,'session_id':session,'config_hash':config,
        'status_sequence':12,'physics_iteration':34,'stamp_ns':340_000_000,
        'fault_flags':16,'local_zero_override':True,'actuator_inhibited':True,
        'received_ns':401,'wire_sha256':'c'*64}
    result = verify_r07b_backend_restart(original_proof=original,
        sim_time_jump_delta_ns=-350_000_000, replay_error=TimeoutError('service vanished'),
        replay_identity_ack=None,
        replacement_ack=old_rejection, inhibit_ack=inhibit, fresh_ack=fresh_query,
        replacement_status=status, old_backend_instance_id=old_id)
    assert result['backend_restarted'] is True
    assert result['old_query_replay_unavailable_due_backend_replacement'] is True
    assert result['replacement_backend_zero_status_confirmed'] is True
    assert result['new_backend_instance_id'] == new_id
    assert result['replacement_backend_fault_flags'] == 16
    assert result['replacement_backend_fault_flags_expected'] == (16, 272)

    # A SAFE_STOP receipt may cross the replacement's unbound interval. The
    # native backend rejects it with gate=missing, keeps local zero/inhibit,
    # and reports the additional queue fault. Both observed fail-closed masks
    # are valid; other fault bits remain rejected below.
    queue_fault_status = dict(status, fault_flags=272)
    queue_fault_result = verify_r07b_backend_restart(original_proof=original,
        sim_time_jump_delta_ns=-350_000_000, replay_error=TimeoutError('service vanished'),
        replay_identity_ack=None, replacement_ack=old_rejection,
        inhibit_ack=inhibit, fresh_ack=fresh_query,
        replacement_status=queue_fault_status, old_backend_instance_id=old_id)
    assert queue_fault_result['replacement_backend_fault_flags'] == 272

    stale_query = NS(**{**fresh_query.__dict__, 'response':NS(
        **{**fresh_query.response.__dict__,
           'result':Control.Response.RESULT_APPLIED,
           'reason_code':Control.Response.REASON_NONE,
           'contact_capability_state':Control.Response.CAPABILITY_VERIFIED,
           'proof_backend_instance_id':new_id,'proof_session_id':session,
           'proof_config_hash':config,'proof_asset_manifest_sha256':assets})})
    with pytest.raises(RuntimeError, match='replacement QUERY returned stale'):
        verify_r07b_backend_restart(original_proof=original,
            sim_time_jump_delta_ns=-350_000_000,
            replay_error=TimeoutError('service vanished'), replay_identity_ack=None,
            replacement_ack=old_rejection,
            inhibit_ack=inhibit, fresh_ack=stale_query, replacement_status=status,
            old_backend_instance_id=old_id)

    unconfirmed_zero = dict(status, local_zero_override=False)
    with pytest.raises(RuntimeError, match='expected fail-closed zero'):
        verify_r07b_backend_restart(original_proof=original,
            sim_time_jump_delta_ns=-350_000_000,
            replay_error=TimeoutError('service vanished'), replay_identity_ack=None,
            replacement_ack=old_rejection,
            inhibit_ack=inhibit, fresh_ack=fresh_query, replacement_status=unconfirmed_zero,
            old_backend_instance_id=old_id)

    unexpected_fault = dict(status, fault_flags=16 | 64)
    with pytest.raises(RuntimeError, match='expected fail-closed zero'):
        verify_r07b_backend_restart(original_proof=original,
            sim_time_jump_delta_ns=-350_000_000, replay_error=TimeoutError('service vanished'),
            replay_identity_ack=None, replacement_ack=old_rejection, inhibit_ack=inhibit,
            fresh_ack=fresh_query, replacement_status=unexpected_fault,
            old_backend_instance_id=old_id)

    unqualified_status = dict(status, fault_flags=0)
    with pytest.raises(RuntimeError, match='expected fail-closed zero'):
        verify_r07b_backend_restart(original_proof=original,
            sim_time_jump_delta_ns=-350_000_000, replay_error=TimeoutError('service vanished'),
            replay_identity_ack=None, replacement_ack=old_rejection, inhibit_ack=inhibit,
            fresh_ack=fresh_query, replacement_status=unqualified_status,
            old_backend_instance_id=old_id)


def test_r07b_backend_restart_accepts_only_exact_replay_identity_mismatch_ack():
    from mecanum_nav_rl_interfaces.srv import LocalTrainingBackendControl as Control
    from mecanum_nav_rl.runtime_simulation.local_training_coordinator import BackendControlError
    old_id, new_id, session = 101, 202, 'session-r07b'
    original = NS(request_bytes=b'exact-cdr', request=NS(
        operation=Control.Request.OP_VERIFY_CONTACT_CAPABILITY,
        probe_action=Control.Request.PROBE_ACTION_QUERY, request_sequence=8,
        session_id=session), response=NS(
            contact_capability_state=Control.Response.CAPABILITY_VERIFIED))
    rejected_replay = NS(request_bytes=b'exact-cdr', request=original.request,
        response=NS(backend_instance_id=new_id, request_sequence=8,
            result=Control.Response.RESULT_REJECTED,
            reason_code=Control.Response.REASON_IDENTITY_MISMATCH,
            contact_capability_state=Control.Response.CAPABILITY_INVALIDATED,
            proof_backend_instance_id=0, proof_session_id='', proof_config_hash='',
            proof_asset_manifest_sha256=''))
    error = BackendControlError('replay ACK identity/schema mismatch', rejected_replay)
    invalid_old_rejection = NS(request=NS(operation=Control.Request.OP_INHIBIT,
        expected_backend_instance_id=old_id, session_id=session, request_sequence=9),
        response=NS(backend_instance_id=old_id, result=Control.Response.RESULT_APPLIED,
            reason_code=Control.Response.REASON_NONE, request_sequence=9))
    # Any later replacement evidence is intentionally minimal here; the replay
    # mismatch must be validated before downstream replacement fields.
    with pytest.raises(RuntimeError, match='replacement backend identity'):
        verify_r07b_backend_restart(original_proof=original,
            sim_time_jump_delta_ns=-1, replay_error=error,
            replay_identity_ack=rejected_replay, replacement_ack=invalid_old_rejection, inhibit_ack=NS(),
            fresh_ack=NS(), replacement_status={}, old_backend_instance_id=old_id)
    altered = NS(**{**rejected_replay.__dict__, 'request_bytes':b'other-cdr'})
    with pytest.raises(RuntimeError, match='exact QUERY replay'):
        verify_r07b_backend_restart(original_proof=original,
            sim_time_jump_delta_ns=-1, replay_error=error,
            replay_identity_ack=altered, replacement_ack=NS(), inhibit_ack=NS(),
            fresh_ack=NS(), replacement_status={}, old_backend_instance_id=old_id)


def test_r07b_replacement_query_uses_real_control_session_before_terminal_inhibit():
    from rclpy.serialization import serialize_message
    from mecanum_nav_rl_interfaces.srv import LocalTrainingBackendControl as Control
    from mecanum_nav_rl.runtime_simulation.local_training_coordinator import (
        BackendSessionIdentity, BackendControlSession, BackendControlError,
    )
    from mecanum_nav_rl.runtime_simulation.local_training_ports import LocalTrainingBackendControlPort

    class PortClient:
        def __init__(self):
            self.requests = []

        def call_async(self, request):
            self.requests.append(serialize_message(request))
            response = Control.Response()
            response.schema_version = response.RESPONSE_SCHEMA_VERSION
            response.backend_instance_id = 202
            response.request_sequence = request.request_sequence
            response.binding_revision = request.expected_binding_revision
            if request.operation == Control.Request.OP_VERIFY_CONTACT_CAPABILITY:
                response.result = response.RESULT_REJECTED
                response.reason_code = response.REASON_CONTACT_PROBE_NOT_READY
            else:
                assert request.operation == Control.Request.OP_INHIBIT
                response.result = response.RESULT_APPLIED
                response.reason_code = response.REASON_NONE
                response.binding_revision += 1
                response.applied_binding_revision = response.binding_revision
                response.applied_physics_iteration = 9
                response.applied_sim_stamp.sec = 1
            return NS(done=lambda: True, result=lambda: response)

    client = PortClient()
    session = BackendControlSession(LocalTrainingBackendControlPort(client),
        BackendSessionIdentity('r07b-session', 'a'*64, 'b'*64, 17, 202),
        emit=lambda _name, _facts: None, now_ns=lambda: 1_000_000_000,
        pause=lambda _seconds: None)
    fresh, inhibit = asyncio.run(query_replacement_backend_then_inhibit(
        session, query_deadline_ns=2_000_000_000, inhibit_deadline_ns=3_000_000_000,
        probe_start_request_sequence=4))

    from rclpy.serialization import deserialize_message
    query = deserialize_message(client.requests[0], Control.Request)
    stop = deserialize_message(client.requests[1], Control.Request)
    assert [query.operation, stop.operation] == [
        Control.Request.OP_VERIFY_CONTACT_CAPABILITY, Control.Request.OP_INHIBIT]
    assert fresh.response.reason_code == Control.Response.REASON_CONTACT_PROBE_NOT_READY
    assert inhibit.response.result == Control.Response.RESULT_APPLIED
    assert len(client.requests) == 2
    with pytest.raises(BackendControlError, match='already uncertain/faulted'):
        asyncio.run(session.transact(Control.Request.OP_VERIFY_CONTACT_CAPABILITY,
            deadline_ns=4_000_000_000,
            probe_action=Control.Request.PROBE_ACTION_QUERY,
            probe_start_request_sequence=4))
    assert len(client.requests) == 2


def test_r07b_callback_records_replacement_status_and_expected_future_receipt_without_killing_pump(monkeypatch):
    from mecanum_nav_rl_interfaces.msg import SimulationContactState, FinalIssuedCommandReceipt
    from rclpy.serialization import serialize_message
    worker = object.__new__(TrainingWorkerIO)
    worker.descriptor = {'backend_instance_id':101}
    worker.fault_hooks = {'time_only_rollback_after_contact_proof'}
    worker._r07b_rollback_pending_before_ns = 370_000_000
    worker._r07b_rollback_observed = {
        'delta_ns':-370_000_000,'observed_steady_ns':700}
    worker._r07b_replacement_backend_statuses = []
    worker.ros_now = lambda: 50
    from collections import deque
    worker._pending_future_receipts = deque()
    worker._pending_future_receipts_lock = threading.Lock()
    worker.ingress = NS(lock=threading.RLock(), _last_receipt_stamp_ns=100,
        _last_gt_stamp=100, _last_gt_bytes=b'old-oracle', scans={}, fault=None)
    worker.now = lambda: 777
    events = []
    worker.emit = lambda name, facts: events.append((name, facts))
    status = SimulationContactState()
    status.backend_instance_id = 202
    status.session_id = 'session-r07b'
    status.config_hash = 'a'*64
    status.status_sequence = 12
    status.physics_iteration = 34
    status.local_zero_override = True
    status.actuator_inhibited = True
    result = worker.observed_callback(SimulationContactState,
        '/mecanum/local_training/backend_state', lambda _: pytest.fail('old ingress must remain pinned'))(
            serialize_message(status), raw_dds_message_info(monkeypatch))
    assert result.backend_instance_id == 202
    assert worker._r07b_replacement_backend_statuses[0]['backend_instance_id'] == 202
    assert events[-1][0] == 'B23_R07B_REPLACEMENT_BACKEND_STATUS'

    receipt = FinalIssuedCommandReceipt()
    receipt.header.stamp.nanosec = 90
    returned = worker.observed_callback(FinalIssuedCommandReceipt,
        '/mecanum/final_issued_command',
        lambda _: pytest.fail('stale receipt must be quarantined before ingress validation'))(
            serialize_message(receipt), {})
    assert returned is None
    assert events[-1][0] == 'B23_R07B_POST_ROLLBACK_RECEIPT_REJECTED'
    assert events[-1][1]['quarantined_before_ingress_validation'] is True
    assert worker.ingress.fault is None

    # During the observed epoch transition, a receipt between the old watermark
    # and baseline is quarantined even if the reset clock has caught up to it.
    receipt.header.stamp.nanosec = 365_000_000
    worker.ros_now = lambda: 365_000_000
    returned = worker.observed_callback(FinalIssuedCommandReceipt,
        '/mecanum/final_issued_command',
        lambda _, **_kwargs: pytest.fail('pre-rollback epoch receipt was delivered'))(
            serialize_message(receipt), {})
    assert returned is None
    assert events[-1][0] == 'B23_R07B_POST_ROLLBACK_RECEIPT_REJECTED'
    assert events[-1][1]['reason'] == 'receipt_received_during_clock_epoch_transition'
    assert worker.ingress.fault is None

    # Production clears the armed transition immediately after native
    # invalidation/replacement has been observed.
    worker._r07b_rollback_pending_before_ns = None
    receipt.header.stamp.nanosec = 200
    worker.ros_now = lambda: 200

    with pytest.raises(ValueError, match='unrelated receipt failure'):
        worker.observed_callback(FinalIssuedCommandReceipt,
            '/mecanum/final_issued_command',
            lambda _, **_kwargs: (_ for _ in ()).throw(ValueError('unrelated receipt failure')))(
                serialize_message(receipt), raw_dds_message_info(monkeypatch))


def test_r07b_quarantines_deferred_receipts_when_clock_epoch_rolls_back():
    from collections import deque
    from mecanum_nav_rl_interfaces.msg import FinalIssuedCommandReceipt
    from rclpy.serialization import serialize_message

    value, clock = worker()
    value.fault_hooks = {'time_only_rollback_after_contact_proof'}
    value._r07b_rollback_pending_before_ns = 370_000_000
    value._r07b_rollback_observed = {
        'delta_ns':-370_000_000,'observed_steady_ns':clock.ns + 1}
    value._receipt_max_age_ns = 500_000_000
    value.ros_now = lambda: 180_000_000
    events = []
    value.emit = lambda name, facts: events.append((name, facts))

    receipt = FinalIssuedCommandReceipt()
    receipt.header.stamp.sec, receipt.header.stamp.nanosec = 0, 370_000_000
    receipt.final_publish_sequence = 41
    wire = serialize_message(receipt)
    received_ns = clock.ns - 600_000_000
    value._pending_future_receipts.append((
        370_000_000, received_ns,
        lambda *_args: pytest.fail('pre-rollback deferred receipt was delivered'),
        receipt, wire))

    # The source clock is still behind and the original freshness limit is
    # already exceeded; epoch quarantine must precede ordinary catch-up expiry.
    value._deliver_future_receipts_after_clock()
    assert not value._pending_future_receipts
    assert [event for event, _facts in events] == [
        'B23_R07B_DEFERRED_RECEIPT_QUARANTINED_ON_ROLLBACK']
    facts = events[0][1]
    assert facts['source_stamp_ns'] == 370_000_000
    assert facts['received_steady_ns'] == received_ns
    assert facts['pre_rollback_clock_baseline_ns'] == 370_000_000
    assert facts['rollback_observed_steady_ns'] == clock.ns + 1
    assert facts['original_receive_age_ns'] > value._receipt_max_age_ns
    assert facts['max_original_receive_age_ns'] == 500_000_000


def test_r07c_callback_records_replacement_backend_without_fault_hook(monkeypatch):
    from mecanum_nav_rl_interfaces.msg import SimulationContactState
    from rclpy.serialization import serialize_message

    worker = object.__new__(TrainingWorkerIO)
    worker.descriptor = {'backend_instance_id':101}
    worker.fault_hooks = ()
    worker._r07c_restart_started_ns = 50
    worker._r07c_replacement_backend_statuses = []
    worker.now = lambda: 777
    events = []
    worker.emit = lambda name, facts: events.append((name, facts))
    status = SimulationContactState()
    status.backend_instance_id = 202
    status.session_id = 'session-r07c'
    status.config_hash = 'a'*64
    status.status_sequence = 12
    status.physics_iteration = 34
    status.local_zero_override = True
    status.actuator_inhibited = True
    callback_calls = []

    result = worker.observed_callback(SimulationContactState,
        '/mecanum/local_training/backend_state',
        lambda message, **_kwargs: (callback_calls.append(message), message)[1])(
            serialize_message(status), raw_dds_message_info(monkeypatch))

    assert callback_calls == []
    assert result.backend_instance_id == 202
    assert worker._r07c_replacement_backend_statuses[0]['backend_instance_id'] == 202
    assert worker._r07c_replacement_backend_statuses[0]['received_ns'] == 777
    assert events[-1][0] == 'B23_R07C_REPLACEMENT_BACKEND_STATUS'


def test_r07b_callback_records_and_drops_only_the_rollback_oracle_sample(monkeypatch):
    from collections import deque
    from nav_msgs.msg import Odometry
    from rclpy.serialization import serialize_message
    worker = object.__new__(TrainingWorkerIO)
    worker.fault_hooks = {'time_only_rollback_after_contact_proof'}
    worker._r07b_rollback_observed = {'delta_ns':-360_000_000}
    worker.ingress = NS(lock=threading.RLock(), _last_receipt_stamp_ns=-1,
        _last_gt_stamp=100, _last_gt_bytes=b'old-oracle', scans={}, fault=None)
    worker.now = lambda: 888
    worker.ros_now = lambda:101
    worker._pending_future_ground_truth = deque()
    worker._pending_future_ground_truth_lock = threading.Lock()
    worker._ground_truth_max_age_ns = 200_000_000
    events = []
    worker.emit = lambda name, facts: events.append((name, facts))
    oracle = Odometry()
    oracle.header.stamp.nanosec = 90
    result = worker.observed_callback(Odometry,
        '/mecanum/internal/ground_truth/odom',
        lambda _: pytest.fail('stale oracle must be quarantined before ingress validation'))(
            serialize_message(oracle), {})
    assert result is None
    assert events[-1][0] == 'B23_R07B_POST_ROLLBACK_ORACLE_REJECTED'
    assert events[-1][1]['reason'] == 'oracle_source_stamp_below_pinned_high_watermark'
    assert events[-1][1]['quarantined_before_ingress_validation'] is True
    assert worker.ingress.fault is None

    oracle.header.stamp.nanosec = 100
    result = worker.observed_callback(Odometry,
        '/mecanum/internal/ground_truth/odom',
        lambda _: pytest.fail('same-stamp conflict must be quarantined before ingress validation'))(
            serialize_message(oracle), {})
    assert result is None
    assert events[-1][0] == 'B23_R07B_POST_ROLLBACK_ORACLE_REJECTED'
    assert events[-1][1]['reason'] == 'oracle_same_stamp_bytes_conflict_with_pinned_sample'
    assert worker.ingress.fault is None

    oracle.header.stamp.nanosec = 101
    with pytest.raises(ValueError, match='unrelated oracle failure'):
        worker.observed_callback(Odometry,
            '/mecanum/internal/ground_truth/odom',
            lambda _, **_kwargs: (_ for _ in ()).throw(ValueError('unrelated oracle failure')))(
                serialize_message(oracle), raw_dds_message_info(monkeypatch))


def test_r07b_verified_time_rollback_starts_new_physics_pair_epoch_before_ingress(monkeypatch):
    from collections import OrderedDict, deque
    from nav_msgs.msg import Odometry
    from rclpy.serialization import serialize_message
    from mecanum_nav_rl.runtime_simulation.b23_runner import r07b_post_rollback_fault_flags
    from mecanum_nav_rl.runtime_simulation.local_training_coordinator import BackendSessionIdentity
    from mecanum_nav_rl.runtime_simulation.local_training_ingress import LocalTrainingIngress
    from mecanum_nav_rl_interfaces.msg import SimulationContactState

    identity = BackendSessionIdentity('r07b-pair-epoch', 'a'*64, 'b'*64, 11, 12)
    oracle = Odometry()
    oracle.header.frame_id, oracle.child_frame_id = 'world', 'base_link'
    oracle.header.stamp.sec, oracle.header.stamp.nanosec = 0, 10_000_000
    oracle_wire = serialize_message(oracle)
    def status(*, sequence, iteration, stamp_ns, flags=0, backend_id=12):
        value = SimulationContactState()
        value.schema_version = value.SCHEMA_VERSION
        value.session_id, value.config_hash = identity.session_id, identity.config_hash
        value.backend_instance_id, value.status_sequence = backend_id, sequence
        value.physics_iteration = iteration
        value.header.frame_id = 'b2_training_arena'
        value.header.stamp.sec, value.header.stamp.nanosec = divmod(stamp_ns, 1_000_000_000)
        value.fault_flags = flags
        value.local_zero_override = flags != 0
        value.actuator_inhibited = flags != 0
        value.paused = False
        return value

    previous = status(sequence=100, iteration=36, stamp_ns=360_000_000)
    current = status(sequence=101, iteration=1, stamp_ns=10_000_000,
        flags=SimulationContactState.FAULT_CLOCK
            | SimulationContactState.FAULT_CONTACT_COVERAGE
            | SimulationContactState.FAULT_COMMAND_STALE
            | SimulationContactState.FAULT_COMMAND_SEQUENCE
            | SimulationContactState.FAULT_CONTEXT)
    ingress = object.__new__(LocalTrainingIngress)
    ingress.identity = identity
    ingress.lock = threading.RLock()
    ingress.backend_state = previous
    ingress._oracles = OrderedDict({10_000_000:(b'old-epoch-oracle', 10)})
    ingress._states = OrderedDict({10_000_000:(serialize_message(current), 11)})
    ingress.physics_pairs = deque([NS(stamp_ns=360_000_000, iteration=36)])
    ingress._last_gt_stamp, ingress._last_gt_bytes = 360_000_000, b'old-epoch-oracle'
    ingress._last_join_iteration = 36

    # Đây là đúng lỗi quan sát được: iteration 1 không thể nối với high-water 36.
    stale = object.__new__(LocalTrainingIngress)
    stale._oracles = OrderedDict({10_000_000:(oracle_wire, 12)})
    stale._states = OrderedDict({10_000_000:(serialize_message(current), 13)})
    stale._last_join_iteration = 36
    stale.physics_pairs = deque()
    stale.now, stale.emit = lambda: 14, lambda *_args: None
    stale.lock = threading.RLock()
    stale._admission_context_revision = 0
    stale._pose_mutation = stale._pause_transition = stale.pending_ack = None
    stale.admission_state = 1
    with pytest.raises(ValueError, match='physics iteration missing or gap at exact oracle/status join'):
        stale._join_physics(10_000_000)

    worker = object.__new__(TrainingWorkerIO)
    worker.fault_hooks = {'time_only_rollback_after_contact_proof'}
    worker._r07b_rollback_pending_before_ns = 360_000_000
    worker._r07b_request_started_ns = 50
    worker._r07b_rollback_observed = {
        'request_baseline_ns':360_000_000, 'request_started_ns':50,
        'observed_steady_ns':60,
        'delta_ns':-360_000_000}
    worker._r07b_pair_epoch_reset = False
    worker._r07c_restart_started_ns = None
    worker.descriptor = {'backend_instance_id':12}
    worker.ingress = ingress
    worker.now = lambda:70
    events = []
    worker.emit = lambda name, facts: events.append((name, facts))
    callback_calls = []
    result = worker.observed_callback(SimulationContactState,
        '/mecanum/local_training/backend_state',
        lambda message, **_kwargs: (callback_calls.append(message), message)[1])(
            serialize_message(current), raw_dds_message_info(monkeypatch))

    assert result.backend_instance_id == 12
    assert len(callback_calls) == 1
    assert worker._r07b_pair_epoch_reset is True
    assert ingress._oracles == {} and ingress._states == {}
    assert list(ingress.physics_pairs) == []
    assert ingress._last_gt_stamp == -1 and ingress._last_gt_bytes is None
    assert ingress._last_join_iteration == 0
    reset = next(facts for name, facts in events
        if name == 'B23_R07B_PHYSICS_PAIR_EPOCH_RESET')
    assert reset['prior_backend_iteration'] == 36
    assert reset['physics_iteration'] == 1
    assert reset['fault_flags'] == 87

    worker._r07b_pair_epoch_reset = False
    worker._r07b_rollback_observed = {
        **worker._r07b_rollback_observed,
        'request_baseline_ns':359_000_000}
    worker.observed_callback(SimulationContactState,
        '/mecanum/local_training/backend_state',
        lambda message, **_kwargs: message)(serialize_message(current),
            raw_dds_message_info(monkeypatch))
    assert worker._r07b_pair_epoch_reset is False
    assert sum(name == 'B23_R07B_PHYSICS_PAIR_EPOCH_RESET' for name, _facts in events) == 1

    # The next exact oracle/status pair in the verified new epoch can join.
    ingress._oracles[10_000_000] = (oracle_wire, 71)
    ingress._states[10_000_000] = (serialize_message(current), 72)
    pair = ingress._join_physics(10_000_000)
    assert pair[0] == 'PHYSICS_PAIR'
    assert pair[1]['iteration'] == 1


def test_exact_physics_pair_index_tracks_bounded_history_without_scanning():
    from collections import deque
    from mecanum_nav_rl.runtime_simulation.local_training_ingress import LocalTrainingIngress

    class CountingDeque(deque):
        iterations = 0

        def __iter__(self):
            self.iterations += 1
            return super().__iter__()

    ingress = object.__new__(LocalTrainingIngress)
    old = NS(stamp_ns=10, iteration=1)
    current = NS(stamp_ns=20, iteration=2)
    ingress.physics_pairs = CountingDeque([old, current], maxlen=2)
    ingress._physics_pairs_by_stamp = {10: old, 20: current}

    assert ingress.physics_pairs_at(20) == (current,)
    assert ingress.physics_pairs_at(15) == ()
    assert ingress.physics_pairs.iterations == 0

    # Production retention evicts the same oldest entry from both structures.
    next_pair = NS(stamp_ns=30, iteration=3)
    ingress._retain_physics_pair(next_pair)
    assert list(ingress.physics_pairs) == [current, next_pair]
    assert ingress.physics_pairs_at(10) == ()
    assert ingress.physics_pairs_at(20) == (current,)
    assert ingress.physics_pairs_at(30) == (next_pair,)


def test_r07b_pair_epoch_reset_rejects_unbound_or_nonzero_status_without_mutation():
    from collections import OrderedDict, deque
    from mecanum_nav_rl.runtime_simulation.local_training_coordinator import BackendSessionIdentity
    from mecanum_nav_rl.runtime_simulation.local_training_ingress import LocalTrainingIngress
    from mecanum_nav_rl_interfaces.msg import SimulationContactState

    identity = BackendSessionIdentity('r07b-pair-reject', 'c'*64, 'd'*64, 21, 22)
    previous = SimulationContactState()
    previous.schema_version = previous.SCHEMA_VERSION
    previous.session_id, previous.config_hash = identity.session_id, identity.config_hash
    previous.backend_instance_id, previous.status_sequence = 22, 4
    previous.physics_iteration = 36
    previous.header.frame_id = 'b2_training_arena'
    previous.header.stamp.nanosec = 360_000_000
    status = SimulationContactState()
    status.schema_version = status.SCHEMA_VERSION
    status.session_id, status.config_hash = identity.session_id, identity.config_hash
    status.backend_instance_id, status.status_sequence = 22, 5
    status.physics_iteration = 1
    status.header.frame_id = 'b2_training_arena'
    status.header.stamp.nanosec = 10_000_000
    status.fault_flags = SimulationContactState.FAULT_CLOCK
    status.local_zero_override = True
    status.actuator_inhibited = True
    ingress = object.__new__(LocalTrainingIngress)
    ingress.identity, ingress.lock, ingress.backend_state = identity, threading.RLock(), previous
    ingress._oracles, ingress._states = OrderedDict({10:(b'oracle', 1)}), OrderedDict()
    ingress.physics_pairs = deque([NS(iteration=36)])
    ingress._last_gt_stamp, ingress._last_gt_bytes = 360, b'old'
    ingress._last_join_iteration = 36
    before = (dict(ingress._oracles), dict(ingress._states), list(ingress.physics_pairs),
        ingress._last_gt_stamp, ingress._last_gt_bytes, ingress._last_join_iteration)
    rollback = {'request_started_ns':50, 'observed_steady_ns':60, 'delta_ns':-350}
    allowed = {SimulationContactState.FAULT_CLOCK}
    assert ingress.reset_pairing_epoch_after_r07b_rollback(status,
        received_ns=70, rollback_observed=rollback, expected_fault_flags=allowed) is not None
    after_valid = (dict(ingress._oracles), dict(ingress._states), list(ingress.physics_pairs),
        ingress._last_gt_stamp, ingress._last_gt_bytes, ingress._last_join_iteration)
    assert after_valid != before
    ingress._oracles[10] = (b'oracle', 1)
    ingress._last_gt_stamp, ingress._last_gt_bytes, ingress._last_join_iteration = 360, b'old', 36
    ingress.physics_pairs.append(NS(iteration=36))
    before_reject = (dict(ingress._oracles), dict(ingress._states), list(ingress.physics_pairs),
        ingress._last_gt_stamp, ingress._last_gt_bytes, ingress._last_join_iteration)
    status.backend_instance_id = 99
    assert ingress.reset_pairing_epoch_after_r07b_rollback(status,
        received_ns=80, rollback_observed=rollback, expected_fault_flags=allowed) is None
    status.backend_instance_id = 22
    status.local_zero_override = False
    assert ingress.reset_pairing_epoch_after_r07b_rollback(status,
        received_ns=80, rollback_observed=rollback, expected_fault_flags=allowed) is None
    after_reject = (dict(ingress._oracles), dict(ingress._states), list(ingress.physics_pairs),
        ingress._last_gt_stamp, ingress._last_gt_bytes, ingress._last_join_iteration)
    assert after_reject == before_reject


def test_r07b_same_stamp_conflicting_scan_is_quarantined_before_ingress_fault():
    from sensor_msgs.msg import LaserScan
    from rclpy.serialization import serialize_message
    worker = object.__new__(TrainingWorkerIO)
    worker.fault_hooks = {'time_only_rollback_after_contact_proof'}
    worker._r07b_rollback_pending_before_ns = 1_000_000_000
    worker._r07b_rollback_observed = None
    worker.ingress = NS(lock=threading.RLock(), _last_receipt_stamp_ns=-1,
        _last_gt_stamp=-1, _last_gt_bytes=None,
        scans={250_000_000:NS(message_bytes=b'previous-scan')}, fault=None)
    worker.now = lambda: 999
    events = []
    worker.emit = lambda name, facts: events.append((name, facts))
    scan = LaserScan()
    scan.header.stamp.nanosec = 250_000_000
    result = worker.observed_callback(LaserScan, '/scan',
        lambda _: pytest.fail('conflicting scan must be quarantined before ingress validation'))(
            serialize_message(scan), {})
    assert result is None
    assert events[-1][0] == 'B23_R07B_POST_ROLLBACK_SCAN_REJECTED'
    assert events[-1][1]['reason'] == 'scan_same_stamp_bytes_conflict_with_pinned_sample'
    assert events[-1][1]['quarantined_before_ingress_validation'] is True
    assert worker.ingress.fault is None
    scan.header.stamp.nanosec = 250_000_001
    with pytest.raises(ValueError, match='unrelated scan failure'):
        worker.observed_callback(LaserScan, '/scan',
            lambda _: (_ for _ in ()).throw(ValueError('unrelated scan failure')))(
                serialize_message(scan), {})


def test_r05_contact_query_revocation_requires_coverage_mask_and_zero_closed_state(tmp_path):
    from mecanum_nav_rl_interfaces.srv import LocalTrainingBackendControl as Control

    original = NS(response=NS(
        contact_capability_state=Control.Response.CAPABILITY_VERIFIED))
    def query(state, *, backend_id=0):
        return NS(response=NS(contact_capability_state=state,
            proof_backend_instance_id=backend_id, proof_session_id='',
            proof_config_hash='', proof_asset_manifest_sha256='', proof_world_name='',
            proof_collision_registry_sha256='', proof_physics_engine_fingerprint_sha256='',
            probe_model_entity_id=0, probe_collision_entity_id=0,
            floor_collision_entity_id=0, contact_sample_count=0,
            covered_empty_sample_count=0))
    (tmp_path/'native-events.jsonl').write_text(json.dumps({
        'kind':'B23_CONTACT_COVERAGE_MASKED','fields':{'masked':'1',
        'entity':'b2_training_arena::mecanum_b2::base_link::collision',
        'iteration':'123'}})+'\n')
    state=NS(local_zero_override=True, fault_flags=16)
    result=verify_r05_contact_query_revocation(tmp_path, original_ack=original,
        replay_ack=query(Control.Response.CAPABILITY_FAILED),
        fresh_ack=query(Control.Response.CAPABILITY_FAILED), backend_state=state)
    assert result['masked_iteration'] == 123
    assert result['replay_query_revoked'] and result['fresh_query_revoked']
    with pytest.raises(RuntimeError, match='replay QUERY returned a stale verified proof'):
        verify_r05_contact_query_revocation(tmp_path, original_ack=original,
            replay_ack=query(Control.Response.CAPABILITY_VERIFIED, backend_id=9),
            fresh_ack=query(Control.Response.CAPABILITY_FAILED), backend_state=state)


def test_r05_accepts_only_exact_native_rejection_for_fresh_revoked_query():
    from mecanum_nav_rl.runtime_simulation.local_training_coordinator import BackendControlError
    from mecanum_nav_rl_interfaces.srv import LocalTrainingBackendControl as Control
    request=NS(operation=Control.Request.OP_VERIFY_CONTACT_CAPABILITY,
        probe_action=Control.Request.PROBE_ACTION_QUERY,
        probe_start_request_sequence=7)
    response=NS(result=Control.Response.RESULT_REJECTED,
        reason_code=Control.Response.REASON_CONTACT_PROBE_FAILED,
        contact_capability_state=Control.Response.CAPABILITY_FAILED)
    ack=NS(request=request,response=response)
    assert expected_r05_revoked_query_ack(BackendControlError('backend control rejected: 16',ack),
        start_request_sequence=7) is ack
    with pytest.raises(RuntimeError,match='does not match revoked probe identity/state'):
        wrong_request=NS(operation=request.operation,probe_action=request.probe_action,
            probe_start_request_sequence=8)
        expected_r05_revoked_query_ack(BackendControlError('wrong request',
            NS(request=wrong_request,response=response)),start_request_sequence=7)
    with pytest.raises(RuntimeError,match='lacks its native ACK'):
        expected_r05_revoked_query_ack(BackendControlError('no ACK'),start_request_sequence=7)


@pytest.mark.parametrize('case,mode,ingress_count', [
    ('R03a','drop_policy_until_watchdog',0),
    ('R03b','mutate_policy_transition_id_once',1),
])
def test_r03_verifier_binds_native_receipt_fault_to_real_policy_publication(
        tmp_path, case, mode, ingress_count):
    from mecanum_nav_rl_interfaces.msg import FinalIssuedCommandReceipt
    from rclpy.serialization import serialize_message

    native = tmp_path/'native-events.jsonl'
    receipt = FinalIssuedCommandReceipt()
    receipt.source = FinalIssuedCommandReceipt.SOURCE_POLICY
    receipt.sequence = 1
    receipt.source_instance_id = 9
    receipt.step_index = 1
    receipt.transition_id = 'policy-1'
    receipt.final_publisher_instance_id = 42
    receipt.final_publish_sequence = 77
    receipt_bytes = serialize_message(receipt)
    publication = {'event':'policy_final_published','facts':{
        'source':'POLICY','source_sequence':1,'source_instance_id':9,
        'step_index':1,'transition_id':'policy-1','steady_ns':90,
        'publisher_instance_id':42,'publish_sequence':77,
        'receipt_cdr_hex':receipt_bytes.hex()}}
    (tmp_path/'policy_final_published.jsonl').write_text(
        json.dumps(publication,separators=(',',':'))+'\n')
    native.write_text(json.dumps({'kind':'B23_RECEIPT_FAULT','fields':{
        'mode':mode,'publisher':'42','sequence':'77','source_sequence':'1',
        'original_transition_id':'policy-1',
        'mutated_transition_id':'policy-1.b23-injected-mismatch'}})+'\n')
    if ingress_count:
        with native.open('a') as stream:
            stream.write(json.dumps({'kind':'B23_POLICY_RECEIPT_INGRESS',
                'fields':{'sequence':'77'}})+'\n')
    if case == 'R03a':
        publication_again = dict(publication)
        publication_again['facts'] = dict(publication['facts'], publish_sequence=78)
        with (tmp_path/'policy_final_published.jsonl').open('a') as stream:
            stream.write(json.dumps(publication_again,separators=(',',':'))+'\n')
        with native.open('a') as stream:
            stream.write(json.dumps({'kind':'B23_POLICY_RECEIPT_SUPPRESSED','fields':{
                'mode':mode,'publisher':'42','sequence':'78','step':'1',
                'source_sequence':'1'}})+'\n')
    io=NS(descriptor={'run_root':str(tmp_path)},
        events=[], final=NS(publisher_instance_id=42),
        ingress=NS(receipts=[],
            backend_state=NS(fault_flags=7,local_zero_override=True)),
        now=lambda:100, deadline_ns=200, pause=None)
    error=RuntimeError('native fault flags=7')

    result=asyncio.run(verify_r03_receipt_fault(io,case=case,step_index=1,error=error))

    assert result['expected_fault'] is True
    assert result['stop_reason']=='native_fault_flags=7'
    assert result['published_policy_sequence']==77
    assert result['policy_step_committed'] is False
    assert result['local_zero_override'] is True
    if case == 'R03a':
        assert io.ingress.receipts == []  # the faulted publication was not received
        assert result['suppressed_policy_receipts'] == 1
    with pytest.raises(RuntimeError,match='expected cutoff/receipt path'):
        asyncio.run(verify_r03_receipt_fault(io,case=case,step_index=1,error=RuntimeError('unexpected')))


def test_r02f_requires_policy_hold_rejection_and_exact_zero_native_receipt():
    from mecanum_nav_rl.core.issued_command_cutoff import ReceiptSource
    from mecanum_nav_rl_interfaces.msg import CommandEnvelope, FinalIssuedCommandReceipt
    receipt=FinalIssuedCommandReceipt()
    receipt.source=FinalIssuedCommandReceipt.SOURCE_SAFE_STOP
    receipt.final_command.linear.x=receipt.final_command.linear.y=receipt.final_command.angular.z=0.
    receipt.final_publisher_instance_id=17
    receipt.final_publish_sequence=42
    state=NS(fault_flags=0, local_zero_override=False, applied_receipt_valid=True,
        applied_final_publisher_instance_id=17, applied_final_publish_sequence=42,
        applied_physics_iteration=101)
    io=NS(events=[('SAFETY_REJECTED', {'sequence':7,
        'source':CommandEnvelope.SOURCE_SAFE_STOP,
        'candidate_sequence':1,'candidate_source':CommandEnvelope.SOURCE_POLICY,
        'candidate_source_instance_id':33,'reasons':['POLICY_HELD']})],
        ingress=NS(receipts=[]), policy_source_id=33)
    result=verify_r02f_safety_hold(io,step_index=1,receipt=receipt,backend_state=state)
    assert result == {'safety_rejected':True,'reasons':['POLICY_HELD'],
        'safe_stop_applied':True,'final_publish_sequence':42,'backend_iteration':101,
        'policy_receipt_absent':True}
    io.events=[]
    with pytest.raises(RuntimeError,match='Safety rejection'):
        verify_r02f_safety_hold(io,step_index=1,receipt=receipt,backend_state=state)
    io.events=[('SAFETY_REJECTED', {'sequence':7,
        'source':CommandEnvelope.SOURCE_SAFE_STOP,
        'candidate_sequence':1,'candidate_source':CommandEnvelope.SOURCE_POLICY,
        'candidate_source_instance_id':33,'reasons':['POLICY_HELD']})]
    io.ingress.receipts=[NS(source=ReceiptSource.POLICY,sequence=1)]
    with pytest.raises(RuntimeError,match='reached the final receipt'):
        verify_r02f_safety_hold(io,step_index=1,receipt=receipt,backend_state=state)
    io.ingress.receipts=[]
    receipt.source=FinalIssuedCommandReceipt.SOURCE_POLICY
    with pytest.raises(RuntimeError,match='held POLICY as zero SAFE_STOP'):
        verify_r02f_safety_hold(io,step_index=1,receipt=receipt,backend_state=state)
    receipt.source=FinalIssuedCommandReceipt.SOURCE_SAFE_STOP
    receipt.final_command.linear.x=0.01
    with pytest.raises(RuntimeError,match='held POLICY as zero SAFE_STOP'):
        verify_r02f_safety_hold(io,step_index=1,receipt=receipt,backend_state=state)


def test_r02g_close_routes_require_exact_native_evidence():
    from mecanum_nav_rl.core.issued_command_cutoff import ReceiptSource
    from mecanum_nav_rl_interfaces.msg import FinalIssuedCommandReceipt
    from mecanum_nav_rl_interfaces.srv import LocalTrainingBackendControl as Control
    receipt=FinalIssuedCommandReceipt()
    receipt.source=receipt.SOURCE_SAFE_STOP
    receipt.final_publisher_instance_id=17
    receipt.final_publish_sequence=42
    state=NS(fault_flags=0,local_zero_override=False,applied_receipt_valid=True,
        applied_final_publisher_instance_id=17,applied_final_publish_sequence=42)
    io=NS(ingress=NS(receipts=[NS(source=ReceiptSource.POLICY)],lock=threading.RLock()))
    result=verify_r02g_close(io,route='safe_stop',policy_receipt_count=1,
        zero_receipt=receipt,backend_state=state)
    assert result['safe_stop_receipt_applied'] is True
    for route in ('admission_inhibited','zero_only'):
        assert verify_r02g_close(io,route=route,policy_receipt_count=1,
            zero_receipt=receipt,backend_state=state)['route']==route
    ack=NS(request=NS(operation=Control.Request.OP_INHIBIT),response=NS(
        result=Control.Response.RESULT_APPLIED,reason_code=Control.Response.REASON_NONE))
    inhibited=NS(fault_flags=0,local_zero_override=True)
    assert verify_r02g_close(io,route='op_inhibit',policy_receipt_count=1,
        backend_state=inhibited,control_ack=ack)['closing_ack_applied'] is True
    io.ingress.receipts.append(NS(source=ReceiptSource.POLICY))
    with pytest.raises(RuntimeError,match='POLICY receipt after the close trigger'):
        verify_r02g_close(io,route='safe_stop',policy_receipt_count=1,
            zero_receipt=receipt,backend_state=state)
    with pytest.raises(RuntimeError,match='OP_INHIBIT lacks APPLIED'):
        verify_r02g_close(io,route='op_inhibit',policy_receipt_count=1,
            backend_state=inhibited,control_ack=NS(request=NS(operation=0),response=NS(result=0,reason_code=0)))
    with pytest.raises(RuntimeError,match='exact native-applied zero receipt'):
        verify_r02g_close(io,route='zero_only',policy_receipt_count=1,
            zero_receipt=receipt,backend_state=NS(**{**vars(state),'applied_final_publish_sequence':41}))
def test_r02g_close_accepts_production_deque_and_rejects_late_policy_receipt():
    from collections import deque
    from mecanum_nav_rl.core.issued_command_cutoff import ReceiptSource
    from mecanum_nav_rl_interfaces.msg import FinalIssuedCommandReceipt
    receipt=FinalIssuedCommandReceipt()
    receipt.source=receipt.SOURCE_SAFE_STOP
    receipt.final_publisher_instance_id=17
    receipt.final_publish_sequence=42
    state=NS(fault_flags=0,local_zero_override=False,applied_receipt_valid=True,
        applied_final_publisher_instance_id=17,applied_final_publish_sequence=42)
    io=NS(ingress=NS(receipts=deque([NS(source=ReceiptSource.POLICY)]),lock=threading.RLock()))
    assert verify_r02g_close(io,route='safe_stop',policy_receipt_count=1,
        zero_receipt=receipt,backend_state=state)['route']=='safe_stop'
    io.ingress.receipts.append(NS(source=ReceiptSource.POLICY))
    with pytest.raises(RuntimeError,match='POLICY receipt after the close trigger'):
        verify_r02g_close(io,route='safe_stop',policy_receipt_count=1,
            zero_receipt=receipt,backend_state=state)


def test_r02g_op_inhibit_resolves_installed_control_operation():
    from mecanum_nav_rl_interfaces.srv import LocalTrainingBackendControl as Control
    assert r02g_inhibit_operation() == Control.Request.OP_INHIBIT


def test_r02g_waits_for_exact_receipt_application_not_latest_status():
    from mecanum_nav_rl_interfaces.msg import FinalIssuedCommandReceipt
    receipt=FinalIssuedCommandReceipt()
    receipt.source=receipt.SOURCE_SAFE_STOP
    receipt.final_publisher_instance_id=17
    receipt.final_publish_sequence=42
    latest=NS(applied_final_publish_sequence=44,local_zero_override=False)
    exact_state=NS(applied_final_publisher_instance_id=17,
        applied_final_publish_sequence=42,applied_receipt_valid=True,
        local_zero_override=False,fault_flags=0)
    application={'state':exact_state,'received_ns':1234}
    lookups=[]; waits=[]
    io=NS(ingress=NS(backend_state=latest,
        application_for_receipt=lambda selected:(lookups.append(selected),application)[1]))
    async def until(predicate,*,deadline_ns,phase):
        waits.append((deadline_ns,phase))
        return predicate()
    io.until=until
    result=asyncio.run(await_r02g_exact_safe_stop_application(
        io,receipt=receipt,deadline_ns=5678,route='admission_inhibited'))
    assert result is application
    assert lookups == [receipt]
    assert waits == [(5678,'R02g exact native SAFE_STOP application: admission_inhibited')]
    assert result['state'].applied_final_publish_sequence == receipt.final_publish_sequence


def test_r02g_resolves_exact_safe_stop_from_publisher_ledger_after_ingress_gap(tmp_path):
    from mecanum_nav_rl.runtime_simulation.b23_runner import r02g_resolve_safe_stop_publication
    from mecanum_nav_rl_interfaces.msg import CommandEnvelope, FinalIssuedCommandReceipt
    from rclpy.serialization import serialize_message

    receipt=FinalIssuedCommandReceipt()
    receipt.source=FinalIssuedCommandReceipt.SOURCE_SAFE_STOP
    receipt.sequence=107
    receipt.source_instance_id=801
    receipt.step_index=0
    receipt.transition_id=''
    receipt.final_publisher_instance_id=55
    receipt.final_publish_sequence=121
    receipt.episode_generation=1
    receipt.reset_epoch=2
    receipt.runtime_generation=3
    receipt.header.frame_id='base_link'
    raw=serialize_message(receipt)
    row={'run_id':'R02G-LEDGER','invocation_id':'inv-1',
        'event':'FINAL_PUBLISHED','facts':{
            'identity':[1,2,3], 'publisher_instance_id':55,
            'publish_sequence':121, 'receipt_cdr_hex':raw.hex(),
            'source_instance_id':801, 'source_sequence':107, 'steady_ns':900}}
    (tmp_path/'final-events.jsonl').write_text(json.dumps(row,separators=(',',':'))+'\n')
    stop=NS(SOURCE_SAFE_STOP=CommandEnvelope.SOURCE_SAFE_STOP,
        source=CommandEnvelope.SOURCE_SAFE_STOP,sequence=107,source_instance_id=801)
    io=NS(descriptor={'run_root':str(tmp_path),'run_id':'R02G-LEDGER',
            'invocation_id':'inv-1'},
        final=NS(publisher_instance_id=55,
            publication_for_source_sequence=lambda **_kwargs:None))

    selected=r02g_resolve_safe_stop_publication(io,stop)

    assert selected == {'receipt':selected['receipt'],
        'evidence_source':'publisher_raw_ledger'}
    assert selected['receipt'].final_publish_sequence == 121
    assert selected['receipt'].sequence == 107
    assert selected['receipt'].source == FinalIssuedCommandReceipt.SOURCE_SAFE_STOP


def test_r02g_does_not_recover_safe_stop_from_mismatched_publisher_ledger(tmp_path):
    from mecanum_nav_rl.runtime_simulation.b23_runner import r02g_resolve_safe_stop_publication
    from mecanum_nav_rl_interfaces.msg import CommandEnvelope, FinalIssuedCommandReceipt
    from rclpy.serialization import serialize_message

    receipt=FinalIssuedCommandReceipt()
    receipt.source=FinalIssuedCommandReceipt.SOURCE_SAFE_STOP
    receipt.sequence=107
    receipt.source_instance_id=999
    receipt.final_publisher_instance_id=55
    receipt.final_publish_sequence=121
    receipt.episode_generation=1
    receipt.reset_epoch=2
    receipt.runtime_generation=3
    receipt.header.frame_id='base_link'
    row={'run_id':'R02G-LEDGER','invocation_id':'inv-1',
        'event':'FINAL_PUBLISHED','facts':{
            'identity':[1,2,3], 'publisher_instance_id':55,
            'publish_sequence':121, 'receipt_cdr_hex':serialize_message(receipt).hex(),
            'source_instance_id':801, 'source_sequence':107, 'steady_ns':900}}
    (tmp_path/'final-events.jsonl').write_text(json.dumps(row,separators=(',',':'))+'\n')
    stop=NS(SOURCE_SAFE_STOP=CommandEnvelope.SOURCE_SAFE_STOP,
        source=CommandEnvelope.SOURCE_SAFE_STOP,sequence=107,source_instance_id=801)
    io=NS(descriptor={'run_root':str(tmp_path),'run_id':'R02G-LEDGER',
            'invocation_id':'inv-1'},
        final=NS(publisher_instance_id=55,
            publication_for_source_sequence=lambda **_kwargs:None))

    with pytest.raises(RuntimeError,match='differs from the pinned SAFE_STOP identity'):
        r02g_resolve_safe_stop_publication(io,stop)


def test_r02c_recovers_safe_stop_application_when_worker_receipt_callback_is_coalesced(tmp_path):
    from mecanum_nav_rl.runtime_simulation.b23_runner import (
        r02c_safe_stop_application_from_ledgers, r02g_resolve_safe_stop_publication)
    from mecanum_nav_rl_interfaces.msg import CommandEnvelope, FinalIssuedCommandReceipt
    from rclpy.serialization import serialize_message

    receipt=FinalIssuedCommandReceipt()
    receipt.header.frame_id='base_link'
    receipt.header.stamp.sec=2
    receipt.source=FinalIssuedCommandReceipt.SOURCE_SAFE_STOP
    receipt.sequence=51
    receipt.source_instance_id=801
    receipt.step_index=0
    receipt.transition_id=''
    receipt.final_publisher_instance_id=55
    receipt.final_publish_sequence=54
    receipt.episode_generation=1
    receipt.reset_epoch=2
    receipt.runtime_generation=3
    raw=serialize_message(receipt)
    (tmp_path/'final-events.jsonl').write_text(json.dumps({
        'run_id':'R02C-LEDGER','invocation_id':'inv-1','event':'FINAL_PUBLISHED',
        'facts':{'identity':[1,2,3],'publisher_instance_id':55,
            'publish_sequence':54,'receipt_cdr_hex':raw.hex(),
            'source_instance_id':801,'source_sequence':51,'steady_ns':900,
            'receipt_publish_started_steady_ns':899}})+'\n')
    (tmp_path/'native-events.jsonl').write_text(json.dumps({
        'run_id':'R02C-LEDGER','invocation_id':'inv-1',
        'kind':'B23_SAFE_STOP_RECEIPT_INGRESS',
        'fields':{'publisher':'55','key':'54','source_sequence':'51','stamp_ns':'2000000000','receive_ns':'950'}})+'\n')
    stop=NS(SOURCE_SAFE_STOP=CommandEnvelope.SOURCE_SAFE_STOP,
        source=CommandEnvelope.SOURCE_SAFE_STOP,sequence=51,source_instance_id=801)
    seen=[]
    state=object()
    ingress=NS(identity=NS(session_id='session-r02c',config_hash='c'*64),
        application_for_receipt=lambda view: (seen.append(view)
            or {'state':state,'received_ns':975}))
    io=NS(descriptor={'run_root':str(tmp_path),'run_id':'R02C-LEDGER',
            'invocation_id':'inv-1'},final=NS(publisher_instance_id=55,
                publication_for_source_sequence=lambda **_kwargs:None),ingress=ingress)

    publication=r02g_resolve_safe_stop_publication(io,stop)
    assert publication['evidence_source']=='publisher_raw_ledger'
    application=r02c_safe_stop_application_from_ledgers(io,publication['receipt'],stop)

    assert application=={'state':state,'received_ns':975,
        'receipt_evidence_source':'publisher_and_native_ledgers'}
    assert len(seen)==1
    assert seen[0].final_publish_sequence==54
    assert seen[0].source_sequence==51
    assert seen[0].received_steady_ns==950
    assert seen[0].lifecycle.episode_generation==1
    assert seen[0].lifecycle.reset_epoch==2
    assert seen[0].lifecycle.runtime_generation==3


def test_r02c_pins_file_evidence_once_then_joins_late_exact_native_status(tmp_path, monkeypatch):
    import threading
    from mecanum_nav_rl.core.issued_command_cutoff import ReceiptSource
    from mecanum_nav_rl.runtime_simulation.b23_runner import (
        r02c_safe_stop_application_for_bound_receipt,
        r02c_safe_stop_receipt_view_from_ledgers,
    )
    from mecanum_nav_rl.runtime_simulation.local_training_ingress import LocalTrainingIngress
    from mecanum_nav_rl_interfaces.msg import (
        CommandEnvelope, FinalIssuedCommandReceipt, SimulationContactState,
    )
    from rclpy.serialization import serialize_message

    receipt=FinalIssuedCommandReceipt()
    receipt.header.frame_id='base_link'
    receipt.header.stamp.sec=2
    receipt.source=FinalIssuedCommandReceipt.SOURCE_SAFE_STOP
    receipt.sequence=51
    receipt.source_instance_id=801
    receipt.final_publisher_instance_id=55
    receipt.final_publish_sequence=54
    receipt.episode_generation=1
    receipt.reset_epoch=2
    receipt.runtime_generation=3
    receipt_raw=serialize_message(receipt)
    (tmp_path/'final-events.jsonl').write_text(json.dumps({
        'run_id':'R02C-LATE-STATUS','invocation_id':'inv-late','event':'FINAL_PUBLISHED',
        'facts':{'identity':[1,2,3],'publisher_instance_id':55,
            'publish_sequence':54,'receipt_cdr_hex':receipt_raw.hex(),
            'source_instance_id':801,'source_sequence':51,'steady_ns':900,
            'receipt_publish_started_steady_ns':899}})+'\n')
    (tmp_path/'native-events.jsonl').write_text(json.dumps({
        'run_id':'R02C-LATE-STATUS','invocation_id':'inv-late',
        'kind':'B23_SAFE_STOP_RECEIPT_INGRESS',
        'fields':{'publisher':'55','key':'54','source_sequence':'51','stamp_ns':'2000000000','receive_ns':'950'}})+'\n')
    stop=NS(SOURCE_SAFE_STOP=CommandEnvelope.SOURCE_SAFE_STOP,
        source=CommandEnvelope.SOURCE_SAFE_STOP,sequence=51,source_instance_id=801)

    state=SimulationContactState()
    state.header.frame_id='b2_training_arena'
    state.header.stamp.sec=2
    state.session_id='session-r02c-late'
    state.config_hash='c'*64
    state.backend_instance_id=99
    state.episode_generation=1
    state.reset_epoch=2
    state.runtime_generation=3
    state.status_sequence=1
    state.physics_iteration=10
    state.applied_receipt_valid=True
    state.applied_final_publisher_instance_id=55
    state.applied_final_publish_sequence=54
    state.applied_physics_iteration=10
    state.applied_sim_stamp.sec=2
    state.local_zero_override=False
    state.fault_flags=0
    state.paused=False
    state.actuator_inhibited=True
    state_raw=serialize_message(state)

    ingress=object.__new__(LocalTrainingIngress)
    ingress.lock=threading.RLock()
    ingress._application_bytes={}
    ingress._application_received_ns={}
    ingress._last_applied_sequence=0
    ingress._unresolved_applications={}
    ingress._receipt_views={}
    ingress.identity=NS(session_id='session-r02c-late',config_hash='c'*64,
        backend_instance_id=99)
    ingress.lifecycle=state
    ingress.final_publisher_id=55
    ingress.safe_stop_source_id=801
    io=NS(descriptor={'run_root':str(tmp_path),'run_id':'R02C-LATE-STATUS',
        'invocation_id':'inv-late'}, final=NS(publisher_instance_id=55), ingress=ingress)

    view=r02c_safe_stop_receipt_view_from_ledgers(io,receipt,stop)
    assert view is not None
    assert view.source is ReceiptSource.SAFE_STOP
    assert view.final_publish_sequence==54
    assert view.received_steady_ns==950
    # The status callback may arrive after the receipt ledger is pinned.
    # Exercise the production retention and exact-key validator directly.
    assert r02c_safe_stop_application_for_bound_receipt(io,view) is None
    ingress._record_application(state,state_raw,975)
    # Repeated application polling must not reopen or reparse the ledgers.
    monkeypatch.setattr(runner_module,'_ledger_rows',
        lambda *_args,**_kwargs: pytest.fail('R02c repolled file-backed ledgers'))
    application=r02c_safe_stop_application_for_bound_receipt(io,view)
    assert application['receipt_evidence_source']=='publisher_and_native_ledgers'
    assert application['state'].applied_final_publish_sequence==54
    assert application['state'].actuator_inhibited is True
    assert application['received_ns']==975


def test_r02c_does_not_use_publisher_ledger_without_matching_native_receipt(tmp_path):
    from mecanum_nav_rl.runtime_simulation.b23_runner import (
        r02c_safe_stop_application_from_ledgers, r02g_resolve_safe_stop_publication)
    from mecanum_nav_rl_interfaces.msg import CommandEnvelope, FinalIssuedCommandReceipt
    from rclpy.serialization import serialize_message

    receipt=FinalIssuedCommandReceipt()
    receipt.header.frame_id='base_link'
    receipt.source=FinalIssuedCommandReceipt.SOURCE_SAFE_STOP
    receipt.sequence=8
    receipt.source_instance_id=80
    receipt.final_publisher_instance_id=55
    receipt.final_publish_sequence=9
    receipt.episode_generation=1
    receipt.reset_epoch=1
    receipt.runtime_generation=2
    (tmp_path/'final-events.jsonl').write_text(json.dumps({
        'run_id':'R02C-LEDGER','invocation_id':'inv-1','event':'FINAL_PUBLISHED',
        'facts':{'identity':[1,1,2],'publisher_instance_id':55,
            'publish_sequence':9,'receipt_cdr_hex':serialize_message(receipt).hex(),
            'source_instance_id':80,'source_sequence':8,'steady_ns':900,
            'receipt_publish_started_steady_ns':899}})+'\n')
    (tmp_path/'native-events.jsonl').write_text(json.dumps({
        'run_id':'R02C-LEDGER','invocation_id':'inv-1',
        'kind':'B23_SAFE_STOP_RECEIPT_INGRESS',
        'fields':{'publisher':'55','key':'10','source_sequence':'8','receive_ns':'950'}})+'\n')
    stop=NS(SOURCE_SAFE_STOP=CommandEnvelope.SOURCE_SAFE_STOP,
        source=CommandEnvelope.SOURCE_SAFE_STOP,sequence=8,source_instance_id=80)
    io=NS(descriptor={'run_root':str(tmp_path),'run_id':'R02C-LEDGER',
            'invocation_id':'inv-1'},final=NS(publisher_instance_id=55,
                publication_for_source_sequence=lambda **_kwargs:None),
        ingress=NS(identity=NS(session_id='session',config_hash='d'*64),
            application_for_receipt=lambda _view:pytest.fail('no native key match')))

    publication=r02g_resolve_safe_stop_publication(io,stop)
    assert r02c_safe_stop_application_from_ledgers(io,publication['receipt'],stop) is None


def test_r02g_quiesces_and_drains_last_safety_publication_before_close():
    from mecanum_nav_rl_interfaces.msg import CommandEnvelope
    receipt = NS(source=CommandEnvelope.SOURCE_POLICY, sequence=3,
        final_publish_sequence=82, final_publisher_instance_id=17)
    state = NS(applied_receipt_valid=True, local_zero_override=False,
        fault_flags=0, applied_final_publisher_instance_id=17,
        applied_final_publish_sequence=82)
    application = {'state':state,'received_ns':123}
    calls = []
    adapter = NS(last_output=NS(source=CommandEnvelope.SOURCE_POLICY, sequence=3,
        source_instance_id=44, header=NS(stamp=NS(sec=1,nanosec=0))),
        node=NS(_accepted_pub=NS(wait_for_all_acked=lambda timeout: (
            calls.append(('writer_ack', timeout.nanoseconds)) or True))),
        set_stream_enabled=lambda enabled:calls.append(('stream',enabled)))
    io = NS(final=NS(publication_for_output=lambda output:(
            calls.append(('exact_receipt', output.sequence)),receipt)[1],
        publication_for_source_sequence=lambda **kw:(
            calls.append(('receipt',kw)),receipt)[1]),
        ingress=NS(policy_application_for_receipt=lambda selected:(
            calls.append(('application',selected)),application)[1]),
        now=lambda:100,
        emit=lambda name,facts:calls.append((name,facts)))

    async def until(predicate, *, deadline_ns, phase):
        calls.append(('until',phase,deadline_ns))
        return predicate()

    io.until = until
    result = asyncio.run(drain_r02g_final_publication(
        io,adapter,deadline_ns=150))

    assert result is receipt
    diagnostic_names = {'SAFETY_OUTPUT_WRITER_ACK_WAIT_STARTED',
        'SAFETY_OUTPUT_WRITER_ACK_WAIT_COMPLETED',
        'R02G_PRE_CLOSE_OUTPUT_DRAINED_EXACT_APPLICATION_WAIT',
        'R02G_PRE_CLOSE_OUTPUT_DRAINED_EXACT_APPLICATION_READY',
        'EXACT_POLICY_APPLICATION_JOINED_FOR_CLOSE'}
    observed = [call for call in calls if call[0] not in diagnostic_names]
    assert observed[0] == ('stream',False)
    assert observed[1] == ('writer_ack',50)
    assert observed[2] == ('writer_ack',50)
    assert observed[3][0] == 'SAFETY_OUTPUT_WRITER_ACKED'
    assert observed[4] == ('until','latest last Safety-key receipt before close',150)
    assert observed[5] == ('exact_receipt',3)
    assert observed[6] == ('until','latest POLICY application before close',150)
    assert observed[7] == ('application',receipt)
    assert observed[8] == ('exact_receipt',3)
    assert observed[-1][0] == 'R02G_PRE_CLOSE_OUTPUT_DRAINED'
    assert sum(call[0] == 'SAFETY_OUTPUT_WRITER_ACK_WAIT_STARTED' for call in calls) == 2


def test_r02g_preclose_receipt_join_budget_stays_inside_native_watchdog():
    from mecanum_nav_rl.runtime_simulation.b23_runner import (
        R02G_PRE_CLOSE_RECEIPT_JOIN_NS, r02g_pre_close_receipt_deadline)

    io = NS(deadline_ns=10_000_000_000, now=lambda:1_000_000_000)
    assert R02G_PRE_CLOSE_RECEIPT_JOIN_NS == 90_000_000
    assert R02G_PRE_CLOSE_RECEIPT_JOIN_NS < 100_000_000
    assert r02g_pre_close_receipt_deadline(io) == 1_090_000_000

    io.deadline_ns = 1_050_000_000
    assert r02g_pre_close_receipt_deadline(io) == 1_050_000_000


@pytest.mark.parametrize('zero_only', [False, True])
def test_r02g_admission_close_holds_policy_before_revoking_gate(zero_only):
    calls = []
    io = NS(ingress=NS(inhibit=lambda *, zero_only: calls.append(('admission', zero_only))))
    adapter = NS(set_policy_hold=lambda enabled: calls.append(('hold', enabled)),
        set_stream_enabled=lambda enabled: calls.append(('stream', enabled)))

    r02g_close_admission(io, adapter, zero_only=zero_only)

    assert calls == [('hold', True), ('admission', zero_only), ('stream', True)]


@pytest.mark.parametrize('case,method_name,message', [
    ('R04a','on_safety_input',NS(admission_state=1,ADMISSION_POLICY_OPEN=1,
        sample_sequence=7,header=NS(stamp=NS(sec=3,nanosec=4)))),
    ('R04b','on_safety_input',NS(admission_state=1,ADMISSION_POLICY_OPEN=1,
        sample_sequence=8,header=NS(stamp=NS(sec=3,nanosec=5)))),
    ('R04c','on_scan',NS(header=NS(stamp=NS(sec=4,nanosec=5)))),
    ('R04d','on_lifecycle',NS(sequence=6,episode_generation=2,reset_epoch=3,
        runtime_generation=4,header=NS(stamp=NS(sec=5,nanosec=6)))),
])
def test_r04_fault_dispatch_uses_bound_safety_callbacks(case, method_name, message):
    class FakeAdapter:
        def __init__(self): self.calls = []
        def on_safety_input(self, value): self.calls.append(('on_safety_input', value))
        def on_scan(self, value): self.calls.append(('on_scan', value))
        def on_lifecycle(self, value): self.calls.append(('on_lifecycle', value))

    enable_r04_adapter_fault_dispatch(FakeAdapter)
    adapter, events = FakeAdapter(), []
    baseline = NS(sequence=5, episode_generation=1, reset_epoch=2, runtime_generation=3)
    state = install_r04_delivery_fault(adapter, case,
        lambda name, facts: events.append((name, facts)), delay_s=0.01,
        baseline_lifecycle=baseline if case == 'R04d' else None)

    async def exercise():
        getattr(adapter, method_name)(message)
        await asyncio.sleep(0.03)
    asyncio.run(exercise())

    if case == 'R04b':
        assert state['triggered'] == 1
        assert adapter.calls == []
        closed = NS(admission_state=0, ADMISSION_POLICY_OPEN=1,
            sample_sequence=9, header=message.header)
        adapter.on_safety_input(closed)
        assert adapter.calls == [('on_safety_input', closed)]
        assert [name for name, _ in events] == ['B23_R04_NOISY_ODOMETRY_DROPPED']
    else:
        assert state['triggered'] == 1 and state['scheduled'] == 1
        for timer in state['timers']:
            timer.join(timeout=0.2)
        assert state['delivered'] == 1
        assert len(adapter.calls) == 1 and adapter.calls[0][0] == method_name
        assert [name for name, _ in events] == [
            'B23_R04_DELIVERY_DELAY_SCHEDULED','B23_R04_DELIVERY_DELAYED_CALLBACK']
        assert events[0][1]['source_stamp_ns'] == (
            message.header.stamp.sec*1_000_000_000+message.header.stamp.nanosec)


def test_r04b_missing_admission_prevents_policy_issuance_and_downstream_effect():
    from mecanum_nav_rl.core.lifecycle_types import EpisodeLifecycleIdentity, TransitionIdentity
    from mecanum_nav_rl.runtime_simulation.b23_runner import verify_r04b_missing_noisy_admission

    transition = TransitionIdentity(EpisodeLifecycleIdentity(1, 1, 2), 1,
        '31005bb2-c071-59b9-b01b-bd9b246f2d9c')
    armed = ('B23_R04_FAULT_ARMED', {'case':'R04b','steady_ns':90,
        'step_deadline_ns':200})
    events = [armed,
        ('B23_R04_NOISY_ODOMETRY_DROPPED', {'case':'R04b','sample_sequence':9,'steady_ns':110}),
        ('B23_R04_NOISY_ODOMETRY_DROPPED', {'case':'R04b','sample_sequence':10,'steady_ns':120})]
    result = verify_r04b_missing_noisy_admission(issued_rows=[],
        transition_identity=transition, run_id='RUN-TEST', invocation_id='INV-TEST',
        policy_receipts=[], final_rows=[], applied_rows=[], committed_rows=[],
        worker_events=events)
    assert result['adapter_candidates'] == 0
    assert result['policy_issuance_prevented_by_missing_admission'] is True
    assert result['native_policy_receipts'] == result['final_publications'] == 0
    assert result['backend_applications'] == result['b1_policy_commits'] == 0
    assert result['dropped_sample_sequence'] == 9
    assert result['dropped_sample_sequences'] == [9, 10]
    assert result['missing_admission_after_drop'] is True

    unexpected_candidate = {'event':'policy_adapter_issued','run_id':'RUN-TEST',
        'invocation_id':'INV-TEST','facts':{'identity':[1,1,2], 'sequence':1,
            'step_index':1,'source_instance_id':77,'steady_ns':100,
            'transition_id':transition.transition_id}}
    with pytest.raises(RuntimeError, match='unexpectedly produced an adapter candidate'):
        verify_r04b_missing_noisy_admission(issued_rows=[unexpected_candidate],
            transition_identity=transition, run_id='RUN-TEST', invocation_id='INV-TEST',
            policy_receipts=[], final_rows=[], applied_rows=[], committed_rows=[],
            worker_events=events)
    with pytest.raises(RuntimeError, match='downstream ledger'):
        verify_r04b_missing_noisy_admission(issued_rows=[],
            transition_identity=transition, run_id='RUN-TEST', invocation_id='INV-TEST',
            policy_receipts=[], final_rows=[{'facts':{'transition_id':transition.transition_id}}],
            applied_rows=[], committed_rows=[], worker_events=events)
    with pytest.raises(RuntimeError, match='outside the active fault window'):
        verify_r04b_missing_noisy_admission(issued_rows=[],
            transition_identity=transition, run_id='RUN-TEST', invocation_id='INV-TEST',
            policy_receipts=[], final_rows=[], applied_rows=[], committed_rows=[],
            worker_events=[armed,('B23_R04_NOISY_ODOMETRY_DROPPED',
                {'case':'R04b','sample_sequence':9,'steady_ns':89})])


def test_r04c_delays_scan_only_after_control_policy_commit_path():
    assert r04_policy_step_fault_plan('R04a') == ('R04a', None)
    assert r04_policy_step_fault_plan('R04b') == ('R04b', None)
    assert r04_policy_step_fault_plan('R04c') == (None, 'R04c')
    with pytest.raises(ValueError, match='unsupported R04 POLICY-step fault plan'):
        r04_policy_step_fault_plan('R04d')

    source = textwrap.dedent(__import__('inspect').getsource(runner_module.training_child))
    tree = ast.parse(source)
    fault_calls = [node for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
        and isinstance(node.func.value, ast.Name) and node.func.value.id == 'io'
        and node.func.attr == 'policy_step'
        and any(keyword.arg == 'measurement_fault_case' for keyword in node.keywords)]
    fault_arguments = [next(keyword.value for keyword in node.keywords
        if keyword.arg == 'measurement_fault_case') for node in fault_calls]
    assert any(isinstance(value, ast.Name) and value.id == 'initial_fault_case'
        for value in fault_arguments)
    assert any(isinstance(value, ast.Name) and value.id == 'followup_fault_case'
        for value in fault_arguments)
    source = textwrap.dedent(__import__('inspect').getsource(runner_module.training_child))
    assert "R04c stale scan allowed the next POLICY slot" not in source
    assert 'R04c stale scan Safety rejection and applied zero' in source
    assert 'verify_r04c_stale_issuance_commit_rejected' in source
    assert 'require_r04c_fault_state' in source
    assert 'R04C_B1_STALE_ISSUANCE_COMMIT_REJECTED' in source
    assert 'fresh_recovery_step_index' in source
    assert 'policy_step_index=recovery_step' in source


def test_r04d_ingress_lifecycle_delivery_is_delayed_on_owned_pump():
    import json
    from pathlib import Path
    from tempfile import TemporaryDirectory
    from mecanum_nav_rl.runtime_simulation.b23_runner import TrainingWorkerIO

    with TemporaryDirectory() as directory:
        run_root=Path(directory)
        now = [1_000_000_000]
        delivered, events = [], []
        message=type('Lifecycle', (), {'sequence':5,'episode_generation':2,
            'reset_epoch':2,'runtime_generation':3})()
        io = object.__new__(TrainingWorkerIO)
        io.descriptor={'run_root':str(run_root),'run_id':'RUN-1','invocation_id':'INV-1'}
        io._r04d_fault_state = {'case':'R04d','delay_s':.650,'ingress_scheduled':False}
        io._r04d_pending_ingress_lifecycle = (3_000_000_000,
            lambda value: delivered.append(value), message, 900_000_000, 1_000_000_000)
        io.now = lambda: now[0]
        io.emit = lambda name, facts: events.append((name, facts))

        io._deliver_r04d_ingress_lifecycle_if_due()
        assert delivered == []
        assert not (run_root/'r04d-ingress-binding-ack.json').exists()
        (run_root/'final-events.jsonl').write_text(json.dumps({
            'event':'R04D_FINAL_LIFECYCLE_DELIVERY_COMPLETED','facts':{
                'sequence':5,'identity':[2,2,3],'delivery_ns':1_625_000_000}})+'\n')
        now[0] = 1_625_000_001
        io._deliver_r04d_ingress_lifecycle_if_due()

        assert delivered == [message]
        assert events[0][0] == 'B23_R04_INGRESS_DELIVERY_COMPLETED'
        assert events[0][1] == {
            'case':'R04d','source_stamp_ns':900_000_000,'sequence':5,
            'identity':[2,2,3],'final_publisher_delivery_ns':1_625_000_000,
            'received_ns':1_000_000_000,'deadline_ns':3_000_000_000,
            'delivery_ns':1_625_000_001,
            'binding_ack_sha256':events[0][1]['binding_ack_sha256']}
        assert len(events[0][1]['binding_ack_sha256']) == 64
        ack=json.loads((run_root/'r04d-ingress-binding-ack.json').read_text())
        assert ack['identity']==[2,2,3] and ack['sequence']==5
        assert io._r04d_pending_ingress_lifecycle is None


def test_r04d_wait_tolerates_only_bound_lifecycle_and_watchdog_faults_while_zero_is_active():
    from mecanum_nav_rl_interfaces.msg import SimulationContactState
    from mecanum_nav_rl.runtime_simulation.b23_runner import r04d_expected_native_fault_flags

    expected = r04d_expected_native_fault_flags()
    assert expected == (SimulationContactState.FAULT_COMMAND_SEQUENCE,
        SimulationContactState.FAULT_COMMAND_STALE,
        SimulationContactState.FAULT_COMMAND_SEQUENCE | SimulationContactState.FAULT_COMMAND_STALE)
    for expected_flag in expected:
        value, clock = worker()
        state = NS(fault_flags=expected_flag, local_zero_override=True,
            actuator_inhibited=True, status_sequence=17, physics_iteration=42)
        value.ingress.backend_state = state
        assert asyncio.run(value.until(lambda: state
            if state.local_zero_override and state.actuator_inhibited else None,
            deadline_ns=clock.ns + 5_000_000, phase='R04d expected fail-closed zero',
            expected_native_fault_flags=expected)) is state

    value, clock = worker()
    value.ingress.backend_state = NS(fault_flags=SimulationContactState.FAULT_COMMAND_STALE |
        SimulationContactState.FAULT_CLOCK,
        local_zero_override=True, actuator_inhibited=True)
    with pytest.raises(RuntimeError, match='native fault flags=68'):
        asyncio.run(value.until(lambda: None, deadline_ns=clock.ns + 5_000_000,
            phase='R04d unexpected fault', expected_native_fault_flags=expected))

    value, clock = worker()
    value.ingress.backend_state = NS(fault_flags=SimulationContactState.FAULT_COMMAND_STALE,
        local_zero_override=False, actuator_inhibited=False)
    with pytest.raises(TimeoutError, match='deadline expired'):
        asyncio.run(value.until(lambda: None, deadline_ns=clock.ns + 5_000_000,
            phase='R04d fault without native zero', expected_native_fault_flags=expected))


def test_r04d_lifecycle_event_wait_propagates_narrow_stale_fault_allowance():
    from mecanum_nav_rl_interfaces.msg import SimulationContactState

    value = object.__new__(TrainingWorkerIO)
    old = NS(sequence=5)
    new = NS(sequence=6, barrier_state=2, BARRIER_NON_READY=2)
    value.ingress = NS(lifecycle=old)
    value.reset_client = object()
    value.rearm_client = object()
    value.trigger_type = NS(Request=lambda: object())
    value.now = lambda: 100
    calls = []
    waits = []

    async def call(client, request, **kwargs):
        calls.append((client, request, kwargs))

    async def until(predicate, **kwargs):
        waits.append(kwargs)
        return new

    value.call = call
    value.until = until
    result = asyncio.run(value.lifecycle_event(rearm=False, deadline_ns=2_000_000_000,
        expected_native_fault_flags=(SimulationContactState.FAULT_COMMAND_STALE,)))

    assert result == new and result is not old
    assert len(calls) == 1 and calls[0][0] is value.reset_client
    assert calls[0][2]['expected_native_fault_flags'] == (
        SimulationContactState.FAULT_COMMAND_STALE,)
    assert len(waits) == 1 and waits[0]['phase'] == 'lifecycle source event'
    assert waits[0]['expected_native_fault_flags'] == (
        SimulationContactState.FAULT_COMMAND_STALE,)


def test_r04d_composite_fault_requires_the_exact_released_new_context_zero_receipt():
    from mecanum_nav_rl.runtime_simulation.b23_runner import r04d_lifecycle_mismatch_fault_evidence

    released = [{'identity':[2,2,2],'source_sequence':74,
        'received_ns':168900371594110,'delivery_ns':168900392685082}]
    gate = [{'kind':'B23_RECEIPT_GATE_RESULT','collected_ns':168900402403596,'fields':{
        'reason':'lifecycle_mismatch','disposition':'6','source':'4','key':'74',
        'source_sequence':'74','watermark':'72','next_safe_stop':'73',
        'steady_ns':'168900401864271'}}]
    result = r04d_lifecycle_mismatch_fault_evidence(gate, released,
        baseline_identity=[1,1,2],after_ns=168900350566578)
    assert result == {'source_sequence':74,'publish_sequence':74,
        'baseline_identity':[1,1,2],'receipt_identity':[2,2,2],
        'released_ns':168900392685082,'gate_ns':168900401864271,
        'reason':'lifecycle_mismatch','watermark':72,'next_safe_stop':73}
    assert r04d_lifecycle_mismatch_fault_evidence(gate, [],
        baseline_identity=[1,1,2],after_ns=168900350566578) is None
    assert r04d_lifecycle_mismatch_fault_evidence(
        [{**gate[0],'fields':{**gate[0]['fields'],'source':'1'}}], released,
        baseline_identity=[1,1,2],after_ns=168900350566578) is None
    assert r04d_lifecycle_mismatch_fault_evidence(
        [{**gate[0],'fields':{**gate[0]['fields'],'reason':'final_publication_sequence_gap'}}],
        released,baseline_identity=[1,1,2],after_ns=168900350566578) is None
    assert r04d_lifecycle_mismatch_fault_evidence(
        [{**gate[0],'fields':{**gate[0]['fields'],'next_safe_stop':'75'}}], released,
        baseline_identity=[1,1,2],after_ns=168900350566578) is None


def test_r04d_native_zero_inhibit_uses_bound_raw_status_even_if_later_status_changes():
    import hashlib
    from mecanum_nav_rl_interfaces.msg import SimulationContactState
    from mecanum_nav_rl.runtime_simulation.b23_runner import r04d_native_zero_inhibit_status

    wire = b'production-status-cdr-fixture'
    base = {'backend_instance_id':71,'session_id':'session-a','config_hash':'cfg-a',
        'lifecycle_identity':[2,3,4],
        'fault_flags':0,
        'local_zero_override':True,'actuator_inhibited':True,
        'status_sequence':19,'physics_iteration':85,'source_stamp_ns':1_290_000_000,
        'received_ns':700,'wire_sha256':hashlib.sha256(wire).hexdigest(),
        'wire_cdr_hex':wire.hex()}
    later = {**base,'fault_flags':SimulationContactState.FAULT_COMMAND_STALE,'local_zero_override':False,
        'actuator_inhibited':False,'status_sequence':20,'received_ns':800,
        'wire_sha256':hashlib.sha256(b'later').hexdigest(),'wire_cdr_hex':b'later'.hex()}
    wrong_identity = {**base,'backend_instance_id':72,'received_ns':650}

    selected = r04d_native_zero_inhibit_status(
        [wrong_identity,base,later], backend_instance_id=71,
        session_id='session-a',config_hash='cfg-a',lifecycle_identity=[2,3,4],after_ns=600)
    assert selected is base
    assert selected['received_ns'] == 700
    # A gate's raw lifecycle_mismatch row is the rejection evidence; the
    # later native status proves the pinned old context stayed zero/inhibited.
    assert r04d_native_zero_inhibit_status(
        [base], backend_instance_id=71, session_id='session-a',
        config_hash='cfg-a', lifecycle_identity=[2,3,4], after_ns=699) is base
    assert r04d_native_zero_inhibit_status(
        [base], backend_instance_id=71, session_id='session-a',
        config_hash='cfg-a', lifecycle_identity=[2,3,4], after_ns=700) is None

    watchdog = {**base,'fault_flags':SimulationContactState.FAULT_COMMAND_STALE}
    assert r04d_native_zero_inhibit_status(
        [watchdog], backend_instance_id=71, session_id='session-a',
        config_hash='cfg-a', lifecycle_identity=[2,3,4], after_ns=600) is watchdog
    sequence_watchdog = {**base,'fault_flags':
        SimulationContactState.FAULT_COMMAND_SEQUENCE | SimulationContactState.FAULT_COMMAND_STALE}
    assert r04d_native_zero_inhibit_status(
        [sequence_watchdog], backend_instance_id=71, session_id='session-a',
        config_hash='cfg-a', lifecycle_identity=[2,3,4], after_ns=600) is sequence_watchdog
    assert r04d_native_zero_inhibit_status(
        [sequence_watchdog], backend_instance_id=71, session_id='session-a',
        config_hash='cfg-a', lifecycle_identity=[2,3,4], after_ns=700) is None
    assert r04d_native_zero_inhibit_status(
        [wrong_identity], backend_instance_id=71, session_id='session-a',
        config_hash='cfg-a', lifecycle_identity=[2,3,4], after_ns=600) is None
    assert r04d_native_zero_inhibit_status(
        [{**base,'wire_sha256':'0'*64}], backend_instance_id=71,
        session_id='session-a', config_hash='cfg-a',
        lifecycle_identity=[2,3,4], after_ns=600) is None
    assert r04d_native_zero_inhibit_status(
        [{**base,'fault_flags':SimulationContactState.FAULT_CLOCK}],
        backend_instance_id=71,session_id='session-a',config_hash='cfg-a',
        lifecycle_identity=[2,3,4],after_ns=600) is None


def test_r04d_ingress_binding_switch_follows_final_publisher_switch():
    from mecanum_nav_rl.runtime_simulation.b23_runner import (
        r04d_final_publisher_precedes_ingress, r04d_ingress_lifecycle_delay_s)

    safety_lifecycle_delay_s = 0.650
    final_lifecycle_delay_s = 0.700
    ingress_delay_s = r04d_ingress_lifecycle_delay_s(safety_lifecycle_delay_s)
    # Ingress waits for the exact final-publisher delivery; the 650 ms delay
    # remains the minimum duration measured by this fault.
    safety_delivery_delay_s = 0.650
    assert safety_delivery_delay_s < final_lifecycle_delay_s
    assert ingress_delay_s == 0.650
    assert r04d_final_publisher_precedes_ingress(700_000_000, 700_000_001)
    assert r04d_final_publisher_precedes_ingress(725_000_000, 725_000_000)
    assert not r04d_final_publisher_precedes_ingress(730_000_000, 725_000_000)
    assert not r04d_final_publisher_precedes_ingress(None, 725_000_000)


def test_r04d_ingress_binding_delay_rejects_invalid_final_delay():
    import pytest
    from mecanum_nav_rl.runtime_simulation.b23_runner import r04d_ingress_lifecycle_delay_s

    for value in (0, -0.1, None, '0.7', True):
        with pytest.raises(ValueError, match='Safety lifecycle delay must be positive'):
            r04d_ingress_lifecycle_delay_s(value)


def test_r04d_ingress_holds_repeated_new_identity_until_first_delivery():
    import json
    from pathlib import Path
    from tempfile import TemporaryDirectory
    from mecanum_nav_rl_interfaces.msg import SafetyLifecycleState
    from rclpy.serialization import serialize_message
    from mecanum_nav_rl.runtime_simulation.b23_runner import TrainingWorkerIO

    with TemporaryDirectory() as directory:
        target=SafetyLifecycleState(); target.sequence=5
        target.episode_generation=2; target.reset_epoch=2; target.runtime_generation=3
        repeated=SafetyLifecycleState(); repeated.sequence=6
        repeated.episode_generation=2; repeated.reset_epoch=2; repeated.runtime_generation=3
        delivered,events=[],[]
        run_root=Path(directory)
        io=object.__new__(TrainingWorkerIO)
        io.descriptor={'run_root':str(run_root),'run_id':'RUN-1','invocation_id':'INV-1'}
        io._r04d_fault_state={'case':'R04d','delay_s':.650,'ingress_scheduled':True,
            'ingress_repeats_held':0}
        io._r04d_pending_ingress_lifecycle=(10_000,(lambda value:delivered.append(value)),
            target,900,1)
        io.now=lambda:20_000
        io.emit=lambda name,facts:events.append((name,facts))
        receive=io.observed_callback(SafetyLifecycleState,'/mecanum/safety_lifecycle_state',
            lambda value:delivered.append(value))
        assert receive(serialize_message(repeated),{}) is None
        assert delivered==[] and io._r04d_fault_state['ingress_repeats_held']==1
        assert events[-1][0]=='B23_R04_INGRESS_LIFECYCLE_REPEAT_HELD'

        (run_root/'final-events.jsonl').write_text(json.dumps({
            'event':'R04D_FINAL_LIFECYCLE_DELIVERY_COMPLETED','facts':{
                'sequence':5,'identity':[2,2,3],'delivery_ns':15_000}})+'\n')
        io._deliver_r04d_ingress_lifecycle_if_due()
        assert delivered==[target]
        assert io._r04d_pending_ingress_lifecycle is None


def test_r04d_ingress_passes_baseline_and_pins_only_new_lifecycle_from_wire():
    import json
    from pathlib import Path
    from tempfile import TemporaryDirectory
    from mecanum_nav_rl_interfaces.msg import SafetyLifecycleState
    from rclpy.serialization import serialize_message
    from mecanum_nav_rl.runtime_simulation.b23_runner import TrainingWorkerIO

    with TemporaryDirectory() as directory:
        baseline=SafetyLifecycleState(); baseline.sequence=5
        baseline.episode_generation=1; baseline.reset_epoch=1; baseline.runtime_generation=2
        baseline.header.stamp.sec=1
        target=SafetyLifecycleState(); target.sequence=6
        target.episode_generation=2; target.reset_epoch=2; target.runtime_generation=2
        target.header.stamp.sec=2
        received=[]; events=[]
        io=object.__new__(TrainingWorkerIO)
        io.descriptor={'run_root':directory,'run_id':'RUN-1','invocation_id':'INV-1'}
        io._r04d_baseline_lifecycle=baseline
        io._r04d_fault_state={'case':'R04d','delay_s':.650,'ingress_scheduled':False,
            'ingress_repeats_held':0}
        io._r04d_pending_ingress_lifecycle=None
        io.fault_hooks=()
        io.deadline_ns=2_000_000_000
        io.now=lambda:100
        io.emit=lambda name,facts:events.append((name,facts))
        receive=io.observed_callback(SafetyLifecycleState,
            '/mecanum/safety_lifecycle_state',lambda message:received.append(message.sequence))

        # A retained/replayed baseline sample after arming must follow the normal
        # ingress path and must not consume the one-shot delayed-event slot.
        receive(serialize_message(baseline),{})
        assert received==[5]
        assert io._r04d_pending_ingress_lifecycle is None
        assert io._r04d_fault_state['ingress_scheduled'] is False

        receive(serialize_message(target),{})
        assert received==[5]
        assert io._r04d_pending_ingress_lifecycle[2].sequence==6
        assert io._r04d_fault_state['ingress_scheduled'] is True
        assert [name for name,_ in events if name=='B23_R04_INGRESS_DELIVERY_SCHEDULED']

        (Path(directory)/'final-events.jsonl').write_text(json.dumps({
            'event':'R04D_FINAL_LIFECYCLE_DELIVERY_COMPLETED','facts':{
                'sequence':6,'identity':[2,2,2],'delivery_ns':150}})+'\n')
        io._deliver_r04d_ingress_lifecycle_if_due()
        assert received==[5,6]
        ack=json.loads((Path(directory)/'r04d-ingress-binding-ack.json').read_text())
        assert ack['sequence']==6 and ack['identity']==[2,2,2]


def test_r04d_safety_lifecycle_repeats_stay_held_until_original_delivers():
    from mecanum_nav_rl.runtime_simulation.b23_runner import install_r04_delivery_fault

    class Adapter:
        def __init__(self): self.calls = []
        def on_lifecycle(self, message): self.calls.append(message.sequence)
        def on_scan(self, message): pass
        def on_safety_input(self, message): pass

    from mecanum_nav_rl.runtime_simulation.b23_runner import enable_r04_adapter_fault_dispatch
    enable_r04_adapter_fault_dispatch(Adapter)
    adapter, events = Adapter(), []
    baseline = NS(sequence=5, episode_generation=1, reset_epoch=2, runtime_generation=3,
        header=NS(stamp=NS(sec=4, nanosec=6)))
    state = install_r04_delivery_fault(adapter, 'R04d',
        lambda name, facts: events.append((name, facts)), delay_s=.04, baseline_lifecycle=baseline)
    adapter.on_lifecycle(baseline)
    assert adapter.calls == [5] and state['scheduled'] == 0
    first = NS(sequence=6, episode_generation=2, reset_epoch=3, runtime_generation=4,
        header=NS(stamp=NS(sec=5, nanosec=6)))
    repeated = NS(sequence=6, episode_generation=2, reset_epoch=3, runtime_generation=4,
        header=NS(stamp=NS(sec=5, nanosec=7)))
    adapter.on_lifecycle(first)
    adapter.on_lifecycle(repeated)
    assert adapter.calls == [5]
    assert state['repeat_held'] == 1
    assert [name for name, _ in events] == [
        'B23_R04_DELIVERY_DELAY_SCHEDULED','B23_R04_LIFECYCLE_REPEAT_HELD']

    async def wait_delivery():
        await asyncio.sleep(.06)
    asyncio.run(wait_delivery())
    for timer in state['timers']:
        timer.join(timeout=.2)
    assert adapter.calls == [5,6]
    assert state['delivered'] == 1
    adapter.on_lifecycle(repeated)
    assert adapter.calls == [5,6,6]


def test_r04d_stale_safety_observation_must_follow_safety_callback_delivery():
    from mecanum_nav_rl.runtime_simulation.b23_runner import r04d_stale_safety_rejection_after_delivery

    before_safety_delivery = ('SAFETY_REJECTED', {'reasons':['LIFECYCLE_STALE_OR_FUTURE'],
        'steady_ns':660, 'ros_ns':1_850_000_001})
    safety_delivery_ns = 650
    after_safety_delivery = ('SAFETY_REJECTED', {'reasons':['LIFECYCLE_STALE_OR_FUTURE'],
        'steady_ns':720, 'ros_ns':1_850_000_001})
    assert r04d_stale_safety_rejection_after_delivery(
        [before_safety_delivery, after_safety_delivery], delivery_ns=safety_delivery_ns,
        source_stamp_ns=1_050_000_000)['disposition'] == 'rejected'
    assert r04d_stale_safety_rejection_after_delivery(
        [before_safety_delivery], delivery_ns=700,
        source_stamp_ns=1_050_000_000) is None
    not_stale_enough = ('SAFETY_REJECTED', {'reasons':['LIFECYCLE_STALE_OR_FUTURE'],
        'steady_ns':700, 'ros_ns':1_550_000_000})
    assert r04d_stale_safety_rejection_after_delivery(
        [not_stale_enough], delivery_ns=safety_delivery_ns,
        source_stamp_ns=1_050_000_000) is None


def test_r04d_old_context_callback_discard_after_delivery_keeps_staleness_evidence():
    from mecanum_nav_rl.runtime_simulation.b23_runner import r04d_stale_safety_rejection_after_delivery

    discarded = ('SAFETY_INPUT_STALE_CONTEXT_DISCARDED', {
        'current_identity':[2,2,2], 'input_identity':[1,1,2], 'sample_sequence':17,
        'received_ns':700, 'stage':'callback_arrived_after_lifecycle_advance',
        'source_stamp_ns':1_050_000_000, 'ros_ns':1_850_000_001, 'steady_ns':720})
    selected = r04d_stale_safety_rejection_after_delivery(
        [discarded], delivery_ns=700, source_stamp_ns=1_050_000_000)
    assert selected['disposition'] == 'discarded_old_context'
    assert selected['event'] == 'SAFETY_INPUT_STALE_CONTEXT_DISCARDED'
    assert selected['ros_ns'] - selected['source_stamp_ns'] > 500_000_000

    before_delivery = ('SAFETY_INPUT_STALE_CONTEXT_DISCARDED', {
        **discarded[1], 'steady_ns':699})
    wrong_identity = ('SAFETY_INPUT_STALE_CONTEXT_DISCARDED', {
        **discarded[1], 'input_identity':[3,1,2]})
    insufficient_age = ('SAFETY_INPUT_STALE_CONTEXT_DISCARDED', {
        **discarded[1], 'ros_ns':1_550_000_000})
    assert r04d_stale_safety_rejection_after_delivery(
        [before_delivery], delivery_ns=700, source_stamp_ns=1_050_000_000) is None
    assert r04d_stale_safety_rejection_after_delivery(
        [wrong_identity], delivery_ns=700, source_stamp_ns=1_050_000_000) is None
    assert r04d_stale_safety_rejection_after_delivery(
        [insufficient_age], delivery_ns=700, source_stamp_ns=1_050_000_000) is None


def test_r04d_final_lifecycle_delivery_is_pinned_to_sequence_and_identity():
    from mecanum_nav_rl.runtime_simulation.b23_runner import r04d_final_lifecycle_delivery

    expected = {'event':'R04D_FINAL_LIFECYCLE_DELIVERY_COMPLETED','facts':{
        'sequence':6, 'identity':[2,2,2], 'delivery_ns':700}}
    wrong_sequence = {'event':'R04D_FINAL_LIFECYCLE_DELIVERY_COMPLETED','facts':{
        'sequence':5, 'identity':[2,2,2], 'delivery_ns':690}}
    wrong_identity = {'event':'R04D_FINAL_LIFECYCLE_DELIVERY_COMPLETED','facts':{
        'sequence':6, 'identity':[2,2,1], 'delivery_ns':695}}
    assert r04d_final_lifecycle_delivery(
        [wrong_sequence, wrong_identity, expected], sequence=6, identity=[2,2,2]) == expected['facts']
    assert r04d_final_lifecycle_delivery(
        [wrong_sequence, wrong_identity], sequence=6, identity=[2,2,2]) is None


def test_r04d_final_lifecycle_delivery_accepts_later_sequence_for_same_identity():
    from mecanum_nav_rl.runtime_simulation.b23_runner import r04d_final_lifecycle_delivery

    final_delivery = {'event':'R04D_FINAL_LIFECYCLE_DELIVERY_COMPLETED','facts':{
        'sequence':6, 'identity':[2,2,2], 'delivery_ns':700}}
    assert r04d_final_lifecycle_delivery(
        [final_delivery], sequence=5, identity=[2,2,2]) == final_delivery['facts']


def test_r04d_final_new_context_safe_stop_is_held_for_identity_isolation(monkeypatch):
    import json
    from pathlib import Path
    from tempfile import TemporaryDirectory
    from types import SimpleNamespace as NS
    from mecanum_nav_rl.runtime_simulation.b23_runner import r04d_final_safe_stop_dispatch
    from mecanum_nav_rl.runtime_simulation import b23_runner

    with TemporaryDirectory() as directory:
        now=[1_000_000_000]
        monkeypatch.setattr(b23_runner.time, 'monotonic_ns', lambda:now[0])
        marker = Path(directory)/'marker.json'
        marker.write_text(json.dumps({'schema':'b23_r04d_delay_marker/v1',
            'run_id':'RUN-1','invocation_id':'INV-1','baseline_identity':[1,2,3],
            'safe_stop_source_instance_id':77,'delay_ns':700_000_000,
            'safe_stop_delay_ns':20_000_000,'safe_stop_ack_timeout_ns':80_000_000}))
        node=NS(_b23_r04d_run_id='RUN-1',_b23_r04d_invocation_id='INV-1')
        envelope=NS(source=1,source_instance_id=77,sequence=8,episode_generation=2,
            reset_epoch=2,runtime_generation=3)
        calls,events,scheduled=[],[],[]
        dispatch=r04d_final_safe_stop_dispatch(lambda owner,msg:calls.append(msg.sequence),
            marker,lambda name,facts:events.append((name,facts)),
            lambda owner,due,callback:scheduled.append((due,callback)),safe_stop_source=1)
        assert dispatch(node,envelope) is None
        assert calls == [] and len(scheduled)==1
        assert events[0][0]=='R04D_FINAL_NEW_CONTEXT_SAFE_STOP_HELD'
        assert scheduled[0][0] >= events[0][1]['received_ns'] + 20_000_000
        now[0]=scheduled[0][0]
        scheduled[0][1]()
        assert calls == [] and len(scheduled)==2
        later_envelope=NS(source=1,source_instance_id=77,sequence=9,
            episode_generation=2,reset_epoch=2,runtime_generation=3)
        assert dispatch(node,later_envelope) is None
        assert len(scheduled)==2  # Chỉ receipt đầu hàng được chờ ACK.
        ack_path=marker.with_name('r04d-ingress-binding-ack.json')
        ack_path.write_text(json.dumps({'schema':'b23_r04d_ingress_binding_ack/v1',
            'run_id':'RUN-1','invocation_id':'INV-1','sequence':5,
            'identity':[2,2,3],
            'final_publisher_delivery_ns':events[0][1]['received_ns'],
            'completed_ns':events[0][1]['received_ns']+1}))
        now[0]=scheduled[1][0]
        scheduled[1][1]()
        assert calls == [8]
        assert events[2][0]=='R04D_FINAL_NEW_CONTEXT_SAFE_STOP_RELEASED'
        assert events[2][1]['ingress_sequence']==5
        now[0]=scheduled[2][0]
        scheduled[2][1]()
        assert calls == [8,9]
        assert events[3][0]=='R04D_FINAL_NEW_CONTEXT_SAFE_STOP_RELEASED'


def test_r04d_accepts_released_zero_safe_stop_with_other_safe_stops_still_held():
    from types import SimpleNamespace as NS
    from mecanum_nav_rl_interfaces.msg import CommandEnvelope
    from mecanum_nav_rl.runtime_simulation.b23_runner import r04d_unexpected_new_context_publications

    identity = [2, 2, 3]
    held = {'source_sequence':83, 'source_instance_id':77, 'identity':identity,
        'received_ns':100, 'release_after_ns':800}
    held_later = {'source_sequence':84, 'source_instance_id':77, 'identity':identity,
        'received_ns':200, 'release_after_ns':900}
    released = {'source_sequence':83, 'identity':identity,
        'received_ns':100, 'ingress_completed_ns':802, 'delivery_ns':810}
    receipt = NS(source=CommandEnvelope.SOURCE_SAFE_STOP, source_instance_id=77,
        sequence=83, final_publisher_instance_id=99, final_publish_sequence=4,
        episode_generation=2, reset_epoch=2, runtime_generation=3,
        final_command=NS(linear=NS(x=0.0, y=0.0, z=0.0),
            angular=NS(x=0.0, y=0.0, z=0.0)))
    row = {'event':'FINAL_PUBLISHED', 'facts':{'steady_ns':805, 'cmd_publish_started_steady_ns':803,
        'receipt_publish_started_steady_ns':804,
        'identity':identity, 'source_instance_id':77, 'source_sequence':83,
        'publisher_instance_id':99, 'publish_sequence':4, 'receipt_cdr_hex':'01'}}
    decode = lambda raw: receipt if raw == b'\x01' else None
    kwargs = {'marker_armed_ns':90, 'baseline_identity':[1,2,3],
        'held_safe_stops':[held, held_later], 'released_safe_stops':[released],
        'safe_stop_source_instance_id':77, 'final_publisher_instance_id':99,
        'decode_receipt':decode}

    assert r04d_unexpected_new_context_publications([row], **kwargs) == []
    for invalid_start in (None, 799, 801, 806):
        row['facts']['cmd_publish_started_steady_ns'] = invalid_start
        assert r04d_unexpected_new_context_publications([row], **kwargs)
    row['facts']['cmd_publish_started_steady_ns'] = 803
    assert r04d_unexpected_new_context_publications([row],
        **{**kwargs, 'released_safe_stops':[{k:v for k,v in released.items() if k != 'ingress_completed_ns'}]})
    assert r04d_unexpected_new_context_publications([row],
        **{**kwargs, 'released_safe_stops':[]})
    assert r04d_unexpected_new_context_publications([row],
        **{**kwargs, 'released_safe_stops':[released, released]})

    receipt.source = CommandEnvelope.SOURCE_POLICY
    assert r04d_unexpected_new_context_publications([row], **kwargs)
    receipt.source = CommandEnvelope.SOURCE_SAFE_STOP
    receipt.final_command.linear.x = 0.01
    assert r04d_unexpected_new_context_publications([row], **kwargs)
    receipt.final_command.linear.x = 0.0
    row['facts']['steady_ns'] = 799
    assert r04d_unexpected_new_context_publications([row], **kwargs)
    row['facts']['steady_ns'] = 805
    assert r04d_unexpected_new_context_publications([row, row], **kwargs)


def test_r04d_final_publisher_keeps_bound_identity_until_stale_safety_window():
    import json
    from pathlib import Path
    from tempfile import TemporaryDirectory
    from types import SimpleNamespace as NS
    from mecanum_nav_rl.runtime_simulation.b23_runner import r04d_final_lifecycle_dispatch

    with TemporaryDirectory() as directory:
        marker_path = Path(directory) / 'r04d-final-lifecycle-delay.json'
        node = NS(_b23_r04d_run_id='RUN-1', _b23_r04d_invocation_id='INV-1')
        delivered, events, scheduled = [], [], []
        original = lambda owner, message: delivered.append((owner, message.sequence))
        dispatch = r04d_final_lifecycle_dispatch(original, marker_path,
            lambda name, facts: events.append((name, facts)),
            lambda owner, due_ns, callback: scheduled.append((owner, due_ns, callback)))
        before = NS(sequence=4, episode_generation=1, reset_epoch=2,
            runtime_generation=3, header=NS(stamp=NS(sec=1, nanosec=2)))
        dispatch(node, before)
        assert delivered == [(node, 4)]
        marker_path.write_text(json.dumps({'schema':'b23_r04d_delay_marker/v1',
            'run_id':'RUN-1','invocation_id':'INV-1','baseline_sequence':4,
            'baseline_identity':[1,2,3],'armed_ns':100,'delay_ns':700_000_000}))
        changed = NS(sequence=5, episode_generation=2, reset_epoch=2,
            runtime_generation=3, header=NS(stamp=NS(sec=2, nanosec=3)))
        dispatch(node, changed)
        dispatch(node, changed)
        assert delivered == [(node, 4)]
        assert len(scheduled) == 1
        assert scheduled[0][1] >= events[0][1]['received_ns'] + 700_000_000
        assert events[0][0] == 'R04D_FINAL_LIFECYCLE_DELIVERY_SCHEDULED'
        assert events[0][1]['identity'] == [2,2,3]
        scheduled[0][2]()
        assert delivered == [(node, 4), (node, 5)]
        assert events[1][0] == 'R04D_FINAL_LIFECYCLE_DELIVERY_COMPLETED'


def test_r04d_final_lifecycle_delay_rejects_foreign_marker():
    import json
    from pathlib import Path
    from tempfile import TemporaryDirectory
    from types import SimpleNamespace as NS
    import pytest
    from mecanum_nav_rl.runtime_simulation.b23_runner import r04d_final_lifecycle_dispatch

    with TemporaryDirectory() as directory:
        marker_path = Path(directory) / 'r04d-final-lifecycle-delay.json'
        marker_path.write_text(json.dumps({'schema':'b23_r04d_delay_marker/v1',
            'run_id':'OTHER','invocation_id':'INV-1','baseline_sequence':4,
            'baseline_identity':[1,2,3],'armed_ns':100,'delay_ns':700_000_000}))
        node = NS(_b23_r04d_run_id='RUN-1', _b23_r04d_invocation_id='INV-1')
        message = NS(sequence=5, episode_generation=2, reset_epoch=2,
            runtime_generation=3, header=NS(stamp=NS(sec=2, nanosec=3)))
        dispatch = r04d_final_lifecycle_dispatch(lambda *_: None, marker_path,
            lambda *_: None, lambda *_: None)
        with pytest.raises(RuntimeError, match='ownership/schema mismatch'):
            dispatch(node, message)


def test_r04d_durable_marker_write_does_not_block_ros_pump(monkeypatch):
    import inspect
    from mecanum_nav_rl.runtime_simulation.b23_runner import write_record_once_async

    entered = threading.Event()
    release = threading.Event()
    writer_thread = []

    def slow_durable_write(path, record):
        writer_thread.append(threading.get_ident())
        entered.set()
        if not release.wait(1.0):
            raise TimeoutError('fake durable write was not released')
        return 'a' * 64

    monkeypatch.setattr(runner_module, 'write_record_once', slow_durable_write)

    async def exercise():
        pulses = 0
        finished = False

        async def pump_pulses():
            nonlocal pulses
            while not finished:
                pulses += 1
                await asyncio.sleep(.005)

        pump = asyncio.create_task(pump_pulses())
        write = asyncio.create_task(write_record_once_async('marker', {}))
        assert await asyncio.to_thread(entered.wait, .5)
        await asyncio.sleep(.04)
        progressed_while_writer_blocked = pulses >= 4 and not write.done()
        release.set()
        digest = await asyncio.wait_for(write, .5)
        finished = True
        await pump
        return progressed_while_writer_blocked, digest

    progressed, digest = asyncio.run(asyncio.wait_for(exercise(), 1.5))
    assert progressed is True
    assert digest == 'a' * 64
    assert writer_thread and writer_thread[0] != threading.get_ident()

    training_source = inspect.getsource(runner_module.training_child)
    ast.parse(training_source)
    assert "await write_record_once_async(marker_path" in training_source


def test_r04a_requires_the_delayed_stale_input_rejection_and_safety_block():
    # Use the exact event names and ordering emitted by the production worker.
    io = NS(policy_source_id=9, events=[
        ('B23_R04_DELIVERY_DELAY_SCHEDULED', {'case':'R04a','delay_s':.3,
            'callback_received_ns':100,'source_stamp_ns':77,'sample_sequence':22}),
        ('B23_R04_DELIVERY_DELAYED_CALLBACK', {'case':'R04a','delay_s':.3,
            'delivery_ns':300_000_101,'source_stamp_ns':77,'sample_sequence':22}),
        ('SAFETY_REJECTED', {'reasons':['NOISY_STALE_OR_FUTURE'],
            'steady_ns':300_000_103,'ros_ns':1_000_000_000}),
    ])
    result = verify_r04_stale_delivery(io, case='R04a')
    assert result['delayed_input_rejected'] is True
    assert result['safety_blocked'] is True
    assert result['fresh_policy_recovery'] is False
    io.events.append(('SAFETY_ACCEPTED', {'candidate_source':1,'steady_ns':300_000_104}))
    with pytest.raises(RuntimeError, match='accepted POLICY after delayed-input invalidation'):
        verify_r04_stale_delivery(io, case='R04a')
    io.events.pop()
    io.events[1][1]['sample_sequence'] = 23
    with pytest.raises(RuntimeError, match='identity does not match'):
        verify_r04_stale_delivery(io, case='R04a')


def test_r04a_waits_boundedly_for_production_safety_tick_after_callback():
    events = [
        ('B23_R04_DELIVERY_DELAYED_CALLBACK', {'case':'R04a','delivery_ns':300}),
    ]
    calls = []
    safety_calls = []
    class SafetyAdapter:
        def set_policy_hold(self, value):
            safety_calls.append(('policy_hold', value))
        def set_stream_enabled(self, value):
            safety_calls.append(('stream_enabled', value))
            if value:
                events.append(('SAFETY_REJECTED', {'reasons':['NOISY_STALE_OR_FUTURE'],
                    'steady_ns':302}))
    async def until(predicate, *, deadline_ns, phase, expected_native_fault_flags=None):
        calls.append((deadline_ns, phase, expected_native_fault_flags))
        return predicate()
    io = NS(events=events, until=until, safety=NS(local_training=SafetyAdapter()))
    result = __import__('asyncio').run(await_r04a_production_rejection(io, deadline_ns=1_000))
    assert result['steady_ns'] == 302
    assert safety_calls == [('policy_hold', True), ('stream_enabled', True)]
    assert calls == [(1_000,'R04a bounded production Safety rejection after delayed stale input', (4, 6))]


def test_r04a_waits_for_backend_zero_status_after_safety_rejection():
    from mecanum_nav_rl_interfaces.msg import SimulationContactState
    state = NS(fault_flags=SimulationContactState.FAULT_COMMAND_SEQUENCE
        | SimulationContactState.FAULT_COMMAND_STALE,
        local_zero_override=True, actuator_inhibited=True, status_sequence=8)
    ingress = NS(backend_state=state, backend_received_ns=99)
    calls = []
    events = []
    clock = {'advance':True}
    async def until(predicate, *, deadline_ns, phase, expected_native_fault_flags=None):
        calls.append((deadline_ns, phase, expected_native_fault_flags))
        assert predicate() is None
        if clock['advance']:
            ingress.backend_received_ns = 101
            return predicate()
        raise TimeoutError(phase)
    io = NS(ingress=ingress, until=until,
        emit=lambda name, facts: events.append((name, facts)))
    result = asyncio.run(await_r04a_post_rejection_zero(io,
        {'steady_ns':100}, deadline_ns=200))
    assert result == {'status_sequence':8,'status_received_ns':101,
        'fault_flags':6,'local_zero_override':True,'actuator_inhibited':True,
        'after_safety_rejection':True}
    assert calls == [(200,'R04a backend zero status sampled after stale Safety rejection', (4, 6))]
    assert events == [('R04A_POST_REJECTION_ZERO_OBSERVED', result)]
    clock['advance'] = False
    ingress.backend_received_ns = 99
    with pytest.raises(TimeoutError):
        asyncio.run(await_r04a_post_rejection_zero(io, {'steady_ns':100}, deadline_ns=200))


def test_r04a_waits_for_scheduled_callback_after_step_fault_without_resetting_deadline():
    clock = {'ns':0}
    state = {'triggered':1,'scheduled':1,'delivered':0}
    events = []
    async def pause(duration_s):
        clock['ns'] += int(duration_s * 1_000_000_000)
        if clock['ns'] >= 300_000_000 and state['delivered'] == 0:
            state['delivered'] = 1
            events.append(('B23_R04_DELIVERY_DELAYED_CALLBACK',
                {'case':'R04a','delivery_ns':clock['ns']}))
    io = NS(deadline_ns=2_000_000_000, now=lambda:clock['ns'], pause=pause, events=events)
    delayed = asyncio.run(await_r04a_delayed_callback(io, state, timeout_ns=500_000_000))
    assert delayed['delivery_ns'] >= 300_000_000
    assert clock['ns'] < io.deadline_ns
    assert state == {'triggered':1,'scheduled':1,'delivered':1}


def test_r04_delivery_state_counts_scheduled_before_delayed_callback_runs(monkeypatch):
    import threading
    from mecanum_nav_rl.runtime_simulation.b23_runner import install_r04_delivery_fault

    timers = []
    class FakeTimer:
        def __init__(self, delay, callback):
            self.delay = delay
            self.callback = callback
            self.daemon = False
            timers.append(self)
        def start(self):
            pass

    monkeypatch.setattr(threading, 'Timer', FakeTimer)
    adapter = NS()
    events = []
    state = install_r04_delivery_fault(adapter, 'R04a',
        lambda name, facts: events.append((name, facts)))
    message = NS(admission_state=1, ADMISSION_POLICY_OPEN=1,
        sample_sequence=7, header=NS(stamp=NS(sec=2, nanosec=3)))
    delivered = []
    assert adapter._b23_r04_injector(
        'on_safety_input', message, lambda _adapter, item: delivered.append(item)) is None
    assert state['triggered'] == 1
    assert state['scheduled'] == 1
    assert state['delivered'] == 0
    assert len(timers) == 1 and timers[0].delay == .3
    assert events[0][0] == 'B23_R04_DELIVERY_DELAY_SCHEDULED'

    timers[0].callback()
    assert state['scheduled'] == 1
    assert state['delivered'] == 1
    assert delivered == [message]
    assert events[-1][0] == 'B23_R04_DELIVERY_DELAYED_CALLBACK'


def test_r04a_blocked_slot_accepts_only_exact_watchdog_emergency_zero():
    from mecanum_nav_rl_interfaces.msg import SimulationContactState
    io = NS(events=[
        ('SAFETY_REJECTED', {'reasons':['NOISY_STALE_OR_FUTURE'],'steady_ns':902}),
    ], ingress=NS(safe_stop_source_id=70, receipts=[],
        backend_state=NS(fault_flags=(SimulationContactState.FAULT_COMMAND_SEQUENCE
            | SimulationContactState.FAULT_COMMAND_STALE),
            local_zero_override=True, actuator_inhibited=True), backend_received_ns=903),
        final=NS(publisher_instance_id=80))
    result = verify_r04a_next_step_blocked(io, step_index=2)
    assert result['native_zero_application'] == {
        'mode':'watchdog_emergency_zero','fault_flags':(
            SimulationContactState.FAULT_COMMAND_SEQUENCE | SimulationContactState.FAULT_COMMAND_STALE),
        'local_zero_override':True,'actuator_inhibited':True,'status_received_ns':903}


def test_r04a_next_policy_slot_requires_safety_rejection_and_no_commit_or_receipt():
    from mecanum_nav_rl_interfaces.msg import FinalIssuedCommandReceipt
    from geometry_msgs.msg import Twist
    from mecanum_nav_rl.runtime_simulation.b23_runner import TrainingWorkerIO
    import ast
    import inspect
    constructor = ast.parse(textwrap.dedent(inspect.getsource(TrainingWorkerIO.__init__)))
    ingress_call = next(node for node in ast.walk(constructor)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
        and node.func.id == 'LocalTrainingIngress')
    emitter_arg = next(item.value for item in ingress_call.keywords if item.arg == 'emit')
    assert isinstance(emitter_arg, ast.Name) and emitter_arg.id == 'emit_ingress_evidence'
    assert any(isinstance(node, ast.FunctionDef) and node.name == 'emit_ingress_evidence'
        for node in ast.walk(constructor))
    assert 'emit_ingress_with_join_context' in inspect.getsource(TrainingWorkerIO.__init__)
    receipt = FinalIssuedCommandReceipt()
    receipt.source = FinalIssuedCommandReceipt.SOURCE_SAFE_STOP
    receipt.source_instance_id = 70
    receipt.sequence = 9
    receipt.final_publisher_instance_id = 80
    receipt.final_publish_sequence = 99
    receipt.final_command = Twist()
    events = [
        ('SAFETY_REJECTED', {'reasons':['NOISY_STALE_OR_FUTURE'], 'steady_ns':902}),
    ]
    joined = {'source_instance_id':70,'source_sequence':9,
        'step_index':0,'transition_id':'','steady_ns':950,'publish_sequence':99,
        'iteration':12,'stamp_ns':120_000_000}
    emitter = TrainingWorkerIO.__new__(TrainingWorkerIO)
    emitter.events = []
    emitter._accepted_policy_event_keys = set()
    emitter._event_sink = lambda _name, _facts: None
    emitter._emit('NATIVE_APPLICATION_JOINED', joined)
    events.extend(emitter.events)
    final = NS(publisher_instance_id=80)
    final.publication_for_source_sequence = lambda **kwargs: receipt if (
        kwargs == {'source':FinalIssuedCommandReceipt.SOURCE_SAFE_STOP,'sequence':9}) else None
    io = NS(events=events, ingress=NS(safe_stop_source_id=70,
        receipts=[NS(source=1,source_sequence=1)]), final=final)
    result = verify_r04a_next_step_blocked(io, step_index=2)
    assert result['blocked_step_index'] == 2
    assert result['policy_not_accepted'] is True
    assert result['native_policy_receipt_absent'] is True
    assert result['b1_transition_absent'] is True
    assert result['input_rejection_steady_ns'] == 902
    assert result['rejected_steady_ns'] == 902
    assert result['native_zero_application'] == {
        'source_sequence':9,'final_publish_sequence':99,'publisher_instance_id':80,
        'native_iteration':12,'native_stamp_ns':120_000_000,
        'native_application_steady_ns':950}
    events.remove(('NATIVE_APPLICATION_JOINED', joined))
    with pytest.raises(RuntimeError, match='lacks post-rejection exact SAFE_STOP'):
        verify_r04a_next_step_blocked(io, step_index=2)
    events.append(('NATIVE_APPLICATION_JOINED', joined))
    io.events.append(('SAFETY_ACCEPTED', {'candidate_source':1,'candidate_sequence':2}))
    with pytest.raises(RuntimeError, match='accepted the POLICY slot'):
        verify_r04a_next_step_blocked(io, step_index=2)


def test_r04c_next_policy_slot_requires_stale_scan_rejection_and_applied_zero():
    from mecanum_nav_rl_interfaces.msg import FinalIssuedCommandReceipt
    from geometry_msgs.msg import Twist
    receipt = FinalIssuedCommandReceipt()
    receipt.source = FinalIssuedCommandReceipt.SOURCE_SAFE_STOP
    receipt.source_instance_id = 70
    receipt.sequence = 9
    receipt.final_publisher_instance_id = 80
    receipt.final_publish_sequence = 99
    receipt.final_command = Twist()
    joined = {'source_instance_id':70,'source_sequence':9,'step_index':0,
        'transition_id':'','steady_ns':950,'publish_sequence':99,
        'iteration':12,'stamp_ns':120_000_000}
    final = NS(publisher_instance_id=80,
        publication_for_source_sequence=lambda **kwargs: receipt if kwargs == {
            'source':FinalIssuedCommandReceipt.SOURCE_SAFE_STOP,'sequence':9} else None)
    io = NS(events=[
        ('B23_R04_DELIVERY_DELAYED_CALLBACK', {'case':'R04c','delivery_ns':800}),
        ('SAFETY_REJECTED', {'reasons':['SCAN_STALE_OR_FUTURE'],
            'steady_ns':900,'ros_ns':1_700_000_000}),
        ('NATIVE_APPLICATION_JOINED', joined),
        ('b1_transition_committed', {'step_index':1}),
    ], ingress=NS(safe_stop_source_id=70,receipts=[]), final=final)
    result = verify_r04c_next_step_blocked(io, step_index=2, delayed_delivery_ns=800)
    assert result['blocked_step_index'] == 2
    assert result['policy_not_accepted'] is True
    assert result['native_policy_receipt_absent'] is True
    assert result['b1_transition_absent'] is True
    assert result['native_zero_application']['native_application_steady_ns'] == 950
    io.events.append(('SAFETY_ACCEPTED', {'candidate_source':1,
        'candidate_sequence':2,'steady_ns':901}))
    with pytest.raises(RuntimeError, match='accepted the blocked POLICY slot'):
        verify_r04c_next_step_blocked(io, step_index=2, delayed_delivery_ns=800)
    io.events.pop()
    io.events[1][1]['steady_ns'] = 799
    with pytest.raises(RuntimeError, match='lacks Safety rejection'):
        verify_r04c_next_step_blocked(io, step_index=2, delayed_delivery_ns=800)


def test_r04c_stale_callback_requires_production_rejection_and_exact_zero_join():
    from mecanum_nav_rl_interfaces.msg import FinalIssuedCommandReceipt
    from geometry_msgs.msg import Twist
    policy = FinalIssuedCommandReceipt()
    policy.source = FinalIssuedCommandReceipt.SOURCE_POLICY
    policy.source_instance_id = 71
    policy.sequence = 2
    policy.step_index = 2
    policy.transition_id = 'r04c-step-2'
    policy.final_publisher_instance_id = 80
    policy.final_publish_sequence = 98
    policy.final_command = Twist()
    receipt = FinalIssuedCommandReceipt()
    receipt.source = FinalIssuedCommandReceipt.SOURCE_SAFE_STOP
    receipt.source_instance_id = 70
    receipt.sequence = 9
    receipt.final_publisher_instance_id = 80
    receipt.final_publish_sequence = 99
    receipt.final_command = Twist()
    policy_application = {'source_instance_id':71,'source_sequence':2,
        'step_index':2,'transition_id':'r04c-step-2','steady_ns':925,
        'publish_sequence':98,'iteration':11,'stamp_ns':110_000_000}
    zero_application = {'source_instance_id':70,'source_sequence':9,'step_index':0,
        'transition_id':'','steady_ns':950,'publish_sequence':99,
        'iteration':12,'stamp_ns':120_000_000}
    def publication_for_source_sequence(*, source, sequence):
        if source == FinalIssuedCommandReceipt.SOURCE_SAFE_STOP and sequence == 9:
            return receipt
        if source == FinalIssuedCommandReceipt.SOURCE_POLICY and sequence == 2:
            return policy
        return None
    io = NS(events=[
        ('B23_R04_DELIVERY_DELAYED_CALLBACK', {'case':'R04c','delivery_ns':800,
            'source_stamp_ns':1_000_000_000}),
        ('SAFETY_REJECTED', {'reasons':['SCAN_STALE_OR_FUTURE'],
            'steady_ns':900,'ros_ns':1_700_000_000}),
        ('policy_final_published', {'source_instance_id':71,'source_sequence':2,
            'step_index':2,'transition_id':'r04c-step-2','publish_sequence':98,
            'steady_ns':750,'receipt_cdr_hex':'pinned-publication'}),
        ('NATIVE_APPLICATION_JOINED', policy_application),
    ], ingress=NS(safe_stop_source_id=70),
       final=NS(publisher_instance_id=80,
           publication_for_source_sequence=publication_for_source_sequence))
    # The receipt was emitted before the injected stale sample. Its later
    # status arrival is not a late POLICY publication; the verifier still
    # waits for exact native SAFE_STOP-zero application.
    assert verify_r04c_stale_rejection_and_zero(
        io, delayed_delivery_ns=800, step_index=2) is None
    io.events.append(('NATIVE_APPLICATION_JOINED', zero_application))
    result = verify_r04c_stale_rejection_and_zero(
        io, delayed_delivery_ns=800, step_index=2)
    assert result['stale_rejection_reasons'] == ['SCAN_STALE_OR_FUTURE']
    assert result['native_zero_application']['source_sequence'] == 9
    assert result['native_zero_application']['native_application_steady_ns'] == 950
    assert result['pre_delivery_policy_applications_observed_after_delivery'] == [{
        'source_sequence':2,'publish_sequence':98,'publication_steady_ns':750,
        'application_steady_ns':925}]

    from mecanum_nav_rl_interfaces.msg import CommandEnvelope
    io.events.insert(2, ('SAFETY_ACCEPTED', {'candidate_source':CommandEnvelope.SOURCE_POLICY,
        'candidate_sequence':2,'steady_ns':901}))
    with pytest.raises(RuntimeError, match='accepted the stale-scan POLICY step'):
        verify_r04c_stale_rejection_and_zero(io, delayed_delivery_ns=800, step_index=2)
    io.events.pop(2)
    io.events.insert(2, ('NATIVE_APPLICATION_JOINED', {'step_index':2,
        'source_instance_id':71,'source_sequence':2,'transition_id':'r04c-step-2',
        'steady_ns':902,'publish_sequence':100}))
    with pytest.raises(RuntimeError, match='without an exact pre-delivery publication'):
        verify_r04c_stale_rejection_and_zero(io, delayed_delivery_ns=800, step_index=2)
    io.events.pop(2)
    io.events.insert(2, ('policy_final_published', {'source_instance_id':71,
        'source_sequence':2,'step_index':2,'transition_id':'r04c-step-2',
        'publish_sequence':100,'steady_ns':850,'receipt_cdr_hex':'late-publication'}))
    with pytest.raises(RuntimeError, match='published POLICY after stale-scan callback'):
        verify_r04c_stale_rejection_and_zero(io, delayed_delivery_ns=800, step_index=2)


def test_r04c_exact_stale_b1_receipt_rejection_is_bound_to_applied_step_and_late_scan():
    from rclpy.serialization import serialize_message
    from mecanum_nav_rl_interfaces.msg import FinalIssuedCommandReceipt

    receipt = FinalIssuedCommandReceipt()
    receipt.step_index = 2
    receipt.transition_id = 'transition-r04c-2'
    receipt.source = FinalIssuedCommandReceipt.SOURCE_POLICY
    receipt.sequence = 2
    receipt.source_instance_id = 77
    receipt.final_publisher_instance_id = 88
    receipt.final_publish_sequence = 65
    error = ValueError('B1 transition commit rejected: POLICY issuance receipt is stale or invalid')
    events = [
        ('policy_adapter_issued', {'step_index':2,'sequence':2,'source_instance_id':77,
            'transition_id':'transition-r04c-2','steady_ns':100_000_000}),
        ('policy_final_published', {'step_index':2,'source_sequence':2,
            'source_instance_id':77,'transition_id':'transition-r04c-2',
            'steady_ns':150_000_000,'receipt_cdr_hex':serialize_message(receipt).hex()}),
        ('B1_POLICY_APPLICATION_BOUND', {'step_index':2,
            'transition_id':'transition-r04c-2','steady_ns':200_000_000}),
        ('B23_R04_DELIVERY_DELAYED_CALLBACK', {'case':'R04c',
            'delivery_ns':800_000_000,'source_stamp_ns':1_000_000_000}),
        ('b1_transition_committed', {'step_index':1}),
    ]
    result = verify_r04c_stale_issuance_commit_rejected(NS(events=events),
        step_index=2, error=error, error_steady_ns=700_000_000,
        delayed_delivery=events[3][1])
    assert result == {
        'blocked_step_index':2,'transition_id':'transition-r04c-2',
        'policy_issued_ns':100_000_000,'policy_receipt_ns':150_000_000,
        'policy_receipt_age_at_rejection_ns':550_000_000,
        'b1_rejection_observed_ns':700_000_000,
        'policy_application_ns':200_000_000,'scan_delivery_ns':800_000_000,
        'scan_source_stamp_ns':1_000_000_000,
        'b1_commit_rejected':True,'b1_transition_absent':True,
        'policy_application_preceded_delayed_scan':True}

    with pytest.raises(RuntimeError, match='not proven beyond 500 ms'):
        verify_r04c_stale_issuance_commit_rejected(NS(events=events),
            step_index=2, error=error, error_steady_ns=650_000_000,
            delayed_delivery=events[3][1])
    wrong_error = ValueError('some other B1 failure')
    with pytest.raises(RuntimeError, match='not the exact stale-issuance rejection'):
        verify_r04c_stale_issuance_commit_rejected(NS(events=events),
            step_index=2, error=wrong_error, error_steady_ns=700_000_000,
            delayed_delivery=events[3][1])
    events.append(('b1_transition_committed', {'step_index':2}))
    with pytest.raises(RuntimeError, match='committed the stale-issuance step'):
        verify_r04c_stale_issuance_commit_rejected(NS(events=events),
            step_index=2, error=error, error_steady_ns=700_000_000,
            delayed_delivery=events[3][1])


def test_r04c_failure_before_hook_arm_preserves_primary_error_and_event():
    events = []
    io = NS(now=lambda:1234,
        emit=lambda name, facts:events.append((name, facts)))
    original = TimeoutError('SAFE_STOP application timed out before hook arm')
    with pytest.raises(RuntimeError, match='TimeoutError: SAFE_STOP application timed out') as caught:
        require_r04c_fault_state(io, original)
    assert caught.value.__cause__ is original
    assert events == [('R04C_STEP_FAILED_BEFORE_FAULT_ARM', {
        'error_type':'TimeoutError',
        'error':'SAFE_STOP application timed out before hook arm',
        'steady_ns':1234})]
    io._r04_fault_state = {'case':'R04c','triggered':0,'scheduled':0,'delivered':0}
    assert require_r04c_fault_state(io, original) is io._r04_fault_state


def test_training_worker_routes_b1_events_through_worker_event_recorder():
    import ast
    import inspect
    from pathlib import Path
    from mecanum_nav_rl.runtime_simulation import b23_runner

    source = Path(inspect.getsourcefile(b23_runner)).read_bytes()
    tree = ast.parse(source)
    worker = next(node for node in tree.body
        if isinstance(node, ast.AsyncFunctionDef) and node.name == 'training_child')
    adapter = next(node for node in ast.walk(worker)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
        and node.func.id == 'LocalTrainingB1Adapter')
    emitter = next(item.value for item in adapter.keywords if item.arg == 'emit')
    assert (isinstance(emitter, ast.Attribute) and emitter.attr == 'emit'
        and isinstance(emitter.value, ast.Name) and emitter.value.id == 'io'), ast.dump(emitter)
    from mecanum_nav_rl.runtime_simulation.b23_runner import TrainingWorkerIO
    seen = []
    recorder = TrainingWorkerIO.__new__(TrainingWorkerIO)
    recorder.events = []
    recorder._accepted_policy_event_keys = set()
    recorder._event_sink = lambda name, facts: seen.append((name, facts))
    facts = {'step_index':1,'transition_id':'transition-1'}
    recorder._emit('b1_transition_committed', facts)
    assert recorder.events == [('b1_transition_committed', facts)]
    assert seen == [('b1_transition_committed', facts)]


def test_r04a_accepts_exact_applied_zero_when_latest_safety_tick_is_ahead():
    from mecanum_nav_rl_interfaces.msg import CommandEnvelope
    proof = {'publisher_instance_id':80, 'final_publish_sequence':99,
        'source_sequence':42, 'native_iteration':151, 'native_stamp_ns':1_510_000_000,
        'native_application_steady_ns':500}
    io = NS(final=NS(publisher_instance_id=80),
        ingress=NS(backend_state=NS(applied_receipt_valid=True,
            local_zero_override=False, fault_flags=0,
            applied_final_publisher_instance_id=80, applied_final_publish_sequence=99)),
        safety=NS(local_training=NS(last_output=NS(
            source=CommandEnvelope.SOURCE_SAFE_STOP, sequence=43,
            twist=NS(linear=NS(x=0., y=0., z=0.),
                angular=NS(x=0., y=0., z=0.))))))

    result = verify_r04a_zero_baseline(io, checked={'native_zero_application':proof})

    assert result['current_native_publish_sequence'] == 99
    assert result['current_safety_sequence'] == 43
    assert result['proven_post_rejection_zero'] == proof
    io.ingress.backend_state.applied_final_publish_sequence = 98
    with pytest.raises(RuntimeError, match='lost its healthy applied-zero baseline'):
        verify_r04a_zero_baseline(io, checked={'native_zero_application':proof})


def test_r04a_accepts_watchdog_zero_after_exact_applied_zero_proof():
    from mecanum_nav_rl_interfaces.msg import CommandEnvelope, SimulationContactState
    proof = {'publisher_instance_id':80, 'final_publish_sequence':99,
        'source_sequence':42, 'native_iteration':151, 'native_stamp_ns':1_510_000_000,
        'native_application_steady_ns':500}
    io = NS(final=NS(publisher_instance_id=80),
        ingress=NS(backend_state=NS(applied_receipt_valid=False,
            local_zero_override=True, actuator_inhibited=True,
            fault_flags=(SimulationContactState.FAULT_COMMAND_SEQUENCE
                | SimulationContactState.FAULT_COMMAND_STALE)),
            backend_received_ns=600),
        safety=NS(local_training=NS(last_output=NS(
            source=CommandEnvelope.SOURCE_SAFE_STOP, sequence=43,
            twist=NS(linear=NS(x=0., y=0., z=0.),
                angular=NS(x=0., y=0., z=0.))))))

    result = verify_r04a_zero_baseline(io, checked={'native_zero_application':proof})

    assert result['native_zero_mode'] == 'watchdog_emergency_zero_after_applied_receipt'
    assert result['proven_post_rejection_zero'] == proof
    assert result['actuator_inhibited'] is True
    assert result['current_backend_status_received_ns'] == 600
    io.ingress.backend_state.actuator_inhibited = False
    with pytest.raises(RuntimeError, match='lost its healthy applied-zero baseline'):
        verify_r04a_zero_baseline(io, checked={'native_zero_application':proof})


def test_r04a_blocked_slot_distinguishes_prebegin_timeout_from_pending_abort():
    lifecycle = NS(snapshot=NS(active_transition_identity=None, step_index=1))
    result = abort_r04a_pending_step_if_active(lifecycle, expected_step_index=2)
    assert result == {'disposition':'NOT_STARTED','step_index':2,
        'last_committed_step_index':1}
    lifecycle.abort_step = lambda _reason: pytest.fail('must not abort a nonexistent B1 step')

    active = NS(step_index=2)
    lifecycle.snapshot = NS(active_transition_identity=active, step_index=1)
    lifecycle.abort_step = lambda reason: (setattr(lifecycle, 'abort_reason', reason)
        or NS(status='aborted'))
    result = abort_r04a_pending_step_if_active(lifecycle, expected_step_index=2)
    assert result == {'disposition':'ABORTED','step_index':2,'abort_status':'aborted'}
    assert lifecycle.abort_reason == 'R04a_delayed_input_blocked_next_slot'

    lifecycle.snapshot = NS(active_transition_identity=NS(step_index=3), step_index=1)
    with pytest.raises(RuntimeError, match='pending B1 identity differs'):
        abort_r04a_pending_step_if_active(lifecycle, expected_step_index=2)


def test_r04a_timeout_detail_is_saved_inside_exception_handler():
    tree = ast.parse(Path(runner_module.__file__).read_bytes())
    handler = next(node for node in ast.walk(tree)
        if isinstance(node, ast.ExceptHandler) and node.name == 'error'
        and any(isinstance(child, ast.Call) and isinstance(child.func, ast.Name)
            and child.func.id == 'abort_r04a_pending_step_if_active'
            for statement in node.body for child in ast.walk(statement)))
    saved = next(node for node in ast.walk(handler)
        if isinstance(node, ast.Assign)
        and any(isinstance(target, ast.Name) and target.id == 'blocked_step_timeout'
            for target in node.targets))
    assert isinstance(saved.value, ast.Call)
    assert isinstance(saved.value.func, ast.Name) and saved.value.func.id == 'repr'
    assert isinstance(saved.value.args[0], ast.Name) and saved.value.args[0].id == 'error'
    outcome = next(node for node in ast.walk(tree)
        if isinstance(node, ast.Dict) and any(isinstance(key, ast.Constant)
            and key.value == 'blocked_step_timeout' for key in node.keys))
    value = outcome.values[outcome.keys.index(next(key for key in outcome.keys
        if isinstance(key, ast.Constant) and key.value == 'blocked_step_timeout'))]
    assert isinstance(value, ast.Name) and value.id == 'blocked_step_timeout'


@pytest.mark.parametrize('case,reason', [('R04c','SCAN_STALE_OR_FUTURE')])
def test_r04_assessment_requires_delayed_source_and_real_safety_rejection(case, reason):
    from mecanum_nav_rl_interfaces.msg import CommandEnvelope
    delayed = 1_000_000_000
    io = NS(policy_source_id=9, events=[
        ('B23_R04_DELIVERY_DELAY_SCHEDULED', {'case':case,'delay_s':.3,
            'callback_received_ns':0,'source_stamp_ns':77}),
        ('B23_R04_DELIVERY_DELAYED_CALLBACK', {'case':case,'delay_s':.3,
            'delivery_ns':delayed,'source_stamp_ns':77}),
        ('SAFETY_REJECTED', {'reasons':[reason],'steady_ns':delayed+1,
            'ros_ns':1_000_000_000}),
        ('SAFETY_ACCEPTED', {'candidate_sequence':1,
            'candidate_source':CommandEnvelope.SOURCE_POLICY,
            'candidate_source_instance_id':9,'steady_ns':delayed+2}),
    ])
    assert verify_r04_stale_delivery(io, case=case, policy_step_index=1)['fresh_policy_recovery'] is True
    io.events = [row for row in io.events if row[0] != 'SAFETY_REJECTED']
    with pytest.raises(RuntimeError, match='actual Safety stale rejection'):
        verify_r04_stale_delivery(io, case=case, policy_step_index=1)


def test_final_publication_view_selects_retained_receipt_for_exact_safety_sequence():
    from rclpy.serialization import serialize_message
    from mecanum_nav_rl_interfaces.msg import FinalIssuedCommandReceipt
    from mecanum_nav_rl.core.issued_command_cutoff import ReceiptSource
    from mecanum_nav_rl.runtime_simulation.b23_runner import FinalPublicationView
    expected = FinalIssuedCommandReceipt()
    expected.source = expected.SOURCE_SAFE_STOP
    expected.sequence = 31
    expected.source_instance_id = 44
    expected.final_publisher_instance_id = 55
    expected.final_publish_sequence = 20
    expected.final_command.linear.x = expected.final_command.linear.y = 0.
    expected.final_command.angular.z = 0.
    view = FinalPublicationView(55)
    view.ingress = NS(
        receipts=[
            NS(source=ReceiptSource.SAFE_STOP, source_sequence=31,
                final_publisher_instance_id=55, final_publish_sequence=20),
            NS(source=ReceiptSource.SAFE_STOP, source_sequence=32,
                final_publisher_instance_id=55, final_publish_sequence=21),
        ],
        _receipt_bytes={20:serialize_message(expected)},
    )
    selected = view.publication_for_source_sequence(
        source=FinalIssuedCommandReceipt.SOURCE_SAFE_STOP, sequence=31)
    assert selected is not None
    assert selected.sequence == 31 and selected.final_publish_sequence == 20
    assert view.publication_for_source_sequence(
        source=FinalIssuedCommandReceipt.SOURCE_SAFE_STOP, sequence=30) is None


def test_final_publication_view_joins_repeated_source_sequence_to_exact_output():
    from collections import OrderedDict
    import threading
    from rclpy.serialization import serialize_message
    from mecanum_nav_rl.core.issued_command_cutoff import (
        IssuedCommandReceiptView, ReceiptSource)
    from mecanum_nav_rl.core.lifecycle_types import EpisodeLifecycleIdentity
    from mecanum_nav_rl_interfaces.msg import CommandEnvelope, FinalIssuedCommandReceipt
    from mecanum_nav_rl.runtime_simulation.b23_runner import FinalPublicationView

    identity = EpisodeLifecycleIdentity(2, 3, 4)
    output = CommandEnvelope()
    output.header.frame_id = 'base_link'
    output.header.stamp.sec, output.header.stamp.nanosec = 11, 20_000_000
    output.source, output.sequence, output.source_instance_id = (
        CommandEnvelope.SOURCE_POLICY, 29, 35866929034594931)
    output.episode_generation, output.reset_epoch, output.runtime_generation = 2, 3, 4
    output.twist.linear.x, output.twist.linear.y, output.twist.angular.z = 0.1, -0.02, 0.03

    def record(publish_sequence, stamp_ns, source_id=output.source_instance_id):
        sec, nanosec = divmod(stamp_ns, 1_000_000_000)
        receipt = FinalIssuedCommandReceipt()
        receipt.header.frame_id = 'base_link'
        receipt.header.stamp.sec, receipt.header.stamp.nanosec = sec, nanosec
        receipt.episode_generation, receipt.reset_epoch, receipt.runtime_generation = 2, 3, 4
        receipt.source, receipt.sequence = output.source, output.sequence
        receipt.source_instance_id = source_id
        receipt.final_publisher_instance_id = 55
        receipt.final_publish_sequence = publish_sequence
        receipt.final_command.linear.x = output.twist.linear.x
        receipt.final_command.linear.y = output.twist.linear.y
        receipt.final_command.angular.z = output.twist.angular.z
        view = IssuedCommandReceiptView(
            publish_stamp_ns=stamp_ns, final_publisher_instance_id=55,
            final_publish_sequence=publish_sequence, source=ReceiptSource.POLICY,
            source_instance_id=source_id, source_sequence=29, step_index=29,
            transition_id='step-29', lifecycle=identity, session_id='session',
            ingress_config_hash='a'*64, final_command=(0.1, -0.02, 0.03),
            received_steady_ns=publish_sequence, frame_id='base_link', admission_valid=True)
        return view, serialize_message(receipt)

    stale, stale_bytes = record(1717, 11_010_000_000)
    wrong_identity, wrong_identity_bytes = record(1718, 11_020_000_000, source_id=7)
    exact, exact_bytes = record(1719, 11_020_000_000)
    view = FinalPublicationView(55)
    view.ingress = NS(receipts=[stale], lock=threading.RLock(),
        _receipt_bytes=OrderedDict([(1717, stale_bytes)]))

    # Reproduce the R08 ordering: publication 1718 is the last Safety output,
    # but only 1717 has reached this worker's receipt view. The old sequence
    # join returns 1717 even though its timestamp is stale for the output.
    assert view.publication_for_source_sequence(
        source=output.source, sequence=output.sequence).final_publish_sequence == 1717
    assert view.publication_for_output(output) is None
    view.ingress.receipts.extend((wrong_identity, exact))
    view.ingress._receipt_bytes.update([(1718, wrong_identity_bytes), (1719, exact_bytes)])
    selected = view.publication_for_output(output)
    assert selected is not None
    assert selected.final_publish_sequence == 1719
    assert selected.source_instance_id == output.source_instance_id
    assert (selected.header.stamp.sec, selected.header.stamp.nanosec) == (11, 20_000_000)


def test_final_publication_view_close_lookup_uses_newest_receipt_for_same_key():
    from collections import OrderedDict
    import threading
    from rclpy.serialization import serialize_message
    from mecanum_nav_rl.core.issued_command_cutoff import (
        IssuedCommandReceiptView, ReceiptSource)
    from mecanum_nav_rl.core.lifecycle_types import EpisodeLifecycleIdentity
    from mecanum_nav_rl_interfaces.msg import CommandEnvelope, FinalIssuedCommandReceipt
    from mecanum_nav_rl.runtime_simulation.b23_runner import FinalPublicationView

    identity = EpisodeLifecycleIdentity(2, 3, 4)
    output = CommandEnvelope()
    output.header.frame_id = 'base_link'
    output.header.stamp.sec, output.header.stamp.nanosec = 11, 20_000_000
    output.source, output.sequence, output.source_instance_id = (
        CommandEnvelope.SOURCE_POLICY, 29, 35866929034594931)
    output.episode_generation, output.reset_epoch, output.runtime_generation = 2, 3, 4
    output.twist.linear.x, output.twist.linear.y, output.twist.angular.z = 0.1, -0.02, 0.03

    def record(publish_sequence, stamp_ns, source_id=output.source_instance_id):
        sec, nanosec = divmod(stamp_ns, 1_000_000_000)
        receipt = FinalIssuedCommandReceipt()
        receipt.header.frame_id = 'base_link'
        receipt.header.stamp.sec, receipt.header.stamp.nanosec = sec, nanosec
        receipt.episode_generation, receipt.reset_epoch, receipt.runtime_generation = 2, 3, 4
        receipt.source, receipt.sequence = output.source, output.sequence
        receipt.source_instance_id = source_id
        receipt.final_publisher_instance_id = 55
        receipt.final_publish_sequence = publish_sequence
        receipt.final_command.linear.x = output.twist.linear.x
        receipt.final_command.linear.y = output.twist.linear.y
        receipt.final_command.angular.z = output.twist.angular.z
        view = IssuedCommandReceiptView(
            publish_stamp_ns=stamp_ns, final_publisher_instance_id=55,
            final_publish_sequence=publish_sequence, source=ReceiptSource.POLICY,
            source_instance_id=source_id, source_sequence=29, step_index=29,
            transition_id='step-29', lifecycle=identity, session_id='session',
            ingress_config_hash='a'*64, final_command=(0.1, -0.02, 0.03),
            received_steady_ns=publish_sequence, frame_id='base_link', admission_valid=True)
        return view, serialize_message(receipt)

    stale, stale_bytes = record(1717, 11_020_000_000)
    newest, newest_bytes = record(1718, 11_030_000_000)
    wrong_identity, wrong_bytes = record(1719, 11_040_000_000, source_id=7)
    view = FinalPublicationView(55)
    view.ingress = NS(receipts=[stale, newest, wrong_identity], lock=threading.RLock(),
        _receipt_bytes=OrderedDict([
            (1717, stale_bytes), (1718, newest_bytes), (1719, wrong_bytes)]))

    selected = view.latest_publication_for_output(output)
    assert selected is not None
    assert selected.final_publish_sequence == 1718
    assert selected.source_instance_id == output.source_instance_id
    assert (selected.header.stamp.sec, selected.header.stamp.nanosec) == (11, 30_000_000)


def test_r02_order_assessment_requires_actual_native_gate_timestamps(tmp_path):
    import json
    path=tmp_path/'native-events.jsonl'
    rows=[
        {'kind':'B23_POLICY_RECEIPT_INGRESS','fields':{'step':'1','receive_ns':'300'}},
        {'kind':'B23_ADMISSION_ACCEPTED','fields':{'receive_ns':'100','processed_ns':'200'}},
    ]
    path.write_text(''.join(json.dumps(row)+'\n' for row in rows))
    assert verify_r02_policy_order(tmp_path,case='R02a',step_started_ns=50)['order']=='admission_before_receipt'
    rows[0]['fields']['receive_ns']='150'
    rows[1]['fields']['receive_ns']='100'; rows[1]['fields']['processed_ns']='200'
    rows[0]['fields']['sequence']='53'
    rows.append({'kind':'B23_RECEIPT_GATE_RESULT','fields':{
        'source':'1','key':'53','disposition':'3','reason':'accepted_once','steady_ns':'208'}})
    path.write_text(''.join(json.dumps(row)+'\n' for row in rows))
    result=verify_r02_policy_order(tmp_path,case='R02b',step_started_ns=50)
    assert result['order']=='receipt_before_admission', result
    assert result['receipt_residence_ns']==58, result
    rows[0]['fields']['receive_ns']='300'
    path.write_text(''.join(json.dumps(row)+'\n' for row in rows))
    with pytest.raises(RuntimeError,match='order mismatch'):
        verify_r02_policy_order(tmp_path,case='R02b',step_started_ns=50)


def test_r02a_wait_target_binds_native_admission_to_current_sample_and_session():
    rows=[
        {'kind':'B23_ADMISSION_ACCEPTED','fields':{
            'receive_ns':'101','processed_ns':'110','sample':'37',
            'session':'session-a','backend':'8','ingress':'9'}},
        {'kind':'B23_ADMISSION_ACCEPTED','fields':{
            'receive_ns':'102','processed_ns':'111','sample':'38',
            'session':'wrong-session','backend':'8','ingress':'9'}},
        {'kind':'B23_ADMISSION_ACCEPTED','fields':{
            'receive_ns':'103','processed_ns':'112','sample':'38',
            'session':'session-a','backend':'7','ingress':'9'}},
        {'kind':'B23_ADMISSION_ACCEPTED','fields':{
            'receive_ns':'104','processed_ns':'113','sample':'38',
            'session':'session-a','backend':'8','ingress':'9'}},
    ]
    selected=r02a_native_admission_row(rows,sample_sequence=38,
        session_id='session-a',backend_instance_id=8,ingress_instance_id=9,
        step_started_ns=100)
    assert selected==rows[3]
    assert r02a_native_admission_row(rows,sample_sequence=39,
        session_id='session-a',backend_instance_id=8,ingress_instance_id=9,
        step_started_ns=100) is None


def test_r02b_measures_receipt_residence_until_matching_native_gate_acceptance(tmp_path):
    import json
    path=tmp_path/'native-events.jsonl'
    admission_receive_ns=1_000_000_000
    receipt_ns=admission_receive_ns+2_600_000
    admission_processed_ns=receipt_ns+5_600_000
    gate_accepted_ns=admission_processed_ns+175_000
    # The receipt ingress is earlier than native admission processing; the
    # matching gate result proves the same publication was applied after that
    # admission, and its measured residence remains within 40 ms.
    rows=[
        {'kind':'B23_POLICY_RECEIPT_INGRESS','fields':{
            'step':'1','sequence':'53','receive_ns':str(receipt_ns)}},
        {'kind':'B23_ADMISSION_ACCEPTED','fields':{
            'receive_ns':str(admission_receive_ns),'processed_ns':str(admission_processed_ns)}},
        {'kind':'B23_RECEIPT_GATE_RESULT','fields':{
            'source':'1','key':'53','disposition':'3','reason':'accepted_once',
            'steady_ns':str(gate_accepted_ns)}},
    ]
    path.write_text(''.join(json.dumps(row)+'\n' for row in rows))
    result=verify_r02_policy_order(tmp_path,case='R02b',step_started_ns=admission_receive_ns-1)
    assert result['order']=='receipt_before_admission', result
    assert result['receipt_residence_ns']==5_775_000, result
    assert result['receipt_to_admission_ns']==5_600_000, result

    rows[2]['fields']['reason']='coalesced_gap'
    path.write_text(''.join(json.dumps(row)+'\n' for row in rows))
    coalesced=verify_r02_policy_order(
        tmp_path,case='R02b',step_started_ns=admission_receive_ns-1)
    assert coalesced['receipt_residence_ns']==5_775_000, coalesced
    rows[2]['fields']['reason']='accepted_once'

    rows[2]['fields']['steady_ns']=str(receipt_ns+40_000_001)
    path.write_text(''.join(json.dumps(row)+'\n' for row in rows))
    with pytest.raises(RuntimeError,match='40 ms bounded gate hold'):
        verify_r02_policy_order(tmp_path,case='R02b',step_started_ns=admission_receive_ns-1)

    rows[2]['fields']['steady_ns']=str(gate_accepted_ns)
    rows[2]['fields']['key']='54'
    path.write_text(''.join(json.dumps(row)+'\n' for row in rows))
    with pytest.raises(RuntimeError,match='lacks accepted native gate result'):
        verify_r02_policy_order(tmp_path,case='R02b',step_started_ns=admission_receive_ns-1)


def test_r01b_requires_native_unexpected_pause_and_zero_without_reset_commit():
    from mecanum_nav_rl_interfaces.srv import LocalTrainingBackendControl as Control
    from mecanum_nav_rl.runtime_simulation.local_training_coordinator import BackendControlError
    response = Control.Response()
    response.result = response.RESULT_REJECTED
    response.reason_code = response.REASON_BARRIER_INVALID
    ack = NS(response=response, request=NS(request_sequence=24))
    error = BackendControlError('backend rejected pause', ack)
    native_latch = {'kind':'B23_PAUSE_FAILURE_LATCHED', 'run_id':'B23_TEST_R01B',
        'invocation_id':'inv-1', 'server_leader_pid':777,
        'raw_record':{'event':'owned_process_output', 'facts':{
            'process':'server', 'pid':777, 'command':['gz','sim','-v','3']}},
        'fields':{'detail':'UNEXPECTED_PAUSE','reason':str(response.REASON_BARRIER_INVALID),
            'fault_flags':'1','local_zero_override':'1','policy_open':'0',
            'reset_pause_failed':'1','binding_revision':'2','steady_ns':'900'}}
    io = NS(events=[('FAULT_HOOK_EXTERNAL_PAUSE_AFTER_W1', {'sequence': 11})],
        descriptor={'run_id':'B23_TEST_R01B','invocation_id':'inv-1'})
    result = verify_r01b_external_pause_rejection(io, error, native_latch)
    assert result == {'reason_code': response.REASON_BARRIER_INVALID,
        'request_sequence': 24, 'native_fault_flags': 1, 'local_zero_override': True,
        'native_latch_steady_ns':900, 'native_latch_server_pid':777,
        'no_pose_mutation': True, 'no_observation0_commit': True}
    io.events.append(('B1_RESET_COMMITTED', {}))
    with pytest.raises(RuntimeError, match='continued reset'):
        verify_r01b_external_pause_rejection(io, error, native_latch)
    io.events = [('FAULT_HOOK_EXTERNAL_PAUSE_AFTER_W1', {})]
    native_latch['fields']['local_zero_override'] = '0'
    with pytest.raises(RuntimeError, match='state evidence mismatch'):
        verify_r01b_external_pause_rejection(io, error, native_latch)
    native_latch['fields']['local_zero_override'] = '1'
    native_latch['invocation_id'] = 'different-invocation'
    with pytest.raises(RuntimeError, match='state evidence mismatch'):
        verify_r01b_external_pause_rejection(io, error, native_latch)


def test_r01b_latch_wait_allows_only_the_expected_native_context_fault(tmp_path):
    import asyncio, json
    from mecanum_nav_rl_interfaces.msg import SimulationContactState
    from mecanum_nav_rl.runtime_simulation.b23_runner import await_r01b_unexpected_pause_latch
    value, _clock = worker()
    value.deadline_ns = value.now() + 20_000_000
    value.ingress.backend_state = NS(
        fault_flags=SimulationContactState.FAULT_CONTEXT, local_zero_override=True)
    path = tmp_path/'native-events.jsonl'
    path.write_text(json.dumps({'kind':'B23_PAUSE_FAILURE_LATCHED',
        'fields':{'detail':'UNEXPECTED_PAUSE'}})+'\n')
    result = asyncio.run(await_r01b_unexpected_pause_latch(value, path))
    assert result['kind'] == 'B23_PAUSE_FAILURE_LATCHED'

    value, _clock = worker()
    value.ingress.backend_state = NS(fault_flags=SimulationContactState.FAULT_CLOCK,
        local_zero_override=True)
    with pytest.raises(RuntimeError, match='native fault flags='):
        asyncio.run(await_r01b_unexpected_pause_latch(value, path))


def test_r01c_d_wait_bounded_for_native_fault_status_after_expired_ack():
    from mecanum_nav_rl_interfaces.srv import LocalTrainingBackendControl as Control
    from mecanum_nav_rl.runtime_simulation.local_training_coordinator import BackendControlError
    response = Control.Response()
    response.result = response.RESULT_REJECTED
    response.reason_code = response.REASON_CONTROL_EXPIRED
    error = BackendControlError('native pause ACK expired', NS(response=response))
    clock = NS(ns=10_000_000_000)
    state = NS(fault_flags=0, local_zero_override=False)
    async def pause(duration):
        clock.ns += int(duration * 1e9)
        if clock.ns >= 10_050_000_000:
            state.fault_flags, state.local_zero_override = 1, True
    io = NS(events=[], now=lambda:clock.ns, pause=pause, deadline_ns=11_000_000_000,
        ingress=NS(backend_state=state))
    result = asyncio.run(verify_r01_pause_ack_failure(io, error))
    assert result['reason_code'] == response.REASON_CONTROL_EXPIRED
    assert result['native_fault_flags'] == 1 and result['local_zero_override'] is True
    assert result['no_pose_mutation'] and result['no_observation0_commit']
    io.events.append(('B1_RESET_COMMITTED', {}))
    with pytest.raises(RuntimeError, match='continued reset'):
        asyncio.run(verify_r01_pause_ack_failure(io, TimeoutError('late ACK')))


def test_r01c_d_fail_when_native_fault_status_never_arrives():
    clock = NS(ns=20_000_000_000)
    async def pause(duration): clock.ns += int(duration * 1e9)
    io = NS(events=[], now=lambda:clock.ns, pause=pause, deadline_ns=21_000_000_000,
        ingress=NS(backend_state=NS(fault_flags=0, local_zero_override=False)))
    with pytest.raises(RuntimeError, match='did not retain native fault and zero override'):
        asyncio.run(verify_r01_pause_ack_failure(io, TimeoutError('bounded fault timeout')))


def test_r01c_d_preserves_unrelated_reset_error_before_pause_ack_hook():
    io = NS(events=[], now=lambda: 20_000_000_000, pause=lambda _duration: None,
        deadline_ns=21_000_000_000,
        ingress=NS(backend_state=NS(fault_flags=0, local_zero_override=False)))
    original = ValueError('stationary scan window missed reset deadline')
    with pytest.raises(RuntimeError, match='pause ACK fault was not reached') as caught:
        asyncio.run(verify_r01_pause_ack_failure(io, original))
    assert 'stationary scan window missed reset deadline' in str(caught.value)
    assert caught.value.__cause__ is original


class Clock:
    def __init__(self): self.ns = 1_000_000_000
    def now(self): return self.ns
    async def pause(self, seconds):
        self.ns += round(seconds * 10**9)
        await asyncio.sleep(0)


def worker():
    from collections import deque
    value = TrainingWorkerIO.__new__(TrainingWorkerIO)
    clock = Clock()
    value.now, value.pause = clock.now, clock.pause
    value._pending_future_receipts_lock = threading.Lock()
    value._pending_future_receipts = deque()
    value.deadline_ns = clock.ns + 100_000_000
    value.stop_requested, value.abort_requested = False, None
    value.pump_error, value.expected_paused = None, True
    value.last_clock_ns, value.last_clock_advance_ns = 0, clock.ns
    value.node = NS(get_clock=lambda: NS(now=lambda: NS(nanoseconds=0)))
    value.node.get_service_names_and_types = lambda: []
    value.world_client = NS(service_is_ready=lambda: True)
    value.emit = lambda _name, _facts: None
    value.ingress = NS(fault=None, backend_state=None, backend_received_ns=clock.ns,
        lock=threading.RLock())
    async def refresh_zero_before_pending_bind(*, deadline_ns):
        return {'test_witness': True, 'deadline_ns': deadline_ns}
    value.refresh_zero_before_pending_bind = refresh_zero_before_pending_bind
    return value, clock


def test_pending_policy_is_held_synchronously_after_safety_stop_revokes_admission():
    value, _clock = worker()
    holds = []
    events = []
    output = NS(source=4, sequence=199)
    value.safety = NS(local_training=NS(last_output=output,
        set_policy_hold=lambda hold: holds.append(hold)))
    value.ingress.pending_ack = object()
    value.events = []
    value._accepted_policy_event_keys = set()
    value._event_sink = lambda name, facts: events.append((name, dict(facts)))

    facts = {'source':4, 'sequence':199, 'candidate_source':1,
        'candidate_sequence':6, 'reasons':['NOISY_STALE_OR_FUTURE']}
    TrainingWorkerIO._emit(value, 'SAFETY_REJECTED', facts)

    assert holds == [True]
    assert facts['pending_policy_held_after_safe_stop'] is True
    assert events == [('SAFETY_REJECTED', facts)]
    assert value.events == [('SAFETY_REJECTED', facts)]


def test_worker_orchestration_pump_does_not_own_ros_executor_spin():
    value, _clock = worker()
    value.executor = NS(wait_for_ready_callbacks=lambda **_kwargs: pytest.fail(
        'orchestration loop must not spin the worker ROS executor'))
    value.safety_executor_error = None
    value.worker_executor_error = None
    value._event_sink_owner = None
    value._pending_future_receipts = []
    value._deliver_future_ground_truth_after_clock = lambda: None
    value._deliver_future_receipts_after_clock = lambda: None
    value._deliver_r04d_ingress_lifecycle_if_due = lambda: None
    value.pause = lambda _seconds: stop_after_one_turn(value)
    asyncio.run(value._pump())
    assert value.stop_requested is True
    assert value.pump_error is None


def test_worker_executor_spin_runs_until_owned_stop_and_propagates_failure():
    from rclpy.executors import TimeoutException
    stop = threading.Event()
    callbacks, waits, yields = [], [], []

    class Handler:
        def __call__(self):
            callbacks.append(len(callbacks) + 1)
            if len(callbacks) == 3:
                stop.set()
        def exception(self): return None
        def result(self): return None

    class FakeExecutor:
        def __init__(self):
            self.ready = [Handler() for _ in range(3)]
        def wait_for_ready_callbacks(self, *, timeout_sec):
            waits.append(timeout_sec)
            if self.ready:
                return self.ready.pop(0), None, None
            raise TimeoutException()

    spin_worker_executor_until_stopped(FakeExecutor(), stop,
        timeout_s=0.002, yield_fn=lambda duration: yields.append(duration))
    assert callbacks == [1, 2, 3]
    assert waits == [0.002, 0.002, 0.002, 0.002]
    assert yields == [0]

    class FailedExecutor:
        def wait_for_ready_callbacks(self, *, timeout_sec):
            raise RuntimeError('worker executor fake failure')

    with pytest.raises(RuntimeError, match='worker executor fake failure'):
        spin_worker_executor_until_stopped(FailedExecutor(), threading.Event(),
            yield_fn=lambda _duration: None)


def test_worker_executor_idle_wait_preserves_ready_delivery_and_identity():
    """Wait-set đánh thức callback ngay khi ready, kể cả giữa hai timeout."""
    from rclpy.executors import TimeoutException
    worker = object.__new__(TrainingWorkerIO)
    worker.worker_executor_stop = threading.Event()
    worker.worker_executor_error = None
    clock = {'ns': 0}
    expected = [(25_000_000, 1, 101), (35_000_000, 2, 102), (45_000_000, 3, 103)]
    delivered, timeouts = [], []

    class Handler:
        def __init__(self, row): self.row = row
        def __call__(self):
            delivered.append((self.row[1], self.row[2], clock['ns']))
            if len(delivered) == len(expected): worker.worker_executor_stop.set()
        def exception(self): return None
        def result(self): return None

    class Executor:
        def __init__(self): self.pending = list(expected)
        def wait_for_ready_callbacks(self, *, timeout_sec):
            end = clock['ns'] + round(timeout_sec * 1_000_000_000)
            if self.pending and self.pending[0][0] <= end:
                row = self.pending.pop(0)
                clock['ns'] = max(clock['ns'], row[0])
                return Handler(row), None, None
            clock['ns'] = end
            timeouts.append(end)
            raise TimeoutException()

    worker.executor = Executor()
    worker._spin_worker_executor()
    assert worker.worker_executor_error is None
    assert delivered == [(sequence, identity, at) for at, sequence, identity in expected]
    assert len(timeouts) <= 4
    assert runner_module.WORKER_EXECUTOR_WAIT_S == .002


@pytest.mark.parametrize('failure_site', ['wait', 'handler'])
def test_worker_executor_failure_remains_latched(failure_site):
    worker = object.__new__(TrainingWorkerIO)
    worker.worker_executor_stop = threading.Event()
    worker.worker_executor_error = None
    worker.emit = lambda *_: None
    worker.now = lambda: 1

    class Executor:
        def wait_for_ready_callbacks(self, *, timeout_sec):
            if failure_site == 'wait':
                raise ValueError('worker fixture failure')
            class Handler:
                def __call__(self): raise ValueError('worker fixture failure')
            return Handler(), None, None

    worker.executor = Executor()
    worker._spin_worker_executor()
    assert isinstance(worker.worker_executor_error, ValueError)
    assert str(worker.worker_executor_error) == 'worker fixture failure'
    assert worker.abort_requested == 'WORKER_EXECUTOR_FAILED'


def test_backend_status_executor_drains_ready_application_rows_in_bounded_batches():
    from rclpy.executors import TimeoutException
    stop = threading.Event()
    callbacks, waits, yields = [], [], []

    class Handler:
        def __call__(self):
            callbacks.append(len(callbacks) + 1)
            if len(callbacks) == 3:
                stop.set()
        def exception(self): return None
        def result(self): return None

    class FakeExecutor:
        def __init__(self): self.ready = [Handler() for _ in range(3)]
        def wait_for_ready_callbacks(self, *, timeout_sec):
            waits.append(timeout_sec)
            if self.ready: return self.ready.pop(0), None, None
            raise TimeoutException()

    slow_cycles=[]
    spin_backend_status_executor_until_stopped(FakeExecutor(), stop,
        wait_timeout_s=0.002, budget_ns=2_000_000,
        max_callbacks=64, yield_fn=lambda duration: yields.append(duration),
        cycle_observer=slow_cycles.append, diagnostic_threshold_ns=1)
    assert callbacks == [1, 2, 3]
    assert waits == [0.002, 0.002, 0.002, 0.002]
    assert yields == [0]
    assert len(slow_cycles) == 1
    assert slow_cycles[0]['wait_calls'] == 4
    assert slow_cycles[0]['last_entity_type'] == 'NoneType'
    assert slow_cycles[0]['spin_once']['wall_ns'] > 0


def test_backend_default_idle_wait_preserves_ready_order_and_receive_identity():
    """Mô phỏng wait-set đánh thức theo ready, không sleep đủ timeout."""
    from rclpy.executors import TimeoutException
    stop = threading.Event()
    clock = {'ns': 0}
    expected = [(25_000_000, 1, 101), (35_000_000, 2, 102), (45_000_000, 3, 103)]
    delivered, calls, timeouts = [], [], []

    class Handler:
        def __init__(self, row): self.row = row
        def __call__(self):
            delivered.append((self.row[1], self.row[2], clock['ns']))
            if len(delivered) == len(expected): stop.set()
        def exception(self): return None
        def result(self): return None

    class Executor:
        def __init__(self): self.pending = list(expected)
        def wait_for_ready_callbacks(self, *, timeout_sec):
            calls.append(timeout_sec)
            end = clock['ns'] + round(timeout_sec * 1_000_000_000)
            if self.pending and self.pending[0][0] <= end:
                row = self.pending.pop(0); clock['ns'] = max(clock['ns'], row[0])
                return Handler(row), None, None
            clock['ns'] = end; timeouts.append(clock['ns'])
            raise TimeoutException()

    spin_backend_status_executor_until_stopped(Executor(), stop, yield_fn=lambda _: None)
    assert delivered == [(sequence, identity, at) for at, sequence, identity in expected]
    assert len(timeouts) <= 4 and len(calls) <= 8
    assert runner_module.WORKER_EXECUTOR_WAIT_S == .002


@pytest.mark.parametrize('failure_site', ['wait', 'handler'])
def test_backend_executor_callback_error_remains_latched(failure_site):
    """Lỗi thật của handler vẫn tới pump, không bị timeout ẩn."""
    worker = object.__new__(TrainingWorkerIO)
    worker.backend_status_executor_stop = threading.Event()
    worker.backend_status_executor_error = None
    worker._gil_cond_probe = None

    class Executor:
        def wait_for_ready_callbacks(self, *, timeout_sec):
            if failure_site == 'wait':
                raise ValueError('backend fixture failure')
            class Handler:
                def __call__(self): raise ValueError('backend fixture failure')
            return Handler(), None, None

    worker.backend_status_executor = Executor()
    worker._spin_backend_status_executor()
    assert isinstance(worker.backend_status_executor_error, ValueError)
    assert str(worker.backend_status_executor_error) == 'backend fixture failure'


def test_ready_callback_batch_drains_until_empty_or_monotonic_budget():
    from rclpy.executors import TimeoutException
    now = {'ns':0}
    calls = []
    class Handler:
        def __call__(self):
            calls.append(len(calls) + 1)
            now['ns'] += 700_000
        def exception(self): return None
        def result(self): return None
    ready = [Handler() for _ in range(10)]
    def wait_for_ready_callbacks(*, timeout_sec):
        assert timeout_sec == 0.
        if ready: return ready.pop(0), None, None
        raise TimeoutException()
    executor = NS(wait_for_ready_callbacks=wait_for_ready_callbacks)
    diagnostics = {'wait_calls':0, 'wait_wall_ns':0, 'wait_max_wall_ns':0,
        'callback_wall_ns':0, 'callback_max_wall_ns':0,
        'last_entity_type':None, 'last_entity_topic':None, 'last_node_name':None}
    assert spin_ready_callback_batch(executor, now_ns=lambda:now['ns'],
        budget_ns=2_000_000, max_callbacks=64, diagnostics=diagnostics) == 3
    assert calls == [1, 2, 3]
    assert len(ready) == 7
    assert diagnostics['wait_calls'] == 3
    assert diagnostics['callback_wall_ns'] == 2_100_000
    assert diagnostics['callback_max_wall_ns'] == 700_000


def test_ready_callback_batch_returns_when_no_callback_is_ready():
    from rclpy.executors import TimeoutException
    def wait_for_ready_callbacks(*, timeout_sec):
        assert timeout_sec == 0.
        raise TimeoutException()
    assert spin_ready_callback_batch(NS(wait_for_ready_callbacks=wait_for_ready_callbacks),
        now_ns=lambda:0, budget_ns=2_000_000, max_callbacks=64) == 0


def test_ready_callback_batch_exposes_wait_and_dispatch_times_to_production_callback():
    import mecanum_nav_rl.runtime_simulation.b23_runner as runner
    from rclpy.executors import TimeoutException
    now = {'ns':100}
    seen = []
    class Entity:
        topic_name = '/mecanum/local_training/backend_state'
    class Node:
        def get_name(self): return 'b23_backend_status_ingress'
    class Handler:
        def __call__(self):
            now['ns'] += 17
            seen.append(dict(runner._B23_EXECUTOR_DISPATCH.current))
        def exception(self): return None
        def result(self): return None
    ready = [Handler()]
    def wait_for_ready_callbacks(*, timeout_sec):
        assert timeout_sec == 0.
        now['ns'] += 11
        if ready: return ready.pop(0), Entity(), Node()
        raise TimeoutException()
    assert runner.spin_ready_callback_batch(
        NS(wait_for_ready_callbacks=wait_for_ready_callbacks),
        now_ns=lambda:now['ns'], budget_ns=2_000_000,
        max_callbacks=64) == 1
    assert seen == [{
        'wait_started_ns':100,
        'ready_selected_ns':111,
        'handler_started_ns':111,
        'entity_type':'Entity',
        'entity_topic':'/mecanum/local_training/backend_state',
        'node_name':'b23_backend_status_ingress',
    }]
    assert runner._B23_EXECUTOR_DISPATCH.current is None


def test_receipt_executor_pump_runs_until_owned_stop_and_propagates_failure():
    import threading
    stop = threading.Event()
    calls = []

    class FakeExecutor:
        def spin_once(self, *, timeout_sec):
            calls.append(timeout_sec)
            if len(calls) == 3:
                stop.set()

    spin_receipt_executor_until_stopped(FakeExecutor(), stop)
    assert calls == [0.01, 0.01, 0.01]

    class FailedExecutor:
        def spin_once(self, *, timeout_sec):
            raise RuntimeError('receipt pump fake failure')

    with pytest.raises(RuntimeError, match='receipt pump fake failure'):
        spin_receipt_executor_until_stopped(FailedExecutor(), threading.Event())


def test_receipt_executor_cleanup_joins_before_destroying_its_node():
    import threading

    order = []
    stop = threading.Event()

    class Executor:
        def spin_once(self, *, timeout_sec):
            assert timeout_sec == 0.01
            stop.wait(0.005)

        def shutdown(self, timeout_sec):
            order.append(('shutdown', timeout_sec))
            return True

        def remove_node(self, node):
            order.append(('remove', node))

    class Node:
        def destroy_node(self):
            order.append(('destroy', self))

    node = Node()
    worker = TrainingWorkerIO.__new__(TrainingWorkerIO)
    worker.receipt_executor_stop = stop
    worker.receipt_executor = Executor()
    worker.receipt_executor_node = node
    worker.receipt_executor_thread = threading.Thread(
        target=spin_receipt_executor_until_stopped,
        args=(worker.receipt_executor, stop), daemon=False)
    worker.receipt_executor_thread.start()
    worker.safety_executor = None
    worker.safety_thread = None
    worker.executor = None
    worker.context = NS(ok=lambda: False)
    worker.nodes = [node]
    worker.safety = None
    worker.emit = lambda *_args, **_kwargs: None

    errors = worker.close_context()
    assert errors == [], errors
    assert not worker.receipt_executor_thread.is_alive()
    assert order[0] == ('shutdown', 1.0)
    assert order[1:] == [('remove', node), ('destroy', node)]


def test_backend_status_and_oracle_executor_cleanup_join_before_destroying_nodes():
    import threading

    order = []
    status_stop, oracle_stop = threading.Event(), threading.Event()

    class Executor:
        def shutdown(self, timeout_sec):
            order.append(('shutdown', timeout_sec))
            return True

        def remove_node(self, node):
            order.append(('remove', node))

    class Node:
        def destroy_node(self):
            order.append(('destroy', self))

    status_node, oracle_node = Node(), Node()
    status_executor, oracle_executor = Executor(), Executor()
    worker = TrainingWorkerIO.__new__(TrainingWorkerIO)
    worker.backend_status_executor_stop = status_stop
    worker.backend_status_executor = status_executor
    worker.backend_status_executor_thread = threading.Thread(
        target=status_stop.wait, daemon=False)
    worker.backend_status_executor_thread.start()
    worker.oracle_executor_stop = oracle_stop
    worker.oracle_executor = oracle_executor
    worker.oracle_executor_thread = threading.Thread(
        target=oracle_stop.wait, daemon=False)
    worker.oracle_executor_thread.start()
    worker.oracle_executor_node = oracle_node
    worker.backend_status_executor_node = status_node
    worker.safety_executor = None
    worker.safety_thread = None
    worker.executor = None
    worker.context = NS(ok=lambda: False)
    worker.nodes = [oracle_node, status_node]
    worker.safety = None
    worker.emit = lambda *_args, **_kwargs: None

    errors = worker.close_context()
    assert errors == [], errors
    assert not worker.backend_status_executor_thread.is_alive()
    assert not worker.oracle_executor_thread.is_alive()
    assert order == [
        ('shutdown', 1.0), ('shutdown', 1.0),
        ('remove', status_node), ('destroy', status_node),
        ('remove', oracle_node), ('destroy', oracle_node),
    ]


def test_receipt_subscription_isolated_without_changing_approved_qos():
    import ast
    import inspect

    source = textwrap.dedent(inspect.getsource(TrainingWorkerIO.__init__))
    tree = ast.parse(source)
    calls = [node for node in ast.walk(tree) if isinstance(node, ast.Call)]
    receipt_subscription = next(node for node in calls
        if isinstance(node.func, ast.Attribute) and node.func.attr == 'create_subscription'
        and isinstance(node.func.value, ast.Attribute)
        and node.func.value.attr == 'receipt_executor_node')
    assert any(isinstance(arg, ast.Name) and arg.id == 'receipt_qos'
        for arg in receipt_subscription.args)
    executor_creation = next(node for node in calls
        if isinstance(node.func, ast.Name) and node.func.id == 'SingleThreadedExecutor'
        and any(keyword.arg == 'context' and isinstance(keyword.value, ast.Attribute)
            and keyword.value.attr == 'context' for keyword in node.keywords))
    assert executor_creation is not None
    typed_receipt_calls = [node for node in calls
        if isinstance(node.func, ast.Attribute) and node.func.attr == 'create_subscription'
        and node.args and isinstance(node.args[0], ast.Name)
        and node.args[0].id == 'FinalIssuedCommandReceipt']
    assert len(typed_receipt_calls) == 1
    assert isinstance(typed_receipt_calls[0].func.value, ast.Attribute)
    assert typed_receipt_calls[0].func.value.attr == 'receipt_executor_node'


def test_slow_executor_wait_records_timing_without_stack_introspection():
    from rclpy.executors import TimeoutException
    now = {'ns':0}
    def wait_for_ready_callbacks(*, timeout_sec):
        assert timeout_sec == 0.
        now['ns'] += 25_000_000
        raise TimeoutException()
    diagnostics = {'wait_calls':0, 'wait_wall_ns':0, 'wait_max_wall_ns':0,
        'callback_wall_ns':0, 'callback_max_wall_ns':0,
        'last_entity_type':None, 'last_entity_topic':None, 'last_node_name':None}
    assert spin_ready_callback_batch(
        NS(wait_for_ready_callbacks=wait_for_ready_callbacks), now_ns=lambda:now['ns'],
        budget_ns=2_000_000, max_callbacks=64, diagnostics=diagnostics) == 0
    assert diagnostics['wait_max_wall_ns'] == 25_000_000
    assert diagnostics['wait_wall_ns'] == 25_000_000
    assert diagnostics['wait_calls'] == 1
    assert 'slow_wait_thread_stacks' not in diagnostics


async def stop_after_one_turn(value):
    value.stop_requested = True
    await asyncio.sleep(0)


def test_freeze_zero_joins_latest_writer_receipt_before_reset_fence(monkeypatch):
    """A published SAFE_STOP whose callback is late must become the W1 fence."""
    from mecanum_nav_rl_interfaces.msg import CommandEnvelope

    value, clock = worker()
    stream = {'enabled': True}
    stream_states = []
    adapter = NS(safe_stop_sequence=0)
    adapter.set_policy_hold = lambda _held: None
    def set_stream_enabled(enabled):
        stream['enabled'] = enabled
        stream_states.append(bool(enabled))
    adapter.set_stream_enabled = set_stream_enabled
    value.safety = NS(local_training=adapter)
    lifecycle = NS(episode_generation=0, barrier_stamp=NS(sec=0, nanosec=0))
    value.ingress = NS(lifecycle=lifecycle, _noise_ready=False,
        observation0_ack=None, last_published_sample_sequence=0,
        pause_admission_publication=lambda: None,
        # The exact backend application is already retained by receipt key.
        # Its physics pair may not be joinable yet because the oracle callback
        # is delayed; W1 must not wait for that unrelated second half.
        physics_pairs=[NS(backend_received_steady_ns=clock.ns - 120_000_000)],
        application_for_receipt=lambda selected: ({'state':state,
            'received_ns':clock.ns - 30_000_000} if selected is receipt else None))
    receipt = NS(
        source=CommandEnvelope.SOURCE_SAFE_STOP, sequence=2,
        final_publisher_instance_id=77, final_publish_sequence=10,
        source_instance_id=88, episode_generation=0, reset_epoch=0,
        runtime_generation=0, step_index=0, transition_id='',
        final_command=NS(linear=NS(x=0., y=0., z=0.),
            angular=NS(x=0., y=0., z=0.)),
        header=NS(stamp=NS(sec=0, nanosec=10_000_000)))
    value.final = NS()
    value.descriptor = {'session_id':'session-1', 'config_hash':'a'*64,
        'backend_instance_id':99}
    state = NS(applied_receipt_valid=True, local_zero_override=False,
        applied_final_publisher_instance_id=77, applied_final_publish_sequence=10,
        applied_physics_iteration=1, applied_sim_stamp=NS(sec=0, nanosec=10_000_000))
    phases = []
    drain_calls = []
    receipt_callbacks = []
    async def drain(_io, selected_adapter, *, deadline_ns, event_name,
            maintain_output_until_applied, output_frozen, on_receipt_ready):
        drain_calls.append((selected_adapter, event_name,
            maintain_output_until_applied, output_frozen))
        assert stream['enabled'] is False
        # Simulate a SAFE_STOP publication already accepted by DDS before the
        # close lock, with its native callback arriving after the old snapshot.
        adapter.safe_stop_sequence = 2
        receipt_callbacks.append(receipt)
        on_receipt_ready(receipt)
        return receipt
    monkeypatch.setattr(
        'mecanum_nav_rl.runtime_simulation.b23_runner.drain_final_publication_before_close',
        drain)
    async def until(predicate, *, deadline_ns, phase):
        phases.append(phase)
        if phase == 'SAFE_STOP tick':
            adapter.safe_stop_sequence = 1
        elif phase == 'native applied SAFE_STOP receipt key':
            assert stream['enabled'] is False, 'Safety stream reopened before native zero application'
            assert value.ingress.application_for_receipt(receipt)['received_ns'] == clock.ns - 30_000_000
        result = predicate()
        assert result is not None, phase
        return result
    value.until = until
    value.now = clock.now
    value.emit = lambda _name, _facts: None

    result = asyncio.run(value.freeze_zero(deadline_ns=clock.ns + 5_000_000_000,
        on_receipt_published=lambda current: receipt_callbacks.append(('pause', current))))

    assert result.final_publish_sequence == 10
    assert phases == ['SAFE_STOP tick', 'native applied SAFE_STOP receipt key']
    assert drain_calls == [(adapter, 'RESET_SAFE_STOP_OUTPUT_DRAINED', True, True)]
    assert receipt_callbacks == [receipt, ('pause', receipt)]
    assert stream_states == [False]
    assert stream['enabled'] is False


def test_policy_pending_event_dedupe_is_scoped_per_cutoff_and_reason():
    seen = set()
    observed = []
    for cutoff, reason in ((10, 'waiting'), (20, 'waiting'), (10, 'waiting'),
            (20, 'waiting'), (10, 'freshness changed'), (10, 'freshness changed')):
        observed.append(should_emit_policy_cutoff_pending(seen, cutoff, reason))
    assert observed == [True, True, False, False, True, False]
    assert seen == {(10, 'waiting'), (20, 'waiting'), (10, 'freshness changed')}


def test_until_waits_in_common_budget_and_does_not_accept_late_data():
    value, clock = worker()
    deadline = clock.ns + 5_000_000
    seen = []
    def observation():
        seen.append(clock.ns)
        return 'ready' if clock.ns >= 1_004_000_000 else None
    assert asyncio.run(value.until(observation, deadline_ns=deadline, phase='test')) == 'ready'
    assert seen == [1_000_000_000, 1_002_000_000, 1_004_000_000]
    value, clock = worker()
    def late():
        clock.ns += 6_000_000
        return 'ready'
    with pytest.raises(TimeoutError, match='completed late'):
        asyncio.run(value.until(late, deadline_ns=1_005_000_000, phase='test'))


def test_until_supports_bounded_submillisecond_poll_for_native_application_window():
    value, clock = worker()
    deadline = clock.ns + 5_000_000
    seen = []
    def observation():
        seen.append(clock.ns)
        return 'applied' if clock.ns >= 1_001_000_000 else None
    assert asyncio.run(value.until(observation, deadline_ns=deadline,
        phase='exact native application', poll_interval_s=0.0005)) == 'applied'
    assert seen == [1_000_000_000, 1_000_500_000, 1_001_000_000]
    assert clock.ns <= deadline


@pytest.mark.parametrize('interval', [0, -0.001, float('nan'), float('inf'), True])
def test_until_rejects_invalid_poll_interval(interval):
    value, clock = worker()
    with pytest.raises(ValueError, match='polling interval'):
        asyncio.run(value.until(lambda: None, deadline_ns=clock.ns + 5_000_000,
            phase='invalid interval', poll_interval_s=interval))


def test_until_none_and_frozen_pause_fail_bounded():
    value, clock = worker()
    with pytest.raises(TimeoutError, match='deadline expired'):
        asyncio.run(value.until(lambda: None, deadline_ns=clock.ns + 5_000_000, phase='none'))
    assert clock.ns == 1_005_000_000
    value, clock = worker()
    async def frozen(seconds): await asyncio.sleep(0)
    value.pause = frozen
    with pytest.raises(RuntimeError, match='did not advance'):
        asyncio.run(value.until(lambda: None, deadline_ns=clock.ns + 5_000_000, phase='frozen'))


def test_r02g_inhibit_drain_requires_a_new_native_observed_sample():
    from mecanum_nav_rl_interfaces.msg import LocalTrainingSafetyInput
    value, clock = worker()
    class Ingress:
        fault = None
        backend_state = None
        last_published_sample_sequence = 8
        last_published_admission_state = LocalTrainingSafetyInput.ADMISSION_POLICY_OPEN
        def inhibit(self, *, zero_only=False):
            self.last_published_admission_state = (LocalTrainingSafetyInput.ADMISSION_ZERO_ONLY
                if zero_only else LocalTrainingSafetyInput.ADMISSION_INHIBITED)
        def publish_fresh_on_next_pause(self, zero_only=False):
            self.last_published_sample_sequence = 9
            self.last_published_admission_state = (LocalTrainingSafetyInput.ADMISSION_ZERO_ONLY
                if zero_only else LocalTrainingSafetyInput.ADMISSION_INHIBITED)
    ingress = Ingress()
    value.ingress = ingress
    watermark = [8]
    async def pause(seconds):
        clock.ns += round(seconds * 1e9)
        ingress.publish_fresh_on_next_pause()
        watermark[0] = 9
        await asyncio.sleep(0)
    value.pause = pause
    value.read_native_input_watermark = lambda: watermark[0]
    value._native_input_watermark = 9
    value.safety = NS(local_training=NS(set_stream_enabled=lambda enabled: None))
    drained = asyncio.run(value.inhibit_and_drain(deadline_ns=clock.ns+20_000_000))
    assert drained == 9
    assert ingress.last_published_sample_sequence > 8
    assert ingress.last_published_admission_state == LocalTrainingSafetyInput.ADMISSION_INHIBITED


def test_until_can_observe_only_the_case_expected_native_zero_fault():
    from mecanum_nav_rl_interfaces.msg import SimulationContactState
    expected = (SimulationContactState.FAULT_COMMAND_SEQUENCE
        | SimulationContactState.FAULT_COMMAND_STALE)
    value, clock = worker()
    value.ingress.backend_state = NS(fault_flags=expected, local_zero_override=True)
    assert asyncio.run(value.until(lambda: value.ingress.backend_state,
        deadline_ns=clock.ns + 5_000_000, phase='expected close fault',
        expected_native_fault_flags=expected)) is value.ingress.backend_state

    value, clock = worker()
    value.ingress.backend_state = NS(fault_flags=expected | SimulationContactState.FAULT_CLOCK,
        local_zero_override=True)
    with pytest.raises(RuntimeError, match='native fault flags=70'):
        asyncio.run(value.until(lambda: value.ingress.backend_state,
            deadline_ns=clock.ns + 5_000_000, phase='unexpected fault',
            expected_native_fault_flags=expected))

    value, clock = worker()
    value.ingress.backend_state = NS(fault_flags=expected, local_zero_override=False)
    with pytest.raises(TimeoutError, match='deadline expired'):
        asyncio.run(value.until(lambda: value.ingress.backend_state
            if value.ingress.backend_state.local_zero_override else None,
            deadline_ns=clock.ns + 5_000_000, phase='fault without zero',
            expected_native_fault_flags=expected))


def test_r02_close_marker_remains_observable_when_expected_fault_arrives_first():
    """R02d must observe release marker despite the fail-closed fault racing it."""
    from mecanum_nav_rl_interfaces.msg import SimulationContactState
    expected = (SimulationContactState.FAULT_COMMAND_SEQUENCE
        | SimulationContactState.FAULT_COMMAND_STALE)
    value, clock = worker()
    value.ingress.backend_state = NS(fault_flags=expected, local_zero_override=True)
    release_marker = {'kind': 'B23_POLICY_RECEIPT_RELEASED_AFTER_CLOSE',
        'reason': 'admission_inhibited', 'sequence': 35}

    observed = asyncio.run(value.until(lambda: release_marker,
        deadline_ns=clock.ns + 5_000_000,
        phase='held POLICY receipt released only after closing condition',
        expected_native_fault_flags=expected))

    assert observed == release_marker
    assert value.ingress.backend_state.fault_flags == expected
    assert value.ingress.backend_state.local_zero_override is True

    value, clock = worker()
    value.ingress.backend_state = NS(fault_flags=expected | SimulationContactState.FAULT_CLOCK,
        local_zero_override=True)
    with pytest.raises(RuntimeError, match='native fault flags=70'):
        asyncio.run(value.until(lambda: release_marker,
            deadline_ns=clock.ns + 5_000_000,
            phase='held POLICY receipt released only after closing condition',
            expected_native_fault_flags=expected))


def test_r02_held_marker_remains_observable_across_expected_close_fault():
    from mecanum_nav_rl_interfaces.msg import SimulationContactState
    from mecanum_nav_rl.runtime_simulation.b23_runner import await_r02_held_policy_receipt
    expected = (SimulationContactState.FAULT_COMMAND_SEQUENCE
        | SimulationContactState.FAULT_COMMAND_STALE)
    value, clock = worker()
    value.ingress.backend_state = NS(fault_flags=expected, local_zero_override=True)
    calls = {'count':0}
    marker = {'value':None}

    async def delayed_native_event_flush(_duration_s):
        calls['count'] += 1
        clock.ns += 1_000_000
        if calls['count'] == 2:
            marker['value'] = {'kind':'B23_POLICY_RECEIPT_HELD',
                'sequence':'58','source_sequence':'1'}
        await asyncio.sleep(0)

    value.pause = delayed_native_event_flush
    expected_marker = marker
    # The native sequence/stale fault may reach the worker before its stdout
    # event writer exposes the exact hold marker. The wait may tolerate only
    # this packet-pinned close transition and must still require that marker.
    result = asyncio.run(await_r02_held_policy_receipt(value,
        held_predicate=lambda: marker['value'], deadline_ns=clock.ns+5_000_000))
    assert result == expected_marker['value']
    assert result['sequence'] == '58'
    assert calls['count'] == 2

    value, clock = worker()
    value.ingress.backend_state = NS(fault_flags=expected
        | SimulationContactState.FAULT_CLOCK, local_zero_override=True)
    with pytest.raises(RuntimeError, match='native fault flags=70'):
        asyncio.run(await_r02_held_policy_receipt(value,
            held_predicate=lambda: None, deadline_ns=clock.ns+5_000_000))


def test_r02_binds_native_held_sequence_to_exact_publisher_receipt_bytes(tmp_path):
    from rclpy.serialization import serialize_message
    from mecanum_nav_rl_interfaces.msg import FinalIssuedCommandReceipt
    from mecanum_nav_rl.runtime_simulation.b23_runner import r02_held_policy_receipt_from_ledger
    receipt = FinalIssuedCommandReceipt()
    receipt.episode_generation=1; receipt.reset_epoch=1; receipt.runtime_generation=2
    receipt.step_index=1; receipt.transition_id='a2ebca3f-9027-52eb-84fc-10376b70da2d'
    receipt.source=FinalIssuedCommandReceipt.SOURCE_POLICY; receipt.sequence=1
    receipt.source_instance_id=56; receipt.final_publisher_instance_id=34
    receipt.final_publish_sequence=51
    raw=serialize_message(receipt)
    (tmp_path/'policy_final_published.jsonl').write_text(json.dumps({
        'event':'policy_final_published','run_id':'run-1','invocation_id':'inv-1',
        'facts':{'identity':[1,1,2],'publish_sequence':51,'publisher_instance_id':34,
            'receipt_cdr_hex':raw.hex(),'source_instance_id':56,'source_sequence':1,
            'step_index':1,'transition_id':receipt.transition_id,'steady_ns':1234}})+'\n')
    io=NS(descriptor={'run_root':str(tmp_path),'run_id':'run-1','invocation_id':'inv-1'},
        final=NS(publisher_instance_id=34),policy_source_id=56,
        ingress=NS(lifecycle=NS(episode_generation=1,reset_epoch=1,runtime_generation=2)))
    held={'kind':'B23_POLICY_RECEIPT_HELD','run_id':'run-1','invocation_id':'inv-1',
        'fields':{'publisher':'34','sequence':'51','source_sequence':'1'}}
    selected=r02_held_policy_receipt_from_ledger(io,held_row=held,
        step_index=1,transition_id=receipt.transition_id)
    assert selected.final_publish_sequence == 51
    assert selected.source == FinalIssuedCommandReceipt.SOURCE_POLICY
    assert selected.transition_id == receipt.transition_id

    held['fields']['sequence']='52'
    with pytest.raises(RuntimeError,match='no unique publisher ledger record'):
        r02_held_policy_receipt_from_ledger(io,held_row=held,
            step_index=1,transition_id=receipt.transition_id)


def test_r02e_requires_prebind_sample_rejected_and_fresh_pending_token_accepted():
    from mecanum_nav_rl.runtime_simulation.b23_runner import verify_r02e_prebind_admission_rejected
    identity = {'session':'session-1','backend':'22','ingress':'11'}
    rows = [
        {'kind':'B23_SAFETY_INPUT_ENQUEUED','fields':{**identity,'sample':'10','receive_ns':'100'}},
        {'kind':'B23_ADMISSION_ACCEPTED','fields':{**identity,'sample':'9'}},
        {'kind':'B23_SAFETY_INPUT_ENQUEUED','fields':{**identity,'sample':'11','receive_ns':'200'}},
        {'kind':'B23_ADMISSION_ACCEPTED','fields':{**identity,'sample':'11'}},
    ]
    result = verify_r02e_prebind_admission_rejected(rows, held_sample_sequence=10,
        fresh_sample_sequence=11, pending_token=bytes([1])*16,
        session_id='session-1', backend_instance_id=22, ingress_instance_id=11)
    assert result == {'prebind_sample_sequence':10,'prebind_native_accept_count':0,
        'postbind_sample_sequence':11,'postbind_native_accept_count':1,
        'prebind_enqueued_before_fresh':True,
        'pending_token_nonzero':True}
    rows.append({'kind':'B23_ADMISSION_ACCEPTED','fields':{**identity,'sample':'10'}})
    with pytest.raises(RuntimeError, match='pre-bind sample was accepted'):
        verify_r02e_prebind_admission_rejected(rows, held_sample_sequence=10,
            fresh_sample_sequence=11, pending_token=bytes([1])*16,
            session_id='session-1', backend_instance_id=22, ingress_instance_id=11)
    with pytest.raises(RuntimeError, match='fresh post-bind admission'):
        verify_r02e_prebind_admission_rejected(rows[:3], held_sample_sequence=10,
            fresh_sample_sequence=11, pending_token=bytes([1])*16,
            session_id='session-1', backend_instance_id=22, ingress_instance_id=11)


def test_r02e_waits_incrementally_for_delayed_native_acceptance_record(tmp_path, monkeypatch):
    value, clock = worker()
    native = tmp_path/'native-events.jsonl'
    identity = {'session':'session-1','backend':'22','ingress':'11'}
    records = [
        {'kind':'B23_SAFETY_INPUT_ENQUEUED','run_id':'run-1','server_leader_pid':700,
            'invocation_id':'inv-1','fields':{**identity,'sample':'10','receive_ns':'100'}},
        {'kind':'B23_SAFETY_INPUT_ENQUEUED','run_id':'run-1','server_leader_pid':700,
            'invocation_id':'inv-1','fields':{**identity,'sample':'11','receive_ns':'200'}},
        {'kind':'B23_ADMISSION_ACCEPTED','run_id':'run-1','server_leader_pid':700,
            'invocation_id':'inv-1','fields':{**identity,'sample':'11'}},
    ]
    content = b''.join((json.dumps(row).encode()+b'\n') for row in records)
    partial = content[:9]
    native.write_bytes(partial)
    value.descriptor = {'native_events_path':str(native), 'session_id':'session-1',
        'backend_instance_id':22,'coordinator_ingress_instance_id':11,
        'run_id':'run-1','server_leader_pid':700,'invocation_id':'inv-1'}
    value._native_offset = 0
    value._native_partial = b''
    value._native_input_watermark = 0
    value._native_r02e_rows = []
    value._native_safe_stop_ingress = {}
    value._native_receipt_gate_acceptance = {}
    value.ros_now = lambda: 0
    monkeypatch.setattr(runner_module, 'complete_jsonl_rows',
        lambda _path: (_ for _ in ()).throw(AssertionError('full native JSONL reread')))
    pauses = []
    async def pause(seconds):
        await clock.pause(seconds)
        pauses.append(seconds)
        if len(pauses) == 1:
            with native.open('ab') as stream:
                stream.write(content[len(partial):])
    value.pause = pause

    result = asyncio.run(value.wait_r02e_native_admission(
        held_sample_sequence=10, fresh_sample_sequence=11,
        pending_token=bytes([1])*16, deadline_ns=clock.ns+10_000_000))

    assert result == {'prebind_sample_sequence':10,'prebind_native_accept_count':0,
        'postbind_sample_sequence':11,'postbind_native_accept_count':1,
        'prebind_enqueued_before_fresh':True,
        'pending_token_nonzero':True}
    assert len(pauses) == 1
    assert len(value._native_r02e_rows) == 3


def test_r02e_resumes_fresh_admission_only_after_exact_native_acceptance():
    import threading
    from types import SimpleNamespace
    from mecanum_nav_rl.runtime_simulation.b23_runner import TrainingWorkerIO
    from mecanum_nav_rl_interfaces.msg import LocalTrainingSafetyInput

    token = bytes([0x52]) * 16
    resumed = []
    events = []
    def resume_admission_publication(*, expected_token=None,
            expected_sample_sequence=None, require_disabled=False):
        if bytes(expected_token) != bytes(ingress.pending_ack.response.pending_admission_token):
            raise RuntimeError('pending admission token changed before stream resume')
        assert expected_sample_sequence == 44 and require_disabled
        resumed.append(True)
        ingress.admission_publication_enabled = True
        return ingress.pending_ack

    ingress = SimpleNamespace(
        lock=threading.RLock(),
        pending_ack=NS(response=NS(pending_admission_token=token),
            request=NS(request_sequence=19)),
        admission_state=LocalTrainingSafetyInput.ADMISSION_POLICY_OPEN,
        admission_publication_enabled=False,
        last_published_sample_sequence=44,
        resume_admission_publication=resume_admission_publication,
    )
    io = SimpleNamespace(ingress=ingress, now=lambda: 1234,
        emit=lambda event, facts: events.append((event, facts)))
    acceptance = {'postbind_sample_sequence':44,
        'postbind_native_accept_count':1, 'pending_token_nonzero':True}

    TrainingWorkerIO.resume_r02e_admission_after_acceptance(io,
        acceptance=acceptance, fresh_sample_sequence=44,
        pending_token=token, step_index=2, transition_id='step-two')

    assert resumed == [True]
    assert ingress.admission_publication_enabled is True
    assert events == [('R02E_FRESH_ADMISSION_STREAM_RESUMED', {
        'step_index':2, 'transition_id':'step-two',
        'pending_request_sequence':19, 'accepted_sample_sequence':44,
        'steady_ns':1234})]

    for changed in (
            {**acceptance, 'postbind_native_accept_count':0},
            {**acceptance, 'postbind_sample_sequence':43},
            {**acceptance, 'pending_token_nonzero':False}):
        with pytest.raises(RuntimeError, match='exact fresh native admission'):
            TrainingWorkerIO.resume_r02e_admission_after_acceptance(io,
                acceptance=changed, fresh_sample_sequence=44,
                pending_token=token, step_index=2, transition_id='step-two')
    with pytest.raises(RuntimeError, match='pending admission token changed'):
        TrainingWorkerIO.resume_r02e_admission_after_acceptance(io,
            acceptance=acceptance, fresh_sample_sequence=44,
            pending_token=bytes([0x53])*16, step_index=2,
            transition_id='step-two')
    assert resumed == [True]


def test_r02e_policy_step_resumes_refresh_after_exact_acceptance_and_policy_tick():
    import inspect
    import mecanum_nav_rl.runtime_simulation.b23_runner as module

    source = textwrap.dedent(inspect.getsource(module.TrainingWorkerIO.policy_step))
    accepted = source.index('wait_r02e_native_admission(')
    verified = source.index('R02E_PREBIND_ADMISSION_REJECTED_AND_FRESH_ACCEPTED')
    policy_tick = source.index('await self.tick_policy_after_deferred_scan_cutoff(')
    resumed = source.index('self.resume_r02e_admission_after_acceptance(')
    assert accepted < verified < policy_tick < resumed
    assert 'if held_sample_sequence is not None:' in source[policy_tick:resumed]


def test_r02e_wait_rejects_prebind_acceptance_while_native_log_is_pending(tmp_path):
    value, clock = worker()
    native = tmp_path/'native-events.jsonl'
    native.write_text(json.dumps({'kind':'B23_ADMISSION_ACCEPTED',
        'fields':{'sample':'10'}})+'\n')
    value.descriptor = {'native_events_path':str(native), 'session_id':'session-1',
        'backend_instance_id':22,'coordinator_ingress_instance_id':11}
    value.ros_now = lambda: 0
    with pytest.raises(RuntimeError, match='pre-bind sample was accepted'):
        asyncio.run(value.wait_r02e_native_admission(
            held_sample_sequence=10, fresh_sample_sequence=11,
            pending_token=bytes([1])*16, deadline_ns=clock.ns+10_000_000))


def test_r02e_rejects_native_enqueue_reordering_or_identity_change():
    identity = {'session':'session-1','backend':'22','ingress':'11'}
    rows = [
        {'kind':'B23_SAFETY_INPUT_ENQUEUED','fields':{**identity,'sample':'11','receive_ns':'100'}},
        {'kind':'B23_SAFETY_INPUT_ENQUEUED','fields':{**identity,'sample':'10','receive_ns':'200'}},
        {'kind':'B23_ADMISSION_ACCEPTED','fields':{**identity,'sample':'11'}},
    ]
    with pytest.raises(RuntimeError, match='enqueued after the fresh input'):
        verify_r02e_prebind_admission_rejected(rows, held_sample_sequence=10,
            fresh_sample_sequence=11, pending_token=bytes([1])*16,
            session_id='session-1', backend_instance_id=22, ingress_instance_id=11)
    rows[0]['fields']['session'] = 'other-session'
    with pytest.raises(RuntimeError, match='identity mismatch'):
        verify_r02e_safety_input_enqueued(rows, sample_sequence=11,
            session_id='session-1', backend_instance_id=22,
            ingress_instance_id=11)


def test_r02e_publishes_held_input_then_waits_for_bound_enqueue_before_resume(tmp_path):
    value, clock = worker()
    native = tmp_path/'native-events.jsonl'
    native.write_text('')
    value.descriptor = {'native_events_path':str(native), 'session_id':'session-1',
        'backend_instance_id':22,'coordinator_ingress_instance_id':11}
    value.ros_now = lambda: 0
    history = []
    value.emit = lambda name, fields: history.append((name, fields))
    value.safety_publisher = NS(publish=lambda message: history.append(('publish', message.sample_sequence)))
    value.ingress = NS(fault=None, backend_state=None,
        backend_received_ns=clock.ns,
        resume_admission_publication=lambda **kwargs: history.append(('resume', clock.ns)))
    identity = {'session':'session-1','backend':'22','ingress':'11'}
    row = {'kind':'B23_SAFETY_INPUT_ENQUEUED','fields':{**identity,
        'sample':'10','receive_ns':'123456'}}
    async def pause(seconds):
        await clock.pause(seconds)
        native.write_text(json.dumps(row)+'\n')
    value.pause = pause
    held = NS(sample_sequence=10, admission_token=[1]*16,
        episode_generation=1, reset_epoch=2, runtime_generation=3)
    ack = NS(response=NS(pending_admission_token=[2]*16, applied_binding_revision=7),
        request=NS(request_sequence=9))
    value._held_safety_input = held
    value.ingress.lock = threading.RLock()
    value.ingress.pending_ack = ack
    value.ingress.admission_publication_enabled = False
    value.ingress.admission_state = 2
    value.ingress.lifecycle = NS(episode_generation=1, reset_epoch=2, runtime_generation=3)

    result = asyncio.run(value.release_r02e_prebind_input_before_admission(
        held_sample=held, ack=ack, deadline_ns=clock.ns+10_000_000))

    assert result == row
    assert [entry[0] for entry in history] == [
        'publish', 'R02E_PREBIND_SAFETY_INPUT_RELEASED_AFTER_BIND',
        'resume', 'R02E_PREBIND_ENQUEUED_BEFORE_FRESH_PUBLICATION']


def test_r02c_selects_final_key_not_latest_safety_output(tmp_path):
    from mecanum_nav_rl.runtime_simulation import b23_runner as module
    from mecanum_nav_rl_interfaces.msg import FinalIssuedCommandReceipt
    from rclpy.serialization import serialize_message
    receipt = FinalIssuedCommandReceipt()
    receipt.header.frame_id = 'base_link'
    receipt.header.stamp.nanosec = 100
    receipt.source = receipt.SOURCE_SAFE_STOP
    receipt.source_instance_id, receipt.sequence = 44, 7
    receipt.final_publisher_instance_id, receipt.final_publish_sequence = 55, 53
    receipt.episode_generation, receipt.reset_epoch, receipt.runtime_generation = 1, 2, 3
    facts = {'publisher_instance_id':55, 'publish_sequence':53,
        'source_instance_id':44, 'source_sequence':7, 'identity':[1,2,3],
        'steady_ns':90, 'receipt_cdr_hex':serialize_message(receipt).hex()}
    path=tmp_path/'final-events.jsonl'
    path.write_text(json.dumps({'event':'FINAL_PUBLISHED','run_id':'run',
        'invocation_id':'inv','facts':facts})+'\n')
    io=NS(descriptor={'run_root':str(tmp_path),'run_id':'run','invocation_id':'inv'},
        final=NS(publisher_instance_id=55),
        ingress=NS(lifecycle=NS(episode_generation=1,reset_epoch=2,runtime_generation=3)))
    selected=module.r02c_published_safe_stop_for_policy(io, NS(final_publish_sequence=52))
    assert selected.final_publish_sequence == 53 and selected.sequence == 7
    io.ingress.lifecycle.runtime_generation = 4
    with pytest.raises(RuntimeError, match='identity mismatch'):
        module.r02c_published_safe_stop_for_policy(io, NS(final_publish_sequence=52))
    io.ingress.lifecycle.runtime_generation = 3
    facts['publish_sequence']=54
    path.write_text(json.dumps({'event':'FINAL_PUBLISHED','run_id':'run',
        'invocation_id':'inv','facts':facts})+'\n')
    assert module.r02c_published_safe_stop_for_policy(io, NS(final_publish_sequence=52)) is None


@pytest.mark.parametrize('case', ['received_during_publish', 'before_publish', 'missing', 'invalid'])
def test_r02c_uses_real_publisher_receipt_start_timestamp(tmp_path, monkeypatch, case):
    from builtin_interfaces.msg import Time
    from mecanum_nav_rl_interfaces.msg import CommandEnvelope, SafetyLifecycleState
    from mecanum_nav_rl.runtime_safety import final_twist_publisher_node as publisher
    from mecanum_nav_rl.runtime_simulation.b23_runner import r02c_safe_stop_receipt_view_from_ledgers
    time_ns = {'value':100}
    monkeypatch.setattr(publisher.time, 'monotonic_ns', lambda:time_ns['value'])
    life = SafetyLifecycleState()
    life.episode_generation, life.reset_epoch, life.runtime_generation = 1, 2, 3
    events, receipts = [], []
    def send(receipt):
        receipts.append(receipt)
        time_ns['value'] = 105
    node = NS(_local_training=True, _local_admitted=True, _session_id='run',
        _policy_source=33, _safe_stop_source=44, _identity=life,
        _final_publish_sequence=52, _publisher_instance_id=55,
        _cmd_pub=NS(publish=lambda _:None), _receipt_pub=NS(publish=send),
        _emit=lambda event,facts:events.append((event,facts)),
        get_clock=lambda:NS(now=lambda:NS(to_msg=lambda:Time(sec=2))),
        get_logger=lambda:NS(error=lambda msg:pytest.fail(msg)))
    command = CommandEnvelope()
    command.header.frame_id = 'base_link'
    command.source, command.source_instance_id, command.sequence = command.SOURCE_SAFE_STOP,44,7
    command.episode_generation, command.reset_epoch, command.runtime_generation = 1,2,3
    publisher.FinalTwistPublisherNode._on_accepted(node, command)
    facts = next(facts for event,facts in events if event == 'FINAL_PUBLISHED')
    assert facts['receipt_publish_started_steady_ns'] == 100
    assert facts['steady_ns'] == 105
    if case == 'missing':
        del facts['receipt_publish_started_steady_ns']
    elif case == 'invalid':
        facts['receipt_publish_started_steady_ns'] = '100'
    (tmp_path/'final-events.jsonl').write_text(json.dumps({'run_id':'run',
        'invocation_id':'inv', 'event':'FINAL_PUBLISHED','facts':facts})+'\n')
    received = 99 if case == 'before_publish' else 102
    (tmp_path/'native-events.jsonl').write_text(json.dumps({'run_id':'run',
        'invocation_id':'inv', 'kind':'B23_SAFE_STOP_RECEIPT_INGRESS',
        'fields':{'publisher':'55','key':'53','source_sequence':'7',
            'stamp_ns':'2000000000','receive_ns':str(received)}})+'\n')
    io = NS(descriptor={'run_root':str(tmp_path),'run_id':'run','invocation_id':'inv'},
        final=NS(publisher_instance_id=55),
        ingress=NS(identity=NS(session_id='run',config_hash='a'*64)))
    if case == 'received_during_publish':
        assert r02c_safe_stop_receipt_view_from_ledgers(io, receipts[0], command).received_steady_ns == 102
    else:
        with pytest.raises(RuntimeError, match='predates|publish start'):
            r02c_safe_stop_receipt_view_from_ledgers(io, receipts[0], command)


def test_r02c_wait_accepts_only_expected_fault_until_gap_evidence_arrives():
    value, clock = worker()
    value.ros_now = clock.now
    value.deadline_ns = clock.ns + 100_000_000
    value.last_clock_ns = clock.ns
    value.last_clock_advance_ns = clock.ns
    value.expected_paused = False
    value.ingress = NS(fault=None, backend_state=NS(fault_flags=6))
    gap = []
    async def pause(seconds):
        await clock.pause(seconds)
        gap.append('final_publication_sequence_gap')
    value.pause = pause
    result = asyncio.run(value.until(lambda: gap[0] if gap else None,
        deadline_ns=clock.ns + 10_000_000, phase='R02c gap', expected_native_fault_flags=6))
    assert result == 'final_publication_sequence_gap'
    value.ingress.backend_state.fault_flags = 2
    with pytest.raises(RuntimeError, match='native fault flags=2'):
        asyncio.run(value.until(lambda: None, deadline_ns=clock.ns + 10_000_000,
            phase='R02c gap', expected_native_fault_flags=6))
    value.ingress.backend_state.fault_flags = 6
    async def no_gap(seconds):
        await clock.pause(seconds)
    value.pause = no_gap
    with pytest.raises(TimeoutError, match='R02c gap'):
        asyncio.run(value.until(lambda: None, deadline_ns=clock.ns + 3_000_000,
            phase='R02c gap', expected_native_fault_flags=6))


def test_r02e_runner_keeps_new_admission_closed_until_held_input_is_enqueued():
    import inspect
    import mecanum_nav_rl.runtime_simulation.b23_runner as module
    source = textwrap.dedent(inspect.getsource(module.TrainingWorkerIO.policy_step))
    tree = ast.parse(source)
    calls = [node for node in ast.walk(tree) if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute) and node.func.attr == 'arm_pending']
    assert len(calls) == 1
    keyword = next(item.value for item in calls[0].keywords
        if item.arg == 'publish_admission')
    assert ast.dump(keyword, include_attributes=False) == ast.dump(
        ast.parse('publish_admission', mode='eval').body, include_attributes=False)
    freeze = next(item.value for item in calls[0].keywords
        if item.arg == 'freeze_after_first')
    assert ast.dump(freeze, include_attributes=False) == ast.dump(
        ast.parse('publish_admission', mode='eval').body, include_attributes=False)
    assert 'publish_admission = held_prebind is None and not align_admission_after_scan_boundary' in source
    release = source.index('release_r02e_prebind_input_before_admission')
    first_fresh = source.index('first post-ACK admission publication')
    assert release < first_fresh


def test_active_deadline_is_never_extended_by_predicate_budget():
    value, clock = worker()
    value.deadline_ns = clock.ns + 3_000_000
    with pytest.raises(TimeoutError):
        asyncio.run(value.until(lambda: None, deadline_ns=clock.ns + 10_000_000, phase='test'))
    assert clock.ns == value.deadline_ns == 1_003_000_000


def test_terminal_pause_replay_resubmits_exact_owned_bytes_and_records_evidence():
    value, clock = worker()
    from rclpy.serialization import serialize_message
    from mecanum_nav_rl.runtime_simulation.local_training_coordinator import BackendControlAck
    from mecanum_nav_rl_interfaces.srv import LocalTrainingBackendControl as Control
    request = Control.Request(); request.request_sequence = 17
    response = Control.Response(); response.schema_version = response.RESPONSE_SCHEMA_VERSION
    response.result = response.RESULT_APPLIED; response.reason_code = response.REASON_NONE
    response.request_sequence = 17; response.backend_instance_id = 22
    response.binding_revision = response.applied_binding_revision = 4
    response.applied_physics_iteration = 90
    original = BackendControlAck(serialize_message(request), serialize_message(response), clock.ns)
    # Response CDR bytes can differ in padding after ROSIDL serialization;
    # the replay contract is exact request plus the same decoded response fields.
    replayed = NS(request_bytes=original.request_bytes, response_bytes=b'raw-replay-cdr-differs',
                  response=response, observed_steady_ns=clock.ns + 1)
    calls, events = [], []
    async def replay(ack, *, deadline_ns):
        calls.append((ack, deadline_ns))
        return replayed
    value.pause_ack = original
    value.control = NS(replay=replay)
    value.emit = lambda name, fields: events.append((name, fields))
    assert asyncio.run(value.replay_pause_intent_after_terminal()) is replayed
    assert calls == [(original, value.deadline_ns)]
    assert events[0][0] == 'PAUSE_INTENT_EXACT_REPLAY_AFTER_TERMINAL'
    assert events[0][1]['request_sequence'] == 17
    assert events[0][1]['exact_request_bytes'] is True
    assert events[0][1]['semantic_response_match'] is True
    assert events[0][1]['original_response_cdr_hex'] != events[0][1]['response_cdr_hex']


def test_terminal_pause_replay_rejects_different_response_bytes():
    value, clock = worker()
    from rclpy.serialization import serialize_message
    from mecanum_nav_rl.runtime_simulation.local_training_coordinator import BackendControlAck
    from mecanum_nav_rl_interfaces.srv import LocalTrainingBackendControl as Control
    request = Control.Request(); request.request_sequence = 4
    response = Control.Response(); response.schema_version = response.RESPONSE_SCHEMA_VERSION
    response.result = response.RESULT_APPLIED; response.request_sequence = 4
    original = BackendControlAck(serialize_message(request), serialize_message(response), clock.ns)
    rejected = Control.Response(); rejected.schema_version = rejected.RESPONSE_SCHEMA_VERSION
    rejected.result = rejected.RESULT_REJECTED; rejected.request_sequence = 4
    value.pause_ack = original
    async def replay(ack, *, deadline_ns):
        return NS(request_bytes=ack.request_bytes, response_bytes=b'different',
                  response=rejected, observed_steady_ns=clock.ns)
    value.control = NS(replay=replay)
    value.emit = lambda *_: None
    with pytest.raises(RuntimeError, match='semantic response differs'):
        asyncio.run(value.replay_pause_intent_after_terminal())


def test_abort_native_fault_and_callback_error_remain_visible():
    value, clock = worker()
    value.abort_requested = 'SIGTERM'
    with pytest.raises(RuntimeError, match='SIGTERM'):
        asyncio.run(value.until(lambda: True, deadline_ns=clock.ns + 1_000_000, phase='test'))
    value.abort_requested = None
    value.pump_error = ValueError('callback invalid')
    with pytest.raises(RuntimeError, match='callback failed') as error:
        value.check()
    assert str(error.value.__cause__) == 'callback invalid'
    value.pump_error = None; value.ingress.backend_state = NS(fault_flags=64)
    with pytest.raises(RuntimeError, match='fault flags=64'):
        value.check()


@pytest.fixture
def native_reader(tmp_path):
    value, clock = worker()
    path = tmp_path/'native-events.jsonl'
    value.descriptor = dict(native_events_path=str(path), run_id='B23_TEST', session_id='own-session',
        backend_instance_id=22, coordinator_ingress_instance_id=11,
        server_leader_pid=777, invocation_id='inv-1')
    value._native_offset, value._native_partial, value._native_input_watermark = 0, b'', 0
    record = dict(kind='B23_SAFETY_INPUT_OBSERVED',
        fields=dict(session='own-session', backend='22', ingress='11', sample='9'),
        server_leader_pid=777, invocation_id='inv-1')
    return value, path, record


def test_native_ack_reader_retains_partial_and_raw_ownership(native_reader):
    value, path, record = native_reader
    assert value.read_native_input_watermark() == 0
    raw = json.dumps(record).encode() + b'\n'
    path.write_bytes(raw[:20])
    assert value.read_native_input_watermark() == 0
    with path.open('ab') as stream: stream.write(raw[20:])
    assert value.read_native_input_watermark() == 9
    assert value.read_native_input_watermark() == 9


def test_native_safe_stop_acceptance_is_bound_to_exact_published_receipt(native_reader):
    value, path, _record = native_reader
    receipt = NS(final_publisher_instance_id=55, final_publish_sequence=12,
        source_sequence=7, publish_stamp_ns=300_000_000)
    ingress = dict(kind='B23_SAFE_STOP_RECEIPT_INGRESS', run_id='B23_TEST',
        fields=dict(publisher='55', key='12', source_sequence='7',
            stamp_ns='300000000', receive_ns='400000000'),
        server_leader_pid=777, invocation_id='inv-1')
    accepted = dict(kind='B23_RECEIPT_GATE_RESULT', run_id='B23_TEST',
        fields=dict(disposition='3', key='12', reason='accepted_once',
            sim_ns='1190000000', source='4', source_sequence='7', steady_ns='999000000',
            accepted_receive_steady_ns='900000000'),
        server_leader_pid=777, invocation_id='inv-1')
    path.write_text(json.dumps(ingress) + '\n' + json.dumps(accepted) + '\n')
    record = value.native_safe_stop_gate_acceptance_for_receipt(receipt)
    assert record == accepted

    unbound = NS(final_publisher_instance_id=55, final_publish_sequence=13,
        source_sequence=7, publish_stamp_ns=300_000_000)
    assert value.native_safe_stop_gate_acceptance_for_receipt(unbound) is None


def test_w1_watchdog_anchor_uses_native_receipt_receive_time_not_physics_tick(native_reader):
    value, path, _record = native_reader
    receipt = NS(final_publisher_instance_id=55, final_publish_sequence=12,
        source_sequence=7, publish_stamp_ns=300_000_000)
    ingress = dict(kind='B23_SAFE_STOP_RECEIPT_INGRESS', run_id='B23_TEST',
        fields=dict(publisher='55', key='12', source_sequence='7',
            stamp_ns='300000000', receive_ns='400000000'),
        server_leader_pid=777, invocation_id='inv-1')
    accepted = dict(kind='B23_RECEIPT_GATE_RESULT', run_id='B23_TEST',
        fields=dict(disposition='3', key='12', reason='accepted_once',
            sim_ns='1190000000', source='4', source_sequence='7',
            steady_ns='999000000', accepted_receive_steady_ns='900000000'),
        server_leader_pid=777, invocation_id='inv-1')
    path.write_text(json.dumps(ingress) + '\n' + json.dumps(accepted) + '\n')
    record = value.native_safe_stop_gate_acceptance_for_receipt(receipt)
    assert record['fields']['steady_ns'] == '999000000'  # physics-tick diagnostic
    assert value.native_safe_stop_gate_acceptance_steady_ns(record) == 900_000_000


def test_w1_pause_dispatch_uses_receive_time_for_remaining_watchdog_budget(native_reader):
    value, path, _record = native_reader
    from mecanum_nav_rl_interfaces.msg import SafetyLifecycleState
    from mecanum_nav_rl_interfaces.srv import LocalTrainingBackendControl as Control

    receipt = NS(final_publisher_instance_id=55, final_publish_sequence=12,
        source_sequence=7, sequence=7, publish_stamp_ns=300_000_000)
    ingress = dict(kind='B23_SAFE_STOP_RECEIPT_INGRESS', run_id='B23_TEST',
        fields=dict(publisher='55', key='12', source_sequence='7',
            stamp_ns='300000000', receive_ns='400000000'),
        server_leader_pid=777, invocation_id='inv-1')
    accepted = dict(kind='B23_RECEIPT_GATE_RESULT', run_id='B23_TEST',
        fields=dict(disposition='3', key='12', reason='accepted_once',
            sim_ns='1190000000', source='4', source_sequence='7', steady_ns='999000000',
            accepted_receive_steady_ns='900000000'),
        server_leader_pid=777, invocation_id='inv-1')
    path.write_text(json.dumps(ingress) + '\n' + json.dumps(accepted) + '\n')
    calls, transitions, confirmations, ordering = [], [], [], []
    life = SafetyLifecycleState()
    life.episode_generation, life.reset_epoch, life.runtime_generation = 3, 2, 4
    life.sequence = 8
    life.primary_state = life.PRIMARY_ACTIVE
    life.barrier_state = life.BARRIER_NON_READY
    life.header.frame_id = 'b2_training_arena'
    life.header.stamp.sec, life.header.stamp.nanosec = 1, 0
    life.barrier_stamp.sec, life.barrier_stamp.nanosec = 1, 0
    life.motion_permitted = False
    ack = NS(request_bytes=b'pause-request', response_bytes=b'pause-response')

    async def transact(operation, **kwargs):
        ordering.append('pause_request')
        calls.append((operation, kwargs))
        return ack

    value.control = NS(transact=transact)
    value.check = lambda **_kwargs: None
    value.deadline_ns = 2_000_000_000
    application = {'state':NS(applied_receipt_valid=True, local_zero_override=False,
        fault_flags=0, applied_final_publisher_instance_id=55,
        applied_final_publish_sequence=12, applied_physics_iteration=11,
        applied_sim_stamp=NS(sec=1, nanosec=190_000_000)), 'received_ns':980_000_000}
    value.now = lambda:990_000_000
    value.ros_now = lambda:ordering.append('clock_read') or 1_190_000_000

    async def until(predicate, *, deadline_ns, phase, **_kwargs):
        ordering.append('wait:'+phase)
        result = predicate()
        if result is None:
            raise AssertionError('unexpected wait: '+phase)
        return result

    value.until = until
    value.ingress = NS(lifecycle=life,
        application_for_receipt=lambda exact: ordering.append('application_lookup') or
            (application if exact is receipt else None),
        begin_pause_transition=lambda **kwargs: transitions.append(kwargs),
        confirm_pause_transition=lambda result: confirmations.append(result))
    value.final = NS(publisher_instance_id=55)
    value.fault_hooks = set()
    value.pause_ack = None
    value.expected_paused = False
    value.events = []
    value.emit = lambda name, facts: value.events.append((name, facts))
    result = asyncio.run(value.dispatch_w1_pause_after_native_acceptance(
        receipt, deadline_ns=1_500_000_000, published_ns=900_000_000))

    assert result is ack and value.pause_ack is ack and value.expected_paused
    assert len(calls) == len(transitions) == len(confirmations) == 1
    assert calls[0][0] == Control.Request.OP_PREPARE_RESET_PAUSE
    assert calls[0][1]['pause_fence_final_publish_sequence'] == 12
    assert calls[0][1]['pause_enter_budget_ms'] == 10
    assert 0 < calls[0][1]['deadline_ns'] <= 1_990_000_000
    assert transitions[0]['final_sequence'] == 12
    assert confirmations == [ack]
    assert ordering.index('application_lookup') < ordering.index('pause_request')
    assert ordering.index('clock_read') < ordering.index('pause_request')
    gate_observed = next(facts for name, facts in value.events
        if name == 'W1_PAUSE_GATE_ACCEPTANCE_OBSERVED')
    assert gate_observed['gate_accepted_steady_ns'] == 900_000_000
    assert gate_observed['gate_acceptance_physics_tick_ns'] == 999_000_000
    stages = [name for name, _facts in value.events if name.startswith('W1_PAUSE_')]
    assert stages == [
        'W1_PAUSE_GATE_WAIT_STARTED', 'W1_PAUSE_GATE_ACCEPTANCE_OBSERVED',
        'W1_PAUSE_APPLICATION_WAIT_STARTED', 'W1_PAUSE_APPLICATION_OBSERVED',
        'W1_PAUSE_NATIVE_REQUEST_READY', 'W1_PAUSE_NATIVE_REQUEST_ACK',
    ]


def test_w1_pause_dispatch_refuses_native_receipt_past_watchdog(native_reader):
    value, path, _record = native_reader
    receipt = NS(final_publisher_instance_id=55, final_publish_sequence=12,
        source_sequence=7, publish_stamp_ns=300_000_000)
    ingress = dict(kind='B23_SAFE_STOP_RECEIPT_INGRESS', run_id='B23_TEST',
        fields=dict(publisher='55', key='12', source_sequence='7',
            stamp_ns='300000000', receive_ns='400000000'),
        server_leader_pid=777, invocation_id='inv-1')
    accepted = dict(kind='B23_RECEIPT_GATE_RESULT', run_id='B23_TEST',
        fields=dict(disposition='3', key='12', reason='accepted_once',
            sim_ns='1190000000', source='4', source_sequence='7', steady_ns='899000000',
            accepted_receive_steady_ns='899000000'),
        server_leader_pid=777, invocation_id='inv-1')
    path.write_text(json.dumps(ingress) + '\n' + json.dumps(accepted) + '\n')
    value.ingress = NS(begin_pause_transition=lambda **_kwargs: pytest.fail(
        'stale W1 receipt must not dispatch pause'))
    value.control = NS(transact=lambda *_args, **_kwargs: pytest.fail(
        'stale W1 receipt must not send native control'))
    value.final = NS(publisher_instance_id=55)
    value.fault_hooks = set()
    value.check = lambda **_kwargs: None
    value.deadline_ns = 2_000_000_000
    with pytest.raises(TimeoutError, match='zero watchdog freshness'):
        asyncio.run(value.dispatch_w1_pause_after_native_acceptance(
            receipt, deadline_ns=1_500_000_000, published_ns=800_000_000))


def test_w1_pause_dispatch_does_not_freeze_future_application_clock(native_reader):
    value, path, _record = native_reader
    receipt = NS(final_publisher_instance_id=55, final_publish_sequence=12,
        source_sequence=7, sequence=7, publish_stamp_ns=300_000_000)
    ingress = dict(kind='B23_SAFE_STOP_RECEIPT_INGRESS', run_id='B23_TEST',
        fields=dict(publisher='55', key='12', source_sequence='7',
            stamp_ns='300000000', receive_ns='400000000'),
        server_leader_pid=777, invocation_id='inv-1')
    accepted = dict(kind='B23_RECEIPT_GATE_RESULT', run_id='B23_TEST',
        fields=dict(disposition='3', key='12', reason='accepted_once',
            sim_ns='1190000000', source='4', source_sequence='7', steady_ns='999000000',
            accepted_receive_steady_ns='999000000'),
        server_leader_pid=777, invocation_id='inv-1')
    path.write_text(json.dumps(ingress) + '\n' + json.dumps(accepted) + '\n')
    application = {'state':NS(applied_receipt_valid=True, local_zero_override=False,
        fault_flags=0, applied_final_publisher_instance_id=55,
        applied_final_publish_sequence=12, applied_physics_iteration=11,
        applied_sim_stamp=NS(sec=1, nanosec=190_000_000)), 'received_ns':1_000_000_000}
    value.now = lambda:1_000_000_000
    value.ros_now = lambda:1_180_000_000
    value.ingress = NS(application_for_receipt=lambda exact:application)
    value.control = NS(transact=lambda *_args, **_kwargs:pytest.fail(
        'native pause must not freeze simulation before ROS clock catches up'))
    value.final = NS(publisher_instance_id=55)
    value.fault_hooks = set()
    value.check = lambda **_kwargs:None

    async def until(predicate, *, deadline_ns, phase, **_kwargs):
        result = predicate()
        if result is not None:
            return result
        if phase == 'native W1 applied SAFE_STOP ROS clock catch-up':
            raise TimeoutError('clock did not catch up before unchanged watchdog cutoff')
        raise AssertionError('unexpected wait: '+phase)

    value.until = until
    with pytest.raises(TimeoutError, match='clock did not catch up'):
        asyncio.run(value.dispatch_w1_pause_after_native_acceptance(
            receipt, deadline_ns=1_500_000_000, published_ns=900_000_000))


@pytest.mark.parametrize('key,bad', [('invocation_id', 'inv-2'), ('server_leader_pid', 888)])
def test_native_ack_other_invocation_cannot_supply_drain_proof(native_reader, key, bad):
    value, path, record = native_reader
    record[key] = bad
    path.write_text(json.dumps(record) + '\n')
    with pytest.raises(RuntimeError, match='ownership mismatch'):
        value.read_native_input_watermark()
    assert value._native_input_watermark == 0


@pytest.mark.parametrize('key,bad', [('session', 'other'), ('backend', '23'), ('ingress', '12')])
def test_native_ack_other_source_cannot_supply_drain_proof(native_reader, key, bad):
    value, path, record = native_reader
    record['fields'][key] = bad
    path.write_text(json.dumps(record) + '\n')
    with pytest.raises(RuntimeError, match='ownership mismatch'):
        value.read_native_input_watermark()


def test_native_ack_corrupt_complete_record_is_not_an_empty_scan(native_reader):
    value, path, record = native_reader
    path.write_bytes(b'{invalid json}\n')
    with pytest.raises(json.JSONDecodeError):
        value.read_native_input_watermark()
    assert value._native_input_watermark == 0


def test_interleaved_gazebo_stdout_is_preserved_but_cannot_poison_native_watermark(native_reader, tmp_path):
    from mecanum_nav_rl.runtime_simulation.b23_runner import RunEvidence
    value, path, record = native_reader
    sink = RunEvidence(tmp_path, 'parent', run_id='B23_TEST', invocation_id='inv-1')
    events = []
    value.emit = lambda name, facts: events.append((name, facts))
    try:
        sink.record('owned_process_output', {
            'process':'server', 'pid':777,
            'text':('[Msg] B23_SAFETY_INPUT_OBSERVED session=own-session backend=22 '
                'ingress=11 sample=28[Msg] admission=0 episode='
                'B23_SAFE_STOP_RECEIPT_INGRESS publisher=B23_SAFE_STOP_RECEIPT_INGRESS '
                'publisher=1')})
        sink.sync()
        rows = [json.loads(line) for line in path.read_text().splitlines()]
        safety = [row for row in rows if row['kind'] == 'B23_SAFETY_INPUT_OBSERVED']
        assert len(safety) == 1
        assert safety[0]['fields'] == {
            'session':'own-session', 'backend':'22', 'ingress':'11', 'sample':'28'}
        assert safety[0]['raw_record']['facts']['text'].startswith('[Msg] B23_SAFETY_INPUT_OBSERVED')
        assert any(row['kind'] == 'B23_NATIVE_OUTPUT_REJECTED'
            and row['fields']['reason'] == 'event_marker_not_at_message_boundary' for row in rows)
        assert value.read_native_input_watermark() == 28

        sink.record('owned_process_output', {
            'process':'server', 'pid':777,
            'text':('[Msg] B23_SAFETY_INPUT_OBSERVED session=own-session backend='
                '[Msg] B23_SAFE_STOP_RECEIPT_INGRESS publisher=33 admission=0 '
                'backend=22 ingress=11 sample=28')})
        sink.sync()
        rows = [json.loads(line) for line in path.read_text().splitlines()]
        assert [row for row in rows if row['kind'] == 'B23_SAFETY_INPUT_OBSERVED'] == safety
        assert any(row['kind'] == 'B23_NATIVE_OUTPUT_REJECTED'
            and row['fields']['reason'] == 'incomplete_native_input_identity' for row in rows)
        assert value.read_native_input_watermark() == 28
    finally:
        sink.close()

    corrupt = {'kind':'B23_SAFETY_INPUT_OBSERVED',
        'fields':{'session':'own-session','backend':'[Msg]','ingress':'11','sample':'28[Msg]'},
        'server_leader_pid':777,'invocation_id':'inv-1'}
    with path.open('a') as stream:
        stream.write(json.dumps(corrupt) + '\n')
    assert value.read_native_input_watermark() == 28
    assert events[-1][0] == 'NATIVE_INPUT_WATERMARK_RECORD_REJECTED'

    valid = dict(kind='B23_SAFETY_INPUT_OBSERVED',
        fields=dict(session='own-session', backend='22', ingress='11', sample='29'),
        server_leader_pid=777, invocation_id='inv-1')
    with path.open('a') as stream:
        stream.write(json.dumps(valid) + '\n')
    assert value.read_native_input_watermark() == 29


def test_gazebo_error_prefix_parses_only_allowlisted_pause_latch_record(tmp_path):
    import json
    from mecanum_nav_rl.runtime_simulation.b23_runner import RunEvidence
    sink = RunEvidence(tmp_path, 'parent', run_id='B23_TEST_R01B', invocation_id='inv-1')
    try:
        sink.record('owned_process_output', {'process':'server','pid':777,
            'text':('\x1b[1;31m[Err]\x1b[0m [backend_system.cpp:3330] '
                '\x1b[1;31mB23_PAUSE_FAILURE_LATCHED detail=UNEXPECTED_PAUSE '
                'reason=6 fault_flags=1 local_zero_override=1 policy_open=0 '
                'reset_pause_failed=1 binding_revision=2 steady_ns=900\x1b[0m')})
        sink.record('owned_process_output', {'process':'server','pid':777,
            'text':'[Err] [other_system.cpp:1] B23_PAUSE_FAILURE_LATCHED detail=UNEXPECTED_PAUSE '
                'reason=6 fault_flags=1 local_zero_override=1 policy_open=0 '
                'reset_pause_failed=1 binding_revision=2 steady_ns=901'})
        sink.sync()
        rows = [json.loads(line) for line in (tmp_path/'native-events.jsonl').read_text().splitlines()]
        accepted = [row for row in rows if row['kind']=='B23_PAUSE_FAILURE_LATCHED']
        assert len(accepted) == 1
        assert accepted[0]['fields'] == {'detail':'UNEXPECTED_PAUSE','reason':'6',
            'fault_flags':'1','local_zero_override':'1','policy_open':'0',
            'reset_pause_failed':'1','binding_revision':'2','steady_ns':'900'}
        assert accepted[0]['run_id']=='B23_TEST_R01B'
        assert accepted[0]['invocation_id']=='inv-1'
        assert accepted[0]['server_leader_pid']==777
        assert any(row['kind']=='B23_NATIVE_OUTPUT_REJECTED'
            and row['fields'].get('reason')=='event_marker_not_at_message_boundary'
            for row in rows)
    finally:
        sink.close()


def test_native_policy_admission_ack_is_bound_before_stream_freeze(native_reader):
    value, path, record = native_reader
    record['kind'] = 'B23_ADMISSION_ACCEPTED'
    path.write_text(json.dumps(record) + '\n')
    assert value.read_native_input_watermark() == 9


def test_final_output_drain_resnapshots_same_sequence_after_writer_ack():
    from mecanum_nav_rl_interfaces.msg import CommandEnvelope, FinalIssuedCommandReceipt

    def output(stamp_ns):
        return NS(source=CommandEnvelope.SOURCE_POLICY, source_instance_id=44,
            sequence=7, episode_generation=1, reset_epoch=2, runtime_generation=3,
            header=NS(frame_id='base_link', stamp=NS(sec=1, nanosec=stamp_ns)),
            twist=NS(linear=NS(x=0., y=0., z=0.),
                angular=NS(x=0., y=0., z=0.)))

    stale, current = output(250_000_000), output(260_000_000)
    adapter = NS(last_output=stale, set_stream_enabled=lambda _enabled: None)
    ack_calls = []
    def wait_for_all_acked(timeout):
        ack_calls.append(timeout.nanoseconds)
        if len(ack_calls) == 1:
            # A timer tick that had already entered publish completes after
            # stream disable. It reuses source sequence 7 with a newer stamp.
            adapter.last_output = current
        return True

    def receipt(publish_sequence, stamp):
        value = FinalIssuedCommandReceipt()
        value.header.frame_id = 'base_link'
        value.header.stamp.sec = 1
        value.header.stamp.nanosec = stamp
        value.source = CommandEnvelope.SOURCE_POLICY
        value.source_instance_id = 44
        value.sequence = 7
        value.final_publisher_instance_id = 55
        value.final_publish_sequence = publish_sequence
        value.final_command.linear.x = 0.
        value.final_command.linear.y = 0.
        value.final_command.angular.z = 0.
        return value
    first, late = receipt(20, 260_000_000), receipt(21, 270_000_000)
    current_receipt = [first]
    lookup_count = [0]
    state = NS(applied_receipt_valid=True, local_zero_override=False,
        fault_flags=0, applied_final_publisher_instance_id=55,
        applied_final_publish_sequence=20)
    selected = []
    applications = {20:{'state':state, 'received_ns':123}}
    clock = [100]
    async def until(predicate, *, deadline_ns, phase, **_kwargs):
        value = predicate()
        if value is None:
            raise AssertionError(f'unexpected wait in {phase}')
        return value
    def latest_for_output(value):
        lookup_count[0] += 1
        if lookup_count[0] == 2:
            # A duplicate publication of the same Safety key reaches the
            # receipt ingress after the first already-applied receipt.
            current_receipt[0] = late
            state.applied_final_publish_sequence = 21
            applications[21] = {'state':state, 'received_ns':456}
        selected.append(value.header.stamp.nanosec)
        return current_receipt[0]
    io = NS(now=lambda: clock[0], final=NS(publisher_instance_id=55,
        latest_publication_for_output=latest_for_output),
        ingress=NS(policy_application_for_receipt=lambda item: applications.get(
            item.final_publish_sequence)),
        emit=lambda *_args: None, until=until, pause=asyncio.sleep)
    adapter.node = NS(_accepted_pub=NS(wait_for_all_acked=wait_for_all_acked))

    asyncio.run(drain_final_publication_before_close(
        io, adapter, deadline_ns=1_000_000_000))

    assert len(ack_calls) == 2
    assert selected == [260_000_000, 260_000_000, 260_000_000]


def test_w1_receipt_arriving_during_ack_notifies_before_fence_completes():
    """Receipt đến sau lookup vẫn phải mở early pause, không bỏ ACK/application."""
    from mecanum_nav_rl_interfaces.msg import CommandEnvelope, FinalIssuedCommandReceipt
    output = NS(source=CommandEnvelope.SOURCE_SAFE_STOP, source_instance_id=44,
        sequence=7, episode_generation=1, reset_epoch=2, runtime_generation=3,
        header=NS(frame_id='base_link', stamp=NS(sec=1, nanosec=260_000_000)),
        twist=NS(linear=NS(x=0., y=0., z=0.), angular=NS(x=0., y=0., z=0.)))
    receipt = FinalIssuedCommandReceipt()
    receipt.header.frame_id = 'base_link'
    receipt.header.stamp.sec = 1
    receipt.header.stamp.nanosec = 260_000_000
    receipt.source = FinalIssuedCommandReceipt.SOURCE_SAFE_STOP
    receipt.source_instance_id = 44
    receipt.episode_generation, receipt.reset_epoch, receipt.runtime_generation = 1, 2, 3
    receipt.sequence = 7
    receipt.final_publisher_instance_id = 55
    receipt.final_publish_sequence = 20
    application = {'state':NS(applied_receipt_valid=True, local_zero_override=False,
        fault_flags=0, applied_final_publisher_instance_id=55,
        applied_final_publish_sequence=20, applied_physics_iteration=11,
        physics_iteration=11, applied_sim_stamp=NS(sec=1, nanosec=270_000_000),
        header=NS(stamp=NS(sec=1, nanosec=270_000_000))), 'received_ns':0}
    ack_started, ack_release = threading.Event(), threading.Event()
    receipt_available = threading.Event()
    notified, calls = [], []
    def writer_ack(_timeout):
        ack_started.set()
        assert ack_release.wait(1.0)
        calls.append('ack_complete')
        return True
    def lookup(_output): return receipt if receipt_available.is_set() else None
    async def until(predicate, *, deadline_ns, phase, **_kwargs):
        while (value := predicate()) is None:
            await asyncio.sleep(.001)
        return value
    adapter = NS(last_output=output, set_stream_enabled=lambda _enabled:None,
        node=NS(_accepted_pub=NS(wait_for_all_acked=writer_ack)))
    io = NS(now=time.monotonic_ns, final=NS(publisher_instance_id=55,
        latest_publication_for_output=lookup), ingress=NS(
        application_for_receipt=lambda _receipt:(calls.append('application') or application)),
        emit=lambda *_args:None, until=until, pause=asyncio.sleep)
    async def exercise():
        task = asyncio.create_task(drain_final_publication_before_close(io, adapter,
            deadline_ns=time.monotonic_ns()+2_000_000_000,
            maintain_output_until_applied=True, output_frozen=True,
            on_receipt_ready=notified.append))
        try:
            assert await asyncio.to_thread(ack_started.wait, .5)
            receipt_available.set()
            await asyncio.sleep(.030)
            early = list(notified)
            assert not task.done()
        finally:
            ack_release.set()
        result = await task
        assert result.final_publish_sequence == 20
        assert calls[0] == 'ack_complete' and 'application' in calls[1:]
        assert early == [receipt], 'receipt phải thông báo khi ACK còn đang chờ'
    asyncio.run(exercise())


@pytest.mark.parametrize('case', ['ack_false', 'ack_raise', 'watcher_error',
    'callback_error', 'identity_change', 'receipt_mismatch', 'watch_timeout',
    'first_watcher_then_ack', 'watcher_and_emit_error', 'ack_cancelled_error',
    'sweep_ack_raise', 'submit_failure', 'watcher_then_cancel',
    'cancel_then_watcher', 'cancel'])
def test_frozen_w1_receipt_watcher_errors_and_lifetime(case):
    from mecanum_nav_rl_interfaces.msg import CommandEnvelope, FinalIssuedCommandReceipt
    output = NS(source=CommandEnvelope.SOURCE_SAFE_STOP, source_instance_id=44,
        sequence=7, episode_generation=1, reset_epoch=2, runtime_generation=3,
        header=NS(frame_id='base_link', stamp=NS(sec=1, nanosec=260_000_000)),
        twist=NS(linear=NS(x=0., y=0., z=0.), angular=NS(x=0., y=0., z=0.)))
    receipt = FinalIssuedCommandReceipt()
    receipt.source = FinalIssuedCommandReceipt.SOURCE_SAFE_STOP
    receipt.source_instance_id, receipt.sequence = 44, 7
    receipt.episode_generation, receipt.reset_epoch, receipt.runtime_generation = 1, 2, 3
    receipt.final_publisher_instance_id, receipt.final_publish_sequence = 55, 20
    started, release, available = threading.Event(), threading.Event(), threading.Event()
    events, notified = [], []
    def ack(_timeout):
        started.set()
        assert release.wait(1.)
        if case == 'ack_cancelled_error':
            raise asyncio.CancelledError('native callable cancelled')
        if case in ('ack_raise', 'first_watcher_then_ack', 'sweep_ack_raise'):
            raise ValueError('ack failure')
        return case != 'ack_false'
    def lookup(_output):
        if not available.is_set(): return None
        if case in ('watcher_error', 'first_watcher_then_ack', 'watcher_then_cancel',
                    'cancel_then_watcher'):
            raise RuntimeError('watcher lookup failure')
        if case == 'receipt_mismatch': receipt.source_instance_id = 999
        return receipt
    def notify(value):
        if case in ('callback_error', 'watcher_and_emit_error'):
            raise RuntimeError('callback failure')
        notified.append(value)
    async def until(predicate, *, deadline_ns, phase, **_kwargs):
        while (value := predicate()) is None:
            if case == 'watch_timeout' and available.is_set():
                raise TimeoutError('watcher deadline')
            await asyncio.sleep(.001)
        return value
    adapter = NS(last_output=output, set_stream_enabled=lambda _:None,
        node=NS(_accepted_pub=NS(wait_for_all_acked=ack)))
    def emit(name, facts):
        if case == 'watcher_and_emit_error' and name == 'SAFETY_OUTPUT_WRITER_ACK_WAIT_COMPLETED':
            raise ValueError('evidence sink failure')
        events.append((name, facts))
    io = NS(now=time.monotonic_ns, final=NS(publisher_instance_id=55,
        latest_publication_for_output=lookup), ingress=NS(application_for_receipt=lambda _:None),
        emit=emit, until=until, pause=asyncio.sleep)
    async def exercise():
        task = asyncio.create_task(drain_final_publication_before_close(io, adapter,
            deadline_ns=time.monotonic_ns()+2_000_000_000,
            maintain_output_until_applied=True, output_frozen=True, on_receipt_ready=notify))
        if case == 'submit_failure':
            loop = asyncio.get_running_loop()
            original = loop.run_in_executor
            def fail_submit(*_args): raise RuntimeError('executor refused submit')
            loop.run_in_executor = fail_submit
            try:
                with pytest.raises(RuntimeError, match='executor refused submit'):
                    await asyncio.wait_for(task, timeout=.5)
                assert not started.is_set()
                assert not [t for t in asyncio.all_tasks() if t is not asyncio.current_task()
                    and t.get_name() == 'b23-frozen-w1-receipt-watcher']
            finally:
                loop.run_in_executor = original
            return
        try:
            assert await asyncio.to_thread(started.wait, .5)
            if case == 'identity_change': output.sequence = 8
            if case == 'cancel_then_watcher':
                task.cancel()
                await asyncio.sleep(.005)
            available.set()
            await asyncio.sleep(.030)
            if case == 'sweep_ack_raise':
                ack_tasks = [t for t in asyncio.all_tasks() if t.get_name() == 'b23-frozen-w1-writer-ack']
                for ack_task in ack_tasks: ack_task.cancel()
                assert not ack_tasks
                assert not task.done()
            if case in ('cancel', 'watcher_then_cancel'):
                task.cancel()
                await asyncio.sleep(.005)
                task.cancel()
                await asyncio.sleep(.005)
                assert not task.done(), 'publisher ACK còn chạy phải được join'
        finally:
            release.set()
        expected = {'ack_false':TimeoutError, 'ack_raise':ValueError,
            'watcher_error':RuntimeError, 'callback_error':RuntimeError,
            'identity_change':RuntimeError, 'receipt_mismatch':RuntimeError,
            'watch_timeout':TimeoutError, 'first_watcher_then_ack':RuntimeError,
            'watcher_and_emit_error':RuntimeError, 'ack_cancelled_error':asyncio.CancelledError,
            'sweep_ack_raise':ValueError, 'watcher_then_cancel':RuntimeError,
            'cancel_then_watcher':asyncio.CancelledError, 'cancel':asyncio.CancelledError}[case]
        with pytest.raises(expected) as failure:
            await task
        if case == 'ack_false':
            assert any(e == 'SAFETY_OUTPUT_WRITER_ACK_WAIT_COMPLETED' and f['acknowledged'] is False
                for e, f in events)
        if case == 'watcher_then_cancel':
            assert str(failure.value) == 'watcher lookup failure'
            assert any('CancelledError' in note for note in failure.value.__notes__)
            assert failure.value.__cause__ is None and failure.value.__context__ is None
        if case == 'cancel_then_watcher':
            assert any('watcher lookup failure' in note for note in failure.value.__notes__)
        if case == 'watcher_and_emit_error':
            assert str(failure.value) == 'callback failure'
            assert any('evidence sink failure' in note for note in failure.value.__notes__)
        if case == 'first_watcher_then_ack':
            assert str(failure.value) == 'watcher lookup failure'
            assert any('ack failure' in note for note in failure.value.__notes__)
            assert failure.value.__cause__ is None and failure.value.__context__ is None
        await asyncio.sleep(0)
        assert not [t for t in asyncio.all_tasks() if t is not asyncio.current_task()
            and t.get_name() in ('b23-frozen-w1-receipt-watcher', 'b23-frozen-w1-writer-ack')]
    asyncio.run(asyncio.wait_for(exercise(), timeout=3.))


def test_w1_pause_dispatch_notifier_runs_before_slow_writer_fence():
    from mecanum_nav_rl_interfaces.msg import CommandEnvelope, FinalIssuedCommandReceipt

    output = NS(source=CommandEnvelope.SOURCE_SAFE_STOP, source_instance_id=44,
        sequence=7, episode_generation=1, reset_epoch=2, runtime_generation=3,
        header=NS(frame_id='base_link', stamp=NS(sec=1, nanosec=260_000_000)),
        twist=NS(linear=NS(x=0., y=0., z=0.),
            angular=NS(x=0., y=0., z=0.)))
    receipt = FinalIssuedCommandReceipt()
    receipt.header.frame_id = 'base_link'
    receipt.header.stamp.sec = 1
    receipt.header.stamp.nanosec = 260_000_000
    receipt.source = FinalIssuedCommandReceipt.SOURCE_SAFE_STOP
    receipt.source_instance_id = 44
    receipt.sequence = 7
    receipt.final_publisher_instance_id = 55
    receipt.final_publish_sequence = 20
    receipt.final_command.linear.x = 0.
    receipt.final_command.linear.y = 0.
    receipt.final_command.angular.z = 0.
    notified, ack_order, events = [], [], []
    clock_ns = [50_000_000]
    application = {'state':NS(applied_receipt_valid=True, local_zero_override=False,
        fault_flags=0, applied_final_publisher_instance_id=55,
        applied_final_publish_sequence=20, applied_physics_iteration=11,
        physics_iteration=11, applied_sim_stamp=NS(sec=1, nanosec=270_000_000),
        header=NS(stamp=NS(sec=1, nanosec=270_000_000))), 'received_ns':0}
    def writer_ack(_timeout):
        ack_order.append(bool(notified))
        # A redundant second fence would consume the exact application's
        # unchanged 100 ms freshness budget in the production close path.
        clock_ns[0] += 45_000_000
        return True
    adapter = NS(last_output=output, set_stream_enabled=lambda _enabled: None,
        node=NS(_accepted_pub=NS(wait_for_all_acked=writer_ack)))
    io = NS(now=lambda:clock_ns[0], final=NS(publisher_instance_id=55,
        latest_publication_for_output=lambda _output:receipt),
        ingress=NS(application_for_receipt=lambda _receipt:application),
        emit=lambda event, facts:events.append((event,facts)),
        until=lambda *args, **kwargs:None)
    async def until(predicate, *, deadline_ns, phase, **_kwargs):
        value = predicate()
        if value is None:
            raise AssertionError(f'unexpected wait in {phase}')
        return value
    io.until = until
    io.pause = asyncio.sleep
    result = asyncio.run(drain_final_publication_before_close(
        io, adapter, deadline_ns=1_000_000_000,
        maintain_output_until_applied=True, output_frozen=True,
        on_receipt_ready=notified.append))
    assert result.final_publish_sequence == 20
    assert notified == [receipt]
    assert ack_order and all(ack_order), 'W1 callback must start before publisher fence waits'
    assert len(ack_order) == 1, 'a frozen exact receipt needs only the pre-join writer fence'
    assert clock_ns[0] - application['received_ns'] <= 100_000_000


def test_final_output_drain_keeps_policy_stream_live_until_exact_application():
    from mecanum_nav_rl_interfaces.msg import CommandEnvelope, FinalIssuedCommandReceipt

    def output(sequence, stamp_ns):
        return NS(source=CommandEnvelope.SOURCE_POLICY, source_instance_id=44,
            sequence=sequence, episode_generation=1, reset_epoch=2, runtime_generation=3,
            header=NS(frame_id='base_link', stamp=NS(sec=1, nanosec=stamp_ns)),
            twist=NS(linear=NS(x=.1, y=0., z=0.),
                angular=NS(x=0., y=0., z=0.)))

    def receipt(sequence, publish_sequence, stamp_ns):
        value = FinalIssuedCommandReceipt()
        value.header.frame_id = 'base_link'
        value.header.stamp.sec = 1
        value.header.stamp.nanosec = stamp_ns
        value.source = CommandEnvelope.SOURCE_POLICY
        value.source_instance_id = 44
        value.sequence = sequence
        value.final_publisher_instance_id = 55
        value.final_publish_sequence = publish_sequence
        value.final_command.linear.x = .1
        return value

    first = output(7, 260_000_000)
    in_flight = output(8, 270_000_000)
    receipts = {7:receipt(7, 20, 260_000_000), 8:receipt(8, 21, 270_000_000)}
    states = {
        20:NS(applied_receipt_valid=True, local_zero_override=False, fault_flags=0,
            applied_final_publisher_instance_id=55, applied_final_publish_sequence=20),
        21:NS(applied_receipt_valid=True, local_zero_override=False, fault_flags=0,
            applied_final_publisher_instance_id=55, applied_final_publish_sequence=21),
        22:NS(applied_receipt_valid=True, local_zero_override=False, fault_flags=0,
            applied_final_publisher_instance_id=55, applied_final_publish_sequence=22),
    }
    application_sequences = []
    stream_calls = []
    ack_calls = []
    def writer_ack(_timeout):
        ack_calls.append('ack')
        if len(ack_calls) < 2:
            assert not any(enabled is False for enabled in stream_calls), (
                'keep POLICY refresh live until native application joins')
        if len(ack_calls) == 3:
            # A same-output POLICY receipt can already be in flight when the
            # selector lock closes. The post-close writer fence must discover
            # and join its exact application before allowing SAFE_STOP.
            receipts[8] = receipt(8, 22, 270_000_000)
        return True
    def set_stream_enabled(enabled):
        stream_calls.append(enabled)
    adapter = NS(last_output=first,
        set_stream_enabled=set_stream_enabled,
        set_policy_hold=lambda _hold: None,
        node=NS(_accepted_pub=NS(wait_for_all_acked=writer_ack)))

    def application_for_receipt(item):
        application_sequences.append(item.final_publish_sequence)
        if item.final_publish_sequence == 20:
            assert not any(enabled is False for enabled in stream_calls), (
                'selector must remain live while the first receipt awaits application')
            # A later POLICY output can complete while the selected receipt is
            # being joined. The drain must fence and validate that exact output.
            adapter.last_output = in_flight
        elif item.final_publish_sequence == 21:
            assert not any(enabled is False for enabled in stream_calls), (
                'keep POLICY refresh live through the newest exact application')
        elif item.final_publish_sequence == 22:
            assert any(enabled is False for enabled in stream_calls), (
                'join the final writer-fenced receipt after selector quiesce')
        application = {'state':states[item.final_publish_sequence], 'received_ns':item.final_publish_sequence}
        return application

    async def until(predicate, *, deadline_ns, phase, **_kwargs):
        value = predicate()
        if value is None:
            raise AssertionError(f'unexpected wait in {phase}')
        return value

    def latest_for_output(item):
        return receipts[item.sequence]

    io = NS(now=lambda:100, final=NS(publisher_instance_id=55,
        latest_publication_for_output=latest_for_output),
        ingress=NS(policy_application_for_receipt=application_for_receipt),
        emit=lambda *_args:None, until=until, pause=asyncio.sleep)
    result = asyncio.run(drain_final_publication_before_close(
        io, adapter, deadline_ns=1_000_000_000,
        maintain_output_until_applied=True))

    assert result.final_publish_sequence == 22
    assert application_sequences == [20, 21, 22]
    assert stream_calls and all(enabled is False for enabled in stream_calls)
    assert ack_calls == ['ack', 'ack', 'ack']


def test_final_output_drain_uses_prior_real_policy_receipt_when_latest_key_output_is_cutoff_deferred():
    from mecanum_nav_rl_interfaces.msg import CommandEnvelope, FinalIssuedCommandReceipt

    selected = NS(source=CommandEnvelope.SOURCE_POLICY, source_instance_id=44,
        sequence=8, episode_generation=1, reset_epoch=2, runtime_generation=3,
        header=NS(frame_id='base_link', stamp=NS(sec=1, nanosec=270_000_000)),
        twist=NS(linear=NS(x=.2, y=0., z=0.),
            angular=NS(x=0., y=0., z=0.)))
    prior = FinalIssuedCommandReceipt()
    prior.header.frame_id = 'base_link'
    prior.header.stamp.sec, prior.header.stamp.nanosec = 1, 260_000_000
    prior.source = CommandEnvelope.SOURCE_POLICY
    prior.source_instance_id, prior.sequence = 44, 8
    prior.episode_generation, prior.reset_epoch, prior.runtime_generation = 1, 2, 3
    prior.final_publisher_instance_id, prior.final_publish_sequence = 55, 20
    prior.final_command.linear.x = .1
    state = NS(applied_receipt_valid=True, local_zero_override=False,
        fault_flags=0, applied_final_publisher_instance_id=55,
        applied_final_publish_sequence=20)
    ack_calls = []
    events = []
    adapter = NS(last_output=selected,
        set_stream_enabled=lambda _enabled: None,
        set_policy_hold=lambda _hold: None,
        node=NS(_accepted_pub=NS(wait_for_all_acked=lambda _timeout: ack_calls.append('ack') or True)))

    async def until(predicate, *, deadline_ns, phase, **_kwargs):
        value = predicate()
        if value is None:
            raise AssertionError(f'unexpected wait in {phase}')
        return value

    io = NS(now=lambda:100,
        final=NS(publisher_instance_id=55,
            latest_publication_for_output=lambda _output: None,
            publication_for_source_sequence=lambda *, source, sequence:
                prior if (source, sequence) == (CommandEnvelope.SOURCE_POLICY, 8) else None),
        ingress=NS(policy_application_for_receipt=lambda item:
            {'state':state, 'received_ns':123} if item is prior else None),
        emit=lambda name, facts: events.append((name, facts)), until=until,
        pause=asyncio.sleep)

    result = asyncio.run(drain_final_publication_before_close(
        io, adapter, deadline_ns=1_000_000_000,
        maintain_output_until_applied=True,
        retry_policy_cutoff=lambda: (_ for _ in ()).throw(
            AssertionError('do not retry after a real receipt for this POLICY key exists'))))

    assert result is prior
    assert ack_calls == ['ack', 'ack', 'ack']
    selected_event = next(facts for name, facts in events
        if name == 'POLICY_OUTPUT_SELECTED_WITHOUT_FINAL_PUBLICATION')
    assert selected_event['step_index'] == 8
    assert selected_event['last_applied_final_publish_sequence'] == 20


def test_final_output_drain_joins_retained_safe_stop_when_selector_snapshot_is_stale():
    from mecanum_nav_rl_interfaces.msg import CommandEnvelope, FinalIssuedCommandReceipt
    from mecanum_nav_rl.core.issued_command_cutoff import ReceiptSource
    from mecanum_nav_rl.core.lifecycle_types import EpisodeLifecycleIdentity

    policy = NS(source=CommandEnvelope.SOURCE_POLICY, source_instance_id=44,
        sequence=8, episode_generation=1, reset_epoch=2, runtime_generation=3,
        header=NS(frame_id='base_link', stamp=NS(sec=1, nanosec=260_000_000)),
        twist=NS(linear=NS(x=.1, y=0., z=0.),
            angular=NS(x=0., y=0., z=0.)))
    safe_stop = NS(source=CommandEnvelope.SOURCE_SAFE_STOP, source_instance_id=55,
        sequence=109, episode_generation=1, reset_epoch=2, runtime_generation=3,
        header=NS(frame_id='base_link', stamp=NS(sec=1, nanosec=280_000_000)),
        twist=NS(linear=NS(x=0., y=0., z=0.),
            angular=NS(x=0., y=0., z=0.)))

    def receipt(*, source, source_id, sequence, publish_sequence, stamp_ns):
        value = FinalIssuedCommandReceipt()
        value.header.frame_id = 'base_link'
        value.header.stamp.sec, value.header.stamp.nanosec = divmod(stamp_ns, 1_000_000_000)
        value.source = source
        value.source_instance_id = source_id
        value.sequence = sequence
        value.episode_generation, value.reset_epoch, value.runtime_generation = 1, 2, 3
        value.final_publisher_instance_id = 55
        value.final_publish_sequence = publish_sequence
        return value

    policy_receipt = receipt(source=FinalIssuedCommandReceipt.SOURCE_POLICY,
        source_id=44, sequence=8, publish_sequence=20, stamp_ns=1_260_000_000)
    safe_receipt = receipt(source=FinalIssuedCommandReceipt.SOURCE_SAFE_STOP,
        source_id=55, sequence=109, publish_sequence=21, stamp_ns=1_280_000_000)
    safe_view = NS(source=ReceiptSource.SAFE_STOP, source_instance_id=55,
        sequence=109, source_sequence=109, step_index=0, transition_id='',
        final_publisher_instance_id=55, final_publish_sequence=21,
        publish_stamp_ns=1_280_000_000,
        lifecycle=EpisodeLifecycleIdentity(1, 2, 3), final_command=(0., 0., 0.))
    state = NS(applied_receipt_valid=True, local_zero_override=False,
        fault_flags=0, applied_final_publisher_instance_id=55,
        applied_final_publish_sequence=21)
    adapter = NS(last_output=policy, set_stream_enabled=lambda _enabled: None,
        set_policy_hold=lambda _hold: None,
        node=NS(_accepted_pub=NS(wait_for_all_acked=lambda _timeout: True)))
    events = []

    async def until(predicate, *, deadline_ns, phase, **_kwargs):
        value = predicate()
        if value is None:
            raise AssertionError(f'unexpected wait in {phase}')
        return value

    ingress = NS(receipts=[safe_view], safe_stop_source_id=55,
        policy_application_for_receipt=lambda _receipt: None,
        application_for_receipt=lambda value: (
            {'state': state, 'received_ns': 123} if value is safe_view else None))
    final = NS(publisher_instance_id=55,
        latest_publication_for_output=lambda value: (
            policy_receipt if value.source == CommandEnvelope.SOURCE_POLICY
                and value.sequence == 8 else
            safe_receipt if value.source == CommandEnvelope.SOURCE_SAFE_STOP
                and value.sequence == 109 else None),
        publication_for_source_sequence=lambda *, source, sequence: (
            safe_receipt if source == FinalIssuedCommandReceipt.SOURCE_SAFE_STOP
                and sequence == 109 else None))
    io = NS(now=lambda: 200, final=final, ingress=ingress,
        emit=lambda name, facts: events.append((name, facts)), until=until,
        pause=asyncio.sleep)

    result = asyncio.run(drain_final_publication_before_close(
        io, adapter, deadline_ns=1_000_000_000,
        maintain_output_until_applied=True))

    assert result is safe_receipt
    joined = next(facts for name, facts in events
        if name == 'SAFE_STOP_APPLICATION_JOINED_DURING_POLICY_CLOSE')
    assert joined['policy_final_publish_sequence'] == 20
    assert joined['final_publish_sequence'] == 21


def test_final_output_drain_joins_latest_same_key_publication_after_cutoff_snapshot(tmp_path):
    import json
    from mecanum_nav_rl_interfaces.msg import CommandEnvelope, FinalIssuedCommandReceipt
    from mecanum_nav_rl.runtime_simulation.local_training_ingress import stamp_ns
    from rclpy.serialization import serialize_message

    def output(stamp):
        value = CommandEnvelope()
        value.source = CommandEnvelope.SOURCE_POLICY
        value.source_instance_id = 44
        value.sequence = 8
        value.episode_generation, value.reset_epoch, value.runtime_generation = 1, 2, 3
        value.header.frame_id = 'base_link'
        value.header.stamp.sec, value.header.stamp.nanosec = divmod(stamp, 1_000_000_000)
        value.twist.linear.x = .1
        return value

    def receipt(publish_sequence, stamp):
        value = FinalIssuedCommandReceipt()
        value.header.frame_id = 'base_link'
        value.header.stamp.sec, value.header.stamp.nanosec = divmod(stamp, 1_000_000_000)
        value.source = FinalIssuedCommandReceipt.SOURCE_POLICY
        value.source_instance_id, value.sequence = 44, 8
        value.step_index, value.transition_id = 8, 'transition-8'
        value.episode_generation, value.reset_epoch, value.runtime_generation = 1, 2, 3
        value.final_publisher_instance_id = 55
        value.final_publish_sequence = publish_sequence
        value.final_command.linear.x = .1
        return value

    first, selected = output(1_260_000_000), output(1_300_000_000)
    first_receipt, selected_receipt = receipt(20, 1_260_000_000), receipt(21, 1_280_000_000)
    latest_receipt = receipt(22, 1_290_000_000)
    older_receipt = receipt(19, 1_270_000_000)
    older_row = {'event':'policy_final_published','run_id':'run','facts':{
        'identity':[1,2,3], 'publish_sequence':19, 'publisher_instance_id':55,
        'receipt_cdr_hex':bytes(serialize_message(older_receipt)).hex(),
        'source_instance_id':44, 'source_sequence':8, 'step_index':8,
        'transition_id':'transition-8'}}
    first_row = {'event':'policy_final_published','run_id':'run','facts':{
        'identity':[1,2,3], 'publish_sequence':20, 'publisher_instance_id':55,
        'receipt_cdr_hex':bytes(serialize_message(first_receipt)).hex(),
        'source_instance_id':44, 'source_sequence':8, 'step_index':8,
        'transition_id':'transition-8'}}
    published_row = {'event':'policy_final_published','run_id':'run', 'facts':{
        'identity':[1,2,3], 'publish_sequence':21, 'publisher_instance_id':55,
        'receipt_cdr_hex':bytes(serialize_message(selected_receipt)).hex(),
        'source_instance_id':44, 'source_sequence':8, 'step_index':8,
        'transition_id':'transition-8'}}
    latest_row = {'event':'policy_final_published','run_id':'run', 'facts':{
        'identity':[1,2,3], 'publish_sequence':22, 'publisher_instance_id':55,
        'receipt_cdr_hex':bytes(serialize_message(latest_receipt)).hex(),
        'source_instance_id':44, 'source_sequence':8, 'step_index':8,
        'transition_id':'transition-8'}}
    (tmp_path/'policy_final_published.jsonl').write_text(
        json.dumps(older_row)+'\n'+json.dumps(first_row)+'\n'+json.dumps(published_row)
        +'\n'+json.dumps(latest_row)+'\n')
    states = {20:NS(applied_receipt_valid=True,local_zero_override=False,fault_flags=0,
            applied_final_publisher_instance_id=55,applied_final_publish_sequence=20),
        21:NS(applied_receipt_valid=True,local_zero_override=False,fault_flags=0,
            applied_final_publisher_instance_id=55,applied_final_publish_sequence=21)}
    states[22] = NS(applied_receipt_valid=True,local_zero_override=False,fault_flags=0,
        applied_final_publisher_instance_id=55,applied_final_publish_sequence=22)
    ingress_ready = set()
    adapter = NS(last_output=first, set_stream_enabled=lambda _enabled: None,
        set_policy_hold=lambda _hold: None,
        node=NS(_accepted_pub=NS(wait_for_all_acked=lambda _timeout: True)))
    events = []

    async def until(predicate, *, deadline_ns, phase, **_kwargs):
        if phase == 'latest POLICY application before close':
            adapter.last_output = selected
        if phase == 'published POLICY receipt native ingress before close':
            ingress_ready.add(20)
        if phase == 'published same-key POLICY receipt native ingress':
            ingress_ready.add(22)
        if phase == 'published same-key POLICY exact native application':
            ingress_ready.add(22)
        value = predicate()
        if value is None:
            raise AssertionError(f'unexpected wait in {phase}')
        return value

    def latest_for_output(value):
        if stamp_ns(value.header.stamp) == stamp_ns(first.header.stamp):
            return first_receipt if 20 in ingress_ready else None
        return None

    def by_source_sequence(**_kwargs):
        if 22 in ingress_ready:
            return latest_receipt
        return selected_receipt if 21 in ingress_ready else None

    ingress = NS(policy_application_for_receipt=lambda value:
        {'state':states[value.final_publish_sequence], 'received_ns':value.final_publish_sequence}
        if value.final_publish_sequence in (20, 21, 22) and
            (value.final_publish_sequence != 22 or 22 in ingress_ready) else None,
        receipt_for_publication_sequence=lambda sequence: (
            NS(source=__import__('mecanum_nav_rl.core.issued_command_cutoff',
                fromlist=['ReceiptSource']).ReceiptSource.POLICY,
                source_sequence=8,source_instance_id=44,final_publisher_instance_id=55,
                final_publish_sequence=sequence,
                lifecycle=__import__('mecanum_nav_rl.core.lifecycle_types',
                    fromlist=['EpisodeLifecycleIdentity']).EpisodeLifecycleIdentity(1,2,3))
            if sequence == 22 and 22 in ingress_ready else None),
        application_for_receipt=lambda _value: None)
    final = NS(publisher_instance_id=55, latest_publication_for_output=latest_for_output,
        publication_for_output=latest_for_output,
        publication_for_source_sequence=by_source_sequence,
        receipt_for_publication_sequence=lambda sequence:
            latest_receipt if sequence == 22 and 22 in ingress_ready else None)
    io = NS(now=lambda:300, final=final, ingress=ingress,
        descriptor={'run_root':str(tmp_path),'run_id':'run'},
        emit=lambda name, facts: events.append((name,facts)), until=until,pause=asyncio.sleep)

    result = asyncio.run(drain_final_publication_before_close(
        io, adapter, deadline_ns=1_000_000_000, maintain_output_until_applied=True))

    assert result is latest_receipt
    joined = next(facts for name,facts in events
        if name == 'POLICY_PUBLICATION_INGRESS_APPLICATION_JOINED_BEFORE_CLOSE')
    assert joined['producer_publication_sequence'] == 22


def test_step_output_drain_retains_exact_application_snapshot_across_later_physics_tick():
    """A later current-status sample must not erase an already joined app proof."""
    from mecanum_nav_rl_interfaces.msg import CommandEnvelope, FinalIssuedCommandReceipt

    def output(stamp_ns):
        return NS(source=CommandEnvelope.SOURCE_POLICY, source_instance_id=44,
            sequence=8, episode_generation=2, reset_epoch=2, runtime_generation=3,
            header=NS(frame_id='base_link', stamp=NS(sec=27, nanosec=stamp_ns)),
            twist=NS(linear=NS(x=.1, y=0., z=0.),
                angular=NS(x=0., y=0., z=0.)))

    receipt = FinalIssuedCommandReceipt()
    receipt.header.frame_id = 'base_link'
    receipt.header.stamp.sec, receipt.header.stamp.nanosec = 27, 80_000_000
    receipt.source = CommandEnvelope.SOURCE_POLICY
    receipt.source_instance_id, receipt.sequence = 44, 8
    receipt.episode_generation, receipt.reset_epoch, receipt.runtime_generation = 2, 2, 3
    receipt.step_index, receipt.transition_id = 8, 'transition-8'
    receipt.final_publisher_instance_id, receipt.final_publish_sequence = 55, 1148
    receipt.final_command.linear.x = .1
    first, inflight = output(70_000_000), output(75_000_000)
    state = NS(applied_receipt_valid=True, local_zero_override=False, fault_flags=0,
        applied_final_publisher_instance_id=55, applied_final_publish_sequence=1148)
    stream_calls = []
    adapter = NS(last_output=first,
        set_stream_enabled=lambda _enabled: None,
        node=NS(_accepted_pub=NS(wait_for_all_acked=lambda _timeout: True)))
    app_calls = []
    def exact_application(_receipt):
        app_calls.append(1)
        if len(app_calls) == 1:
            # An in-flight timer publishes a newer output after this exact
            # native status sample. Subsequent status has advanced a physics
            # iteration, so the current-state validator no longer returns it.
            adapter.last_output = inflight
            return {'state': state, 'received_ns': 121648743306858}
        return None

    async def until(predicate, *, deadline_ns, phase, **_kwargs):
        value = predicate()
        if value is None:
            raise AssertionError(f'exact application proof was lost in {phase}')
        return value

    events = []
    io = NS(now=lambda: 121648743551748,
        final=NS(publisher_instance_id=55,
            latest_publication_for_output=lambda current: receipt
                if (current.header.stamp.sec, current.header.stamp.nanosec)
                    == (27, 70_000_000) else None),
        ingress=NS(policy_application_for_receipt=exact_application),
        emit=lambda name, facts: events.append((name, facts)), until=until)

    result = asyncio.run(drain_final_publication_before_close(
        io, adapter, deadline_ns=121648900000000,
        event_name='STEP_PRE_CLOSE_OUTPUT_DRAINED',
        maintain_output_until_applied=True))

    assert result is receipt
    assert len(app_calls) == 1
    assert events[-1][0] == 'STEP_PRE_CLOSE_OUTPUT_DRAINED'
    assert any(name == 'POLICY_OUTPUT_SELECTED_WITHOUT_FINAL_PUBLICATION'
        for name, _facts in events)


def test_step_close_keeps_zero_stream_when_policy_expires_during_receipt_join():
    from mecanum_nav_rl_interfaces.msg import CommandEnvelope

    value, clock = worker()
    policy = CommandEnvelope()
    policy.source, policy.sequence = policy.SOURCE_POLICY, 7
    stop = CommandEnvelope()
    stop.source, stop.sequence = stop.SOURCE_SAFE_STOP, 12
    history = []
    events = []
    value.emit = lambda name, facts: events.append((name, facts))
    adapter = NS(last_output=policy,
        node=NS(_accepted_pub=NS(wait_for_all_acked=lambda _: True)),
        set_policy_hold=lambda hold: history.append(('hold', hold)),
        set_stream_enabled=lambda enabled: history.append(('stream', enabled)))
    # Final đã defer envelope tại scan cutoff, nên không có receipt cho tick này.
    value.final = NS(publication_for_output=lambda _: None)

    async def pause(seconds):
        await clock.pause(seconds)
        adapter.last_output = stop

    value.pause = pause
    with pytest.raises(TimeoutError, match='latest last Safety-key receipt before close'):
        asyncio.run(drain_final_publication_before_close(
            value, adapter, deadline_ns=clock.ns + 100_000_000,
            maintain_output_until_applied=True))

    assert history == []
    assert not any(name == 'STEP_PRE_CLOSE_SAFETY_SWITCHED_TO_ZERO'
        for name, _ in events)


def test_step_close_checks_cutoff_while_waiting_for_latest_policy_receipt():
    from mecanum_nav_rl_interfaces.msg import CommandEnvelope

    value, clock = worker()
    policy = CommandEnvelope()
    policy.source, policy.sequence = policy.SOURCE_POLICY, 7
    stop = CommandEnvelope()
    stop.source, stop.sequence = stop.SOURCE_SAFE_STOP, 12
    adapter = NS(last_output=policy,
        node=NS(_accepted_pub=NS(wait_for_all_acked=lambda _: True)),
        set_policy_hold=lambda _: None, set_stream_enabled=lambda _: None)
    value.final = NS(publication_for_output=lambda _: None)
    calls = []
    def retry():
        calls.append(clock.ns)
        if len(calls) == 3:
            adapter.last_output = stop
    with pytest.raises(TimeoutError, match='latest last Safety-key receipt before close'):
        asyncio.run(drain_final_publication_before_close(
            value, adapter, deadline_ns=clock.ns + 100_000_000,
            maintain_output_until_applied=True, retry_policy_cutoff=retry))
    assert len(calls) >= 3


def test_step_close_joins_existing_policy_receipt_without_reissuing_stale_command():
    from mecanum_nav_rl_interfaces.msg import CommandEnvelope
    value, clock = worker()
    policy = NS(source=CommandEnvelope.SOURCE_POLICY, source_instance_id=44,
        sequence=7, episode_generation=1, reset_epoch=2, runtime_generation=3,
        header=NS(frame_id='base_link', stamp=NS(sec=1, nanosec=20)),
        twist=NS(linear=NS(x=.1, y=0., z=0.),
            angular=NS(x=0., y=0., z=0.)))
    receipt = NS(source=CommandEnvelope.SOURCE_POLICY, sequence=7,
        final_publish_sequence=20, final_publisher_instance_id=55,
        header=NS(frame_id='base_link', stamp=NS(sec=1, nanosec=20)))
    state = NS(applied_receipt_valid=True, local_zero_override=False, fault_flags=0,
        applied_final_publisher_instance_id=55, applied_final_publish_sequence=20)
    application = {'state':state, 'received_ns':clock.ns+1}
    calls=[]
    async def until(predicate, *, deadline_ns, phase, **_kwargs):
        result=predicate()
        assert result is not None, f'unexpected wait in {phase}'
        return result
    value.now=clock.now
    value.until=until
    value.emit=lambda *_args:None
    value.final=NS(publisher_instance_id=55,
        latest_publication_for_output=lambda _output:receipt)
    value.ingress=NS(policy_application_for_receipt=lambda _receipt:application)
    adapter=NS(last_output=policy,
        node=NS(_accepted_pub=NS(wait_for_all_acked=lambda _timeout:True)),
        set_stream_enabled=lambda _enabled:None,
        set_policy_hold=lambda _hold:None)
    def retry(): calls.append('retry')
    result=asyncio.run(drain_final_publication_before_close(
        value,adapter,deadline_ns=clock.ns+90_000_000,
        maintain_output_until_applied=True,retry_policy_cutoff=retry))
    assert result is receipt
    assert calls == []


def test_step_close_hands_joined_policy_to_callers_normal_safe_stop_path():
    from mecanum_nav_rl_interfaces.msg import CommandEnvelope, FinalIssuedCommandReceipt

    value, clock = worker()
    events = []

    def output(source, sequence):
        return NS(source=source, source_instance_id='safety-session', sequence=sequence,
            episode_generation=2, reset_epoch=3, runtime_generation=4,
            header=NS(frame_id='base_link', stamp=NS(sec=10, nanosec=sequence)),
            twist=NS(linear=NS(x=0.1 if source == CommandEnvelope.SOURCE_POLICY else 0.0,
                y=0.0, z=0.0), angular=NS(x=0.0, y=0.0, z=0.0)))

    policy, stop = output(CommandEnvelope.SOURCE_POLICY, 7), output(
        CommandEnvelope.SOURCE_SAFE_STOP, 12)

    def receipt(source, sequence, final_sequence):
        return NS(source=source, source_instance_id='safety-session', sequence=sequence,
            episode_generation=2, reset_epoch=3, runtime_generation=4,
            final_publisher_instance_id=55, final_publish_sequence=final_sequence,
            header=NS(frame_id='base_link', stamp=NS(sec=10, nanosec=sequence)),
            final_command=NS(linear=NS(x=0.1 if source == FinalIssuedCommandReceipt.SOURCE_POLICY else 0.0,
                y=0.0, z=0.0), angular=NS(x=0.0, y=0.0, z=0.0)))

    policy_receipt = receipt(FinalIssuedCommandReceipt.SOURCE_POLICY, 7, 20)
    stop_receipt = receipt(FinalIssuedCommandReceipt.SOURCE_SAFE_STOP, 12, 21)
    stream_enabled = [True]
    policy_hold = [False]
    safe_stop_application_stream_states = []
    writer_acks = []
    selected_receipt = [policy_receipt]
    adapter = NS(last_output=policy,
        node=NS(_accepted_pub=NS(wait_for_all_acked=lambda _timeout:
            writer_acks.append(True) or True)))

    def set_stream_enabled(enabled):
        stream_enabled[0] = enabled

    adapter.set_stream_enabled = set_stream_enabled
    adapter.set_policy_hold = lambda hold: policy_hold.__setitem__(0, hold)

    def latest_receipt(current):
        if current.source == CommandEnvelope.SOURCE_POLICY:
            return selected_receipt[0]
        return stop_receipt

    def policy_application_for_receipt(_receipt):
        # Model the reset close: POLICY remains selected until its caller
        # inhibits the selector and owns the exact SAFE_STOP application.
        return {'state': NS(applied_receipt_valid=True, local_zero_override=False,
            fault_flags=0, applied_final_publisher_instance_id=55,
            applied_final_publish_sequence=_receipt.final_publish_sequence),
            'received_ns': clock.ns}

    def safe_stop_application_for_receipt(_receipt):
        safe_stop_application_stream_states.append(stream_enabled[0])
        pytest.fail('POLICY drain must hand SAFE_STOP close to its caller')

    value.now = clock.now
    value.final = NS(publisher_instance_id=55,
        latest_publication_for_output=latest_receipt,
        publication_for_output=latest_receipt)
    value.ingress = NS(policy_application_for_receipt=policy_application_for_receipt,
        application_for_receipt=safe_stop_application_for_receipt)
    value.emit = lambda name, facts: events.append((name, facts))

    async def until(predicate, *, deadline_ns, phase, **_kwargs):
        while clock.ns < deadline_ns:
            result = predicate()
            if result is not None:
                return result
            await clock.pause(0.001)
        raise TimeoutError(f'{phase}: deadline expired')

    value.until = until
    result = asyncio.run(drain_final_publication_before_close(
        value, adapter, deadline_ns=clock.ns + 100_000_000,
        event_name='STEP_PRE_CLOSE_OUTPUT_DRAINED',
        maintain_output_until_applied=True,
        receipt_barrier_for_live_policy=True))

    assert result is policy_receipt
    assert stream_enabled == [True]
    assert policy_hold == [True]
    assert safe_stop_application_stream_states == []
    assert adapter.last_output is policy
    assert writer_acks == []
    held = next(facts for name, facts in events
        if name == 'LIVE_POLICY_SELECTOR_HELD_AFTER_APPLICATION')
    assert held['snapshot_receipt_publish_sequence'] == 20
    assert held['policy_hold'] is True
    assert held['safe_stop_stream_maintained'] is True
    joined = next(facts for name, facts in events
        if name == 'LIVE_POLICY_APPLICATION_JOINED_HANDOFF_TO_CALLER')
    assert joined['final_publish_sequence'] == 20
    assert joined['selector_quiesced'] is False
    assert joined['policy_hold'] is True
    assert joined['safe_stop_stream_maintained'] is True
    assert joined['caller_safe_stop_application_required'] is True


def test_step_close_follows_newer_selected_policy_output_after_cutoff():
    from mecanum_nav_rl_interfaces.msg import CommandEnvelope, FinalIssuedCommandReceipt

    value, clock = worker()
    events = []

    def output(stamp_ns):
        return NS(source=CommandEnvelope.SOURCE_POLICY, source_instance_id='safety-session',
            sequence=7, episode_generation=2, reset_epoch=3, runtime_generation=4,
            header=NS(frame_id='base_link', stamp=NS(sec=10, nanosec=stamp_ns)),
            twist=NS(linear=NS(x=.1, y=0., z=0.),
                angular=NS(x=0., y=0., z=0.)))

    selected = [output(10_000_000)]
    newer_output = output(20_000_000)
    newer_receipt = NS(source=FinalIssuedCommandReceipt.SOURCE_POLICY,
        source_instance_id='safety-session', sequence=7,
        episode_generation=2, reset_epoch=3, runtime_generation=4,
        final_publisher_instance_id=55, final_publish_sequence=21,
        header=NS(frame_id='base_link', stamp=NS(sec=10, nanosec=20_000_000)),
        final_command=NS(linear=NS(x=.1, y=0.), angular=NS(z=0.)))
    stream = [True]
    adapter = NS(last_output=selected[0],
        node=NS(_accepted_pub=NS(wait_for_all_acked=lambda _timeout: True)))

    def set_stream_enabled(enabled):
        stream[0] = enabled

    adapter.set_stream_enabled = set_stream_enabled
    adapter.set_policy_hold = lambda _hold: None

    def latest_receipt(current):
        if (current.source == CommandEnvelope.SOURCE_POLICY
                and current.header.stamp.nanosec == 20_000_000):
            return newer_receipt
        return None

    value.now = clock.now
    value.final = NS(publisher_instance_id=55,
        latest_publication_for_output=latest_receipt,
        publication_for_output=latest_receipt)

    def policy_application(receipt):
        return {'state': NS(applied_receipt_valid=True, local_zero_override=False,
            fault_flags=0, applied_final_publisher_instance_id=55,
            applied_final_publish_sequence=receipt.final_publish_sequence),
            'received_ns':clock.ns}

    value.ingress = NS(policy_application_for_receipt=policy_application,
        application_for_receipt=lambda _receipt: None)
    value.emit = lambda name, facts: events.append((name, facts))
    updated = [False]

    async def until(predicate, *, deadline_ns, phase, **_kwargs):
        while clock.ns < deadline_ns:
            result = predicate()
            if result is not None:
                return result
            await clock.pause(.001)
            if not updated[0]:
                adapter.last_output = newer_output
                selected[0] = newer_output
                updated[0] = True
        raise TimeoutError(f'{phase}: deadline expired')

    value.until = until
    result = asyncio.run(drain_final_publication_before_close(
        value, adapter, deadline_ns=clock.ns + 100_000_000,
        event_name='STEP_PRE_CLOSE_OUTPUT_DRAINED',
        maintain_output_until_applied=True,
        receipt_barrier_for_live_policy=True))

    assert result is newer_receipt
    assert stream == [True]
    followed = next(facts for name, facts in events
        if name == 'POLICY_CLOSE_FOLLOWED_LATEST_SELECTED_OUTPUT')
    assert followed['previous_stamp_ns'] == 10_010_000_000
    assert followed['selected_stamp_ns'] == 10_020_000_000


def test_step_close_checks_cutoff_during_writer_ack_fence():
    from mecanum_nav_rl_interfaces.msg import CommandEnvelope
    value, clock = worker()
    policy, stop = CommandEnvelope(), CommandEnvelope()
    policy.source, stop.source = policy.SOURCE_POLICY, stop.SOURCE_SAFE_STOP
    calls = []
    adapter = NS(last_output=policy,
        node=NS(_accepted_pub=NS(wait_for_all_acked=lambda _: calls.append('ack') or True)),
        set_policy_hold=lambda _: None, set_stream_enabled=lambda _: None)
    value.final = NS(publication_for_output=lambda _: None)
    def retry():
        calls.append('retry')
        adapter.last_output = stop
    with pytest.raises(TimeoutError, match='latest last Safety-key receipt before close'):
        asyncio.run(drain_final_publication_before_close(
            value, adapter, deadline_ns=clock.ns + 100_000_000,
            maintain_output_until_applied=True, retry_policy_cutoff=retry))
    assert calls.count('ack') >= 1 and 'retry' in calls


def test_step_close_checks_cutoff_during_frozen_writer_ack_fence():
    from mecanum_nav_rl_interfaces.msg import CommandEnvelope
    value, clock = worker()
    policy, stop = CommandEnvelope(), CommandEnvelope()
    policy.source, policy.sequence = policy.SOURCE_POLICY, 7
    stop.source, stop.sequence = stop.SOURCE_SAFE_STOP, 12
    calls = []
    adapter = NS(last_output=policy,
        node=NS(_accepted_pub=NS(wait_for_all_acked=lambda _: calls.append('ack') or True)),
        set_policy_hold=lambda hold: calls.append(('hold', hold)),
        set_stream_enabled=lambda enabled: calls.append(('stream', enabled)))
    value.final = NS(publication_for_output=lambda _: None)
    def retry():
        calls.append('retry')
        adapter.last_output = stop
    with pytest.raises(TimeoutError, match='latest last Safety-key receipt before close'):
        asyncio.run(drain_final_publication_before_close(
            value, adapter, deadline_ns=clock.ns + 100_000_000,
            maintain_output_until_applied=True, retry_policy_cutoff=retry,
            output_frozen=True))
    assert calls[:3] == [('stream', False), 'ack', 'retry']


def test_reset_path_joins_committed_policy_before_reopening_safe_stop(monkeypatch):
    from mecanum_nav_rl_interfaces.msg import CommandEnvelope
    value, clock = worker()
    events = []
    policy = NS(source=CommandEnvelope.SOURCE_POLICY, sequence=7,
        episode_generation=1, reset_epoch=2, runtime_generation=3)
    adapter = NS(lock=threading.RLock(), last_output=policy, policy_hold=False,
        stream_enabled=True,
        set_policy_hold=lambda hold: (events.append(('hold', hold)),
            setattr(adapter, 'policy_hold', hold)),
        set_stream_enabled=lambda enabled: (events.append(('stream', enabled)),
            setattr(adapter, 'stream_enabled', enabled)))
    value.retry_live_policy_cutoff_if_due = lambda **kwargs: (
        events.append(('retry', kwargs)) or kwargs['last_boundary_ns'])

    async def joined(io, selected_adapter, **kwargs):
        assert selected_adapter is adapter
        assert kwargs['maintain_output_until_applied'] is True
        assert kwargs['receipt_barrier_for_live_policy'] is True
        assert kwargs['deadline_ns'] <= clock.ns + 90_000_000
        kwargs['retry_policy_cutoff']()
        events.append(('joined', kwargs['event_name']))

    monkeypatch.setattr(runner_module, 'drain_final_publication_before_close', joined)
    assert asyncio.run(runner_module.drain_policy_before_safe_stop(
        value, adapter, deadline_ns=clock.ns+1_000_000_000)) is True
    assert [event[0] for event in events] == ['retry', 'joined', 'hold', 'stream']
    assert events[2:] == [('hold', True), ('stream', True)]
    assert events[0][1]['step_index'] == 7
    assert events[0][1]['identity'] == (1, 2, 3)
    assert events[0][1]['resume_quiesced_selector'] is True


def test_reset_path_reuses_exact_applied_policy_issuance_before_safe_stop(monkeypatch):
    from mecanum_nav_rl_interfaces.msg import CommandEnvelope
    from mecanum_nav_rl.core.issued_command_cutoff import ReceiptSource

    identity = (3, 4, 5)
    receipt = NS(source=CommandEnvelope.SOURCE_POLICY, source_instance_id=33,
        sequence=7, step_index=7, final_publisher_instance_id=55,
        final_publish_sequence=20, episode_generation=3, reset_epoch=4,
        runtime_generation=5, transition_id='transition-7')
    view = NS(source=ReceiptSource.POLICY, source_instance_id=33,
        source_sequence=7, final_publisher_instance_id=55,
        final_publish_sequence=20, lifecycle=NS(episode_generation=3,
            reset_epoch=4, runtime_generation=5), transition_id='transition-7')
    state = NS(applied_receipt_valid=True, local_zero_override=False, fault_flags=0,
        applied_final_publisher_instance_id=55, applied_final_publish_sequence=20,
        applied_physics_iteration=90, physics_iteration=90)
    application = {'state':state, 'received_ns':1234}
    ingress = NS(receipts=[view],
        policy_application_for_receipt=lambda candidate:
            application if candidate is receipt else None)
    final = NS(publisher_instance_id=55,
        receipt_for_publication_sequence=lambda sequence:
            receipt if sequence == 20 else None)
    output = NS(source=CommandEnvelope.SOURCE_POLICY, source_instance_id=33,
        sequence=7, episode_generation=3, reset_epoch=4, runtime_generation=5)
    io = NS(final=final, ingress=ingress)

    assert runner_module.applied_policy_receipt_for_output(io, output) == (receipt, application)
    assert runner_module.applied_policy_receipt_for_output(io,
        NS(**{**vars(output), 'runtime_generation':6})) is None

    events, calls = [], []
    adapter = NS(lock=threading.RLock(), last_output=output,
        set_policy_hold=lambda value: calls.append(('hold', value)),
        set_stream_enabled=lambda value: calls.append(('stream', value)))
    io.emit = lambda event, facts: events.append((event, facts))
    io.now = lambda:5678
    async def unexpected_drain(*_args, **_kwargs):
        pytest.fail('an already applied logical issuance must not chase duplicate POLICY refreshes')
    monkeypatch.setattr(runner_module, 'drain_final_publication_before_close', unexpected_drain)

    assert asyncio.run(runner_module.drain_policy_before_safe_stop(
        io, adapter, deadline_ns=10_000)) is True
    assert calls == [('hold', True), ('stream', True)]
    assert events == [('POLICY_ISSUANCE_APPLICATION_JOINED_BEFORE_SAFE_STOP', {
        'source_sequence':7, 'identity':list(identity),
        'transition_id':'transition-7', 'applied_final_publish_sequence':20,
        'applied_physics_iteration':90, 'application_received_ns':1234,
        'new_safe_stop_application_required':True, 'steady_ns':5678})]


def test_reset_path_does_not_drain_when_latest_output_is_already_safe_stop():
    from mecanum_nav_rl_interfaces.msg import CommandEnvelope
    value, clock = worker()
    events = []
    adapter = NS(lock=threading.RLock(),
        last_output=NS(source=CommandEnvelope.SOURCE_SAFE_STOP),
        set_policy_hold=lambda hold: events.append(('hold', hold)),
        set_stream_enabled=lambda enabled: events.append(('stream', enabled)))
    assert asyncio.run(runner_module.drain_policy_before_safe_stop(
        value, adapter, deadline_ns=clock.ns+1_000_000_000)) is False
    assert events == []


@pytest.mark.parametrize('last_source', ['safe_stop', 'policy'])
@pytest.mark.parametrize('stable_policy_output', [False, True])
def test_freeze_step_streams_keeps_policy_receipts_live_until_exact_application_join(
        last_source, stable_policy_output):
    from mecanum_nav_rl_interfaces.msg import CommandEnvelope, LocalTrainingSafetyInput
    value, clock = worker()
    calls, events = [], []
    writer_ack_released = threading.Event()
    source = CommandEnvelope.SOURCE_SAFE_STOP if last_source == 'safe_stop' else CommandEnvelope.SOURCE_POLICY
    source_enum = source
    pre_receipt = NS(source=source_enum, sequence=7, final_publish_sequence=20,
        final_publisher_instance_id=55, final_command=NS(linear=NS(x=0., y=0.),
            angular=NS(z=0.)))
    state = NS(fault_flags=0, applied_final_publish_sequence=20,
        applied_final_publisher_instance_id=55, local_zero_override=False,
        applied_receipt_valid=True, paused=False, applied_physics_iteration=304,
        applied_sim_stamp=NS(sec=3,nanosec=40_000_000))
    def wait_for_all_acked(timeout):
        calls.append(('writer_ack', timeout.nanoseconds))
        if stable_policy_output and last_source == 'policy':
            return writer_ack_released.wait(0.05)
        return True
    adapter = NS(safe_stop_sequence=7, stream_enabled=True, policy_hold=False,
        lock=threading.RLock(),
        last_output=NS(source=source, source_instance_id=44, sequence=7,
        episode_generation=1, reset_epoch=2, runtime_generation=3,
        header=NS(stamp=NS(sec=3,nanosec=40_000_000)),
        twist=NS(linear=NS(x=0., y=0., z=0.), angular=NS(x=0., y=0., z=0.))),
        set_policy_hold=lambda hold: (calls.append(('hold', hold)),
            setattr(adapter, 'policy_hold', hold)),
        set_stream_enabled=lambda enabled: (calls.append(('stream', enabled)),
            setattr(adapter, 'stream_enabled', enabled)),
        tick=lambda: calls.append(('safety_tick', getattr(adapter, 'policy_hold', None))),
        node=NS(_accepted_pub=NS(wait_for_all_acked=wait_for_all_acked)))
    value.safety = NS(local_training=adapter)
    retry_stream_states = []
    def retry_live_policy_cutoff_if_due(**kwargs):
        if kwargs.get('simulate_deferred_publication'):
            retry_stream_states.append(adapter.stream_enabled)
        return kwargs['last_boundary_ns']
    value.retry_live_policy_cutoff_if_due = retry_live_policy_cutoff_if_due
    value.ingress.last_published_sample_sequence = 9
    value.ingress.last_published_admission_state = LocalTrainingSafetyInput.ADMISSION_POLICY_OPEN
    value.ingress.pending_ack = object() if last_source == 'policy' else None
    value.ingress.admission_state = (LocalTrainingSafetyInput.ADMISSION_POLICY_OPEN
        if last_source == 'policy' else LocalTrainingSafetyInput.ADMISSION_INHIBITED)
    value.ingress.admission_publication_enabled = False
    value.ingress.resume_admission_publication = lambda: (
        calls.append(('resume_current_admission',)),
        setattr(value.ingress, 'admission_publication_enabled', True))
    def inhibit(*, zero_only=False):
        calls.append(('inhibit', zero_only))
        value.ingress.last_published_admission_state = (LocalTrainingSafetyInput.ADMISSION_ZERO_ONLY
            if zero_only else LocalTrainingSafetyInput.ADMISSION_INHIBITED)
    value.ingress.inhibit = inhibit
    value.ingress.pause_admission_publication = lambda: calls.append(('pause_admission',))
    watermark = [9]
    value._native_input_watermark = 9
    def read_watermark():
        value._native_input_watermark = watermark[0]
        return watermark[0]
    value.read_native_input_watermark = read_watermark
    stop = NS(SOURCE_SAFE_STOP=CommandEnvelope.SOURCE_SAFE_STOP)
    closing_receipt = NS(source=CommandEnvelope.SOURCE_SAFE_STOP,
        source_instance_id=44, sequence=8, final_publish_sequence=21,
        final_publisher_instance_id=55, final_command=NS(linear=NS(x=0., y=0.),
            angular=NS(z=0.)))
    cutoff_policy_receipt = NS(source=CommandEnvelope.SOURCE_POLICY,
        source_instance_id=44, sequence=7, step_index=7, transition_id='t7',
        final_publish_sequence=22, final_publisher_instance_id=55,
        final_command=NS(linear=NS(x=0., y=0.), angular=NS(z=0.)),
        header=NS(stamp=NS(sec=3, nanosec=50_000_000)))
    cutoff_receipt_queries = [0]
    def latest_publication_for_output(output):
        if output.header.stamp.nanosec == 50_000_000:
            cutoff_receipt_queries[0] += 1
            return None if cutoff_receipt_queries[0] == 1 else cutoff_policy_receipt
        return pre_receipt
    value.final = NS(publisher_instance_id=55,
        last_publication=NS(source=source, source_instance_id=44,
            sequence=7, final_publish_sequence=20),
        latest_publication_for_output=latest_publication_for_output,
        publication_for_output=lambda output: pre_receipt,
        publication_for_source_sequence=lambda *, source, sequence: (
            pre_receipt if sequence == 7 else closing_receipt
            if source == CommandEnvelope.SOURCE_SAFE_STOP and sequence == 8 else None))
    value.ingress.backend_state = state
    value.ingress.application_for_receipt = lambda receipt: (
        {'state':state, 'received_ns':clock.ns}
        if receipt.final_publish_sequence in (20, 21) else None)
    policy_application_ready_ns = [None]
    def policy_application_for_receipt(receipt):
        if last_source == 'policy':
            if receipt.final_publish_sequence == 20:
                assert adapter.stream_enabled is True, (
                    'keep the native watchdog refreshed during exact application wait')
            calls.append(('policy_application', receipt.final_publish_sequence, clock.ns))
            if policy_application_ready_ns[0] is None:
                policy_application_ready_ns[0] = clock.ns + 20_000_000
            if clock.ns < policy_application_ready_ns[0]:
                return None
            if receipt.final_publish_sequence == 20:
                if not stable_policy_output:
                    adapter.last_output.header.stamp = NS(sec=3, nanosec=50_000_000)
                calls.append(('policy_application_ready', 20, clock.ns,
                    stable_policy_output))
                writer_ack_released.set()
                return {'state':state, 'received_ns':clock.ns}
            if receipt.final_publish_sequence == 22:
                state.applied_final_publish_sequence = 22
                state.applied_sim_stamp = NS(sec=3, nanosec=50_000_000)
                calls.append(('policy_application_ready', 22, clock.ns))
                return {'state':state, 'received_ns':clock.ns}
        return ({'state':state, 'received_ns':clock.ns}
            if receipt.final_publish_sequence == 20 else None)
    value.ingress.policy_application_for_receipt = policy_application_for_receipt
    value.ingress.receipt_for_publication_sequence = lambda sequence: NS(
        source=__import__('mecanum_nav_rl.core.issued_command_cutoff',
            fromlist=['ReceiptSource']).ReceiptSource.SAFE_STOP,
        final_publisher_instance_id=55, final_command=(0.0, 0.0, 0.0))
    value.last_safe_stop_publish_sequence = 20
    async def pause(seconds):
        await clock.pause(seconds)
        if (last_source == 'policy'
                and ('inhibit', False) not in calls):
            return
        if value.ingress.last_published_sample_sequence == 9:
            value.ingress.last_published_sample_sequence = 10
            watermark[0] = 10
        adapter.safe_stop_sequence = 8
        adapter.last_output = NS(source=stop.SOURCE_SAFE_STOP, source_instance_id=44, sequence=8)
        value.final.last_publication = NS(source=stop.SOURCE_SAFE_STOP,
            source_instance_id=44, sequence=8, final_publish_sequence=21)
        value.ingress.backend_state.applied_final_publish_sequence = 21
        value.ingress.backend_state.applied_physics_iteration = 305
        value.ingress.backend_state.physics_iteration = 305
        value.ingress.backend_state.applied_sim_stamp = NS(sec=3, nanosec=50_000_000)
        value.ingress.backend_state.header = NS(stamp=NS(sec=3, nanosec=50_000_000))
        value.ingress.backend_state.applied_receipt_valid = True
        value.ingress.backend_state.paused = False
    value.pause = pause
    value.emit = lambda name, record: (calls.append((name, record)), events.append((name, record)))
    value.deadline_ns = clock.ns + 1_000_000_000
    asyncio.run(value.freeze_step_streams(deadline_ns=clock.ns+1_000_000_000))
    assert ('hold', True) in calls
    assert ('stream', True) in calls
    assert ('inhibit', False) in calls
    if last_source == 'policy':
        assert ('stream', False) not in calls
        assert not retry_stream_states
    else:
        assert ('stream', False) not in calls
    if last_source == 'safe_stop':
        assert not any(call[0] == 'writer_ack' for call in calls)
        assert events[0][0] == 'STEP_PRE_CLOSE_ZERO_ALREADY_SAFE_STOP'
        assert events[1][0] == 'INHIBITED_SAFETY_INPUT_DRAINED'
        assert events[1][1]['sample_sequence'] == 10
        assert events[1][1]['native_input_watermark'] == 10
    else:
        names = [name for name, _ in events]
        assert names.index('STEP_PRE_CLOSE_OUTPUT_DRAINED_EXACT_APPLICATION_READY') < names.index(
            'STEP_PRE_CLOSE_OUTPUT_DRAINED')
        policy_ready_index = next(index for index, call in enumerate(calls)
            if call[:2] == ('policy_application_ready', 20))
        assert policy_ready_index < calls.index(('inhibit', False))
        joined = next(facts for name, facts in events
            if name == 'EXACT_POLICY_APPLICATION_JOINED_FOR_CLOSE')
        assert joined['selector_quiesced_for_policy_join'] is False
        assert 'LIVE_POLICY_CLOSE_USES_EXACT_RECEIPT_BARRIER' in names
        assert not any(call[0] == 'writer_ack' for call in calls)
        held = next(facts for name, facts in events
            if name == 'LIVE_POLICY_SELECTOR_HELD_AFTER_APPLICATION')
        assert held['policy_hold'] is True
        assert held['safe_stop_stream_maintained'] is True
        assert names.index('STEP_PRE_CLOSE_OUTPUT_DRAINED') < names.index('INHIBITED_SAFETY_INPUT_DRAINED')
        inhibited = next(facts for name, facts in events if name == 'INHIBITED_SAFETY_INPUT_DRAINED')
        assert inhibited['sample_sequence'] == 10
        assert inhibited['native_input_watermark'] == 10
    names = [name for name, _ in events]
    if last_source == 'policy':
        assert names.index('STEP_PRE_CLOSE_OUTPUT_DRAINED') < names.index('INHIBITED_SAFETY_INPUT_DRAINED')
    else:
        assert 'STEP_PRE_CLOSE_OUTPUT_DRAINED' not in names
        assert names.index('STEP_PRE_CLOSE_ZERO_ALREADY_SAFE_STOP') < names.index(
            'INHIBITED_SAFETY_INPUT_DRAINED')
    assert names.index('INHIBITED_SAFETY_INPUT_DRAINED') < names.index('ADMISSION_STREAM_FROZEN')
    assert names.index('ADMISSION_STREAM_FROZEN') < names.index('STEP_STREAMS_FROZEN')
    assert calls.index(('inhibit', False)) < calls.index(('pause_admission',))
    tick_calls = [index for index, call in enumerate(calls)
                  if call[0] == 'safety_tick']
    assert calls.index(('stream', True)) < tick_calls[-1] < calls.index(('inhibit', False))
    assert calls.index(('inhibit', False)) < calls.index(('pause_admission',))
    if last_source == 'policy':
        assert len(tick_calls) == 1
        assert calls.index(('stream', True)) < tick_calls[0] < calls.index(('inhibit', False))
    else:
        assert calls.index(('stream', True)) < calls.index(('safety_tick', True))
        assert not any(call[0] == 'writer_ack' for call in calls)
    if last_source == 'policy':
        assert calls.index(('resume_current_admission',)) < calls.index(
            ('stream', True))
        assert policy_application_ready_ns[0] is not None
        assert clock.ns >= policy_application_ready_ns[0]
    else:
        assert ('resume_current_admission',) not in calls
    event_names = [name for name, _ in events]
    if last_source == 'policy':
        assert event_names.index('STEP_PRE_CLOSE_OUTPUT_DRAINED_EXACT_APPLICATION_READY') < event_names.index(
            'STEP_PRE_CLOSE_OUTPUT_DRAINED')
        assert event_names.index('STEP_PRE_CLOSE_OUTPUT_DRAINED') < event_names.index(
            'INHIBITED_SAFETY_INPUT_DRAINED')
    else:
        assert event_names.index('STEP_PRE_CLOSE_ZERO_ALREADY_SAFE_STOP') < event_names.index(
            'INHIBITED_SAFETY_INPUT_DRAINED')
    assert adapter.last_output.source == CommandEnvelope.SOURCE_SAFE_STOP
    assert calls.index(('hold', True)) < calls.index(('stream', True))
    assert events[-1][0] == 'STEP_STREAMS_FROZEN'
    assert events[-1][1]['source'] == CommandEnvelope.SOURCE_SAFE_STOP
    assert events[-1][1]['publish_sequence'] == 21


def test_freeze_step_streams_recovers_from_coalesced_exact_safe_stop_receipt():
    import threading
    from mecanum_nav_rl.core.issued_command_cutoff import ReceiptSource
    from mecanum_nav_rl.core.lifecycle_types import EpisodeLifecycleIdentity
    from mecanum_nav_rl_interfaces.msg import CommandEnvelope, LocalTrainingSafetyInput

    value, clock = worker()
    life = EpisodeLifecycleIdentity(1, 1, 1)
    candidate_view = NS(source=ReceiptSource.SAFE_STOP, lifecycle=life,
        final_publisher_instance_id=55, final_publish_sequence=22,
        source_sequence=10, final_command=(0.0, 0.0, 0.0))
    candidate = NS(source=CommandEnvelope.SOURCE_SAFE_STOP, sequence=10,
        final_publish_sequence=22, final_publisher_instance_id=55)
    pre_close_receipt = NS(source=CommandEnvelope.SOURCE_SAFE_STOP, sequence=7,
        final_publish_sequence=20, final_publisher_instance_id=55,
        final_command=NS(linear=NS(x=0., y=0.), angular=NS(z=0.)))
    pre_close_state = NS(fault_flags=0, paused=False, local_zero_override=False,
        applied_receipt_valid=True, applied_final_publisher_instance_id=55,
        applied_final_publish_sequence=20, applied_physics_iteration=304,
        physics_iteration=304, applied_sim_stamp=NS(sec=3, nanosec=40_000_000),
        header=NS(stamp=NS(sec=3, nanosec=40_000_000)))
    state = NS(fault_flags=0, paused=False, local_zero_override=False,
        applied_receipt_valid=True, applied_final_publisher_instance_id=55,
        applied_final_publish_sequence=22, applied_physics_iteration=305,
        physics_iteration=305, applied_sim_stamp=NS(sec=3, nanosec=50_000_000),
        header=NS(stamp=NS(sec=3, nanosec=50_000_000)))
    calls, events, watermark = [], [], [9]
    adapter = NS(safe_stop_sequence=7, lock=threading.RLock(),
        last_output=NS(source=CommandEnvelope.SOURCE_SAFE_STOP, source_instance_id=44, sequence=7,
            header=NS(stamp=NS(sec=3,nanosec=40_000_000))),
        set_policy_hold=lambda hold: calls.append(('hold', hold)),
        set_stream_enabled=lambda enabled: calls.append(('stream', enabled)),
        tick=lambda: calls.append(('immediate_safety_tick',)),
        node=NS(_accepted_pub=NS(wait_for_all_acked=lambda _timeout: True)))
    value.safety = NS(local_training=adapter)
    value.ingress = NS(fault=None, backend_state=state, lifecycle=life,
        last_published_sample_sequence=9,
        last_published_admission_state=LocalTrainingSafetyInput.ADMISSION_POLICY_OPEN,
        receipts=[candidate_view], lock=threading.RLock())
    def inhibit(*, zero_only=False):
        calls.append(('inhibit', zero_only))
        value.ingress.last_published_admission_state = (
            LocalTrainingSafetyInput.ADMISSION_ZERO_ONLY if zero_only
            else LocalTrainingSafetyInput.ADMISSION_INHIBITED)
    value.ingress.inhibit = inhibit
    value.ingress.pause_admission_publication = lambda: calls.append(('pause_admission',))
    value.ingress.application_for_receipt = lambda receipt: (
        {'state':pre_close_state if receipt.final_publish_sequence == 20 else state,
            'received_ns':clock.ns}
        if receipt.final_publish_sequence in (20, candidate.final_publish_sequence) else None)
    value.ingress.receipt_for_publication_sequence = lambda sequence: (
        candidate_view if sequence == candidate.final_publish_sequence else None)
    value.read_native_input_watermark = lambda: watermark[0]
    value._native_input_watermark = 9
    value.final = NS(publisher_instance_id=55, last_publication=None,
        publication_for_output=lambda output: pre_close_receipt,
        publication_for_source_sequence=lambda *, source, sequence: (
            pre_close_receipt if source == CommandEnvelope.SOURCE_SAFE_STOP and sequence == 7
            else candidate if source == CommandEnvelope.SOURCE_SAFE_STOP and sequence == 10
            else None))
    async def pause(seconds):
        await clock.pause(seconds)
        value.ingress.last_published_sample_sequence = 10
        watermark[0] = 10
        adapter.safe_stop_sequence = 8
        adapter.last_output = NS(source=CommandEnvelope.SOURCE_SAFE_STOP,
            source_instance_id=44, sequence=8)
    value.pause = pause
    value.emit = lambda name, fields: events.append((name, fields))

    asyncio.run(value.freeze_step_streams(deadline_ns=clock.ns + 20_000_000))

    frozen = next(fields for name, fields in events if name == 'STEP_STREAMS_FROZEN')
    assert frozen['source'] == CommandEnvelope.SOURCE_SAFE_STOP
    assert frozen['source_sequence'] == 10
    assert frozen['publish_sequence'] == 22
    assert frozen['application_iteration'] == 305


def test_ingress_retains_valid_application_by_exact_safe_stop_receipt_key():
    import threading
    from rclpy.serialization import serialize_message
    from mecanum_nav_rl.core.issued_command_cutoff import IssuedCommandReceiptView, ReceiptSource
    from mecanum_nav_rl.core.lifecycle_types import EpisodeLifecycleIdentity
    from mecanum_nav_rl.runtime_simulation.local_training_coordinator import BackendSessionIdentity
    from mecanum_nav_rl.runtime_simulation.local_training_ingress import LocalTrainingIngress
    from mecanum_nav_rl_interfaces.msg import SafetyLifecycleState, SimulationContactState

    ingress = LocalTrainingIngress.__new__(LocalTrainingIngress)
    identity = EpisodeLifecycleIdentity(1, 2, 3)
    lifecycle = SafetyLifecycleState()
    lifecycle.episode_generation, lifecycle.reset_epoch, lifecycle.runtime_generation = 1, 2, 3
    ingress.lock = threading.RLock()
    ingress.identity = BackendSessionIdentity('session-1', 'a'*64, 'b'*64, 12, 13)
    ingress.final_publisher_id = 55
    ingress.safe_stop_source_id = 66
    ingress.lifecycle = lifecycle
    ingress._last_applied_sequence = 20
    ingress._application_bytes = __import__('collections').OrderedDict()
    ingress._application_received_ns = __import__('collections').OrderedDict()
    ingress._receipt_views = __import__('collections').OrderedDict()
    ingress._unresolved_applications = __import__('collections').OrderedDict()
    ingress.emit = lambda *_args: None
    ingress.now = lambda: 130

    receipt = IssuedCommandReceiptView(1_050_000_000, 55, 21, ReceiptSource.SAFE_STOP,
        66, 8, 0, '', identity, 'session-1', 'a'*64, (0.0, 0.0, 0.0),
        110, 'base_link', True)
    ingress._receipt_views[21] = receipt
    from mecanum_nav_rl_interfaces.msg import FinalIssuedCommandReceipt
    ros_receipt = FinalIssuedCommandReceipt()
    ros_receipt.header.frame_id = 'base_link'
    ros_receipt.header.stamp.sec, ros_receipt.header.stamp.nanosec = 1, 50_000_000
    ros_receipt.episode_generation, ros_receipt.reset_epoch, ros_receipt.runtime_generation = 1, 2, 3
    ros_receipt.source = FinalIssuedCommandReceipt.SOURCE_SAFE_STOP
    ros_receipt.sequence = 8
    ros_receipt.source_instance_id = 66
    ros_receipt.step_index = 0
    ros_receipt.transition_id = ''
    ros_receipt.final_publisher_instance_id = 55
    ros_receipt.final_publish_sequence = 21
    ingress._receipt_bytes = __import__('collections').OrderedDict(
        [(21, serialize_message(ros_receipt))])
    status = SimulationContactState()
    status.session_id, status.config_hash, status.backend_instance_id = 'session-1', 'a'*64, 13
    status.episode_generation, status.reset_epoch, status.runtime_generation = 1, 2, 3
    status.header.frame_id = 'b2_training_arena'
    status.header.stamp.sec, status.header.stamp.nanosec = 1, 60_000_000
    status.status_sequence = 44
    status.physics_iteration = 305
    status.paused = False
    status.fault_flags = 0
    status.local_zero_override = False
    status.applied_receipt_valid = True
    status.applied_final_publisher_instance_id = 55
    status.applied_final_publish_sequence = 21
    status.applied_physics_iteration = 305
    status.applied_sim_stamp.sec, status.applied_sim_stamp.nanosec = 1, 60_000_000

    raw = serialize_message(status)
    ingress._record_application(status, raw, 120)
    proof = ingress.application_for_receipt(receipt)

    assert proof is not None
    assert proof['state'].applied_final_publish_sequence == 21
    assert proof['state'].applied_physics_iteration == 305
    assert proof['received_ns'] == 120
    # Production FinalPublicationView returns a generated ROS message deserialized
    # from retained raw CDR; join its semantic fields to the immutable receipt
    # view without reserializing and comparing potentially variable padding.
    assert ingress.application_for_receipt(ros_receipt) == proof
    ros_receipt.final_publish_sequence = 22
    assert ingress.application_for_receipt(ros_receipt) is None
    ros_receipt.final_publish_sequence = 21
    ros_receipt.final_command.linear.x = 0.1
    assert ingress.application_for_receipt(ros_receipt) is None
    ros_receipt.sequence += 1
    assert ingress.application_for_receipt(ros_receipt) is None
    wrong = IssuedCommandReceiptView(1_050_000_000, 55, 22, ReceiptSource.SAFE_STOP,
        66, 9, 0, '', identity, 'session-1', 'a'*64, (0.0, 0.0, 0.0),
        110, 'base_link', True)
    assert ingress.application_for_receipt(wrong) is None


def test_final_publication_view_selects_retained_receipt_when_latest_advances():
    from collections import OrderedDict
    from rclpy.serialization import serialize_message
    from mecanum_nav_rl.core.issued_command_cutoff import ReceiptSource
    from mecanum_nav_rl.runtime_simulation.b23_runner import FinalPublicationView
    from mecanum_nav_rl_interfaces.msg import FinalIssuedCommandReceipt

    def receipt(*, sequence, publish_sequence):
        value = FinalIssuedCommandReceipt()
        value.final_publisher_instance_id = 55
        value.final_publish_sequence = publish_sequence
        value.source = FinalIssuedCommandReceipt.SOURCE_SAFE_STOP
        value.sequence = sequence
        value.source_instance_id = 44
        return value

    target, latest = receipt(sequence=8, publish_sequence=21), receipt(sequence=9, publish_sequence=22)
    view = FinalPublicationView(55)
    view.ingress = NS(
        receipts=[
            NS(source=ReceiptSource.SAFE_STOP, source_sequence=8,
                final_publisher_instance_id=55, final_publish_sequence=21),
            NS(source=ReceiptSource.SAFE_STOP, source_sequence=9,
                final_publisher_instance_id=55, final_publish_sequence=22),
        ],
        _receipt_bytes=OrderedDict([
            (21, serialize_message(target)),
            (22, serialize_message(latest)),
        ]),
    )

    assert view.last_publication.sequence == 9
    selected = view.publication_for_source_sequence(
        source=FinalIssuedCommandReceipt.SOURCE_SAFE_STOP, sequence=8)
    assert selected.sequence == 8
    assert selected.final_publish_sequence == 21


def test_freeze_step_streams_uses_retained_exact_application_when_latest_status_advances():
    from mecanum_nav_rl_interfaces.msg import CommandEnvelope, LocalTrainingSafetyInput
    value, clock = worker()
    calls, events = [], []
    adapter = NS(safe_stop_sequence=7, lock=threading.RLock(),
        last_output=NS(source=CommandEnvelope.SOURCE_SAFE_STOP, source_instance_id=44, sequence=7,
            header=NS(stamp=NS(sec=3,nanosec=40_000_000))),
        set_policy_hold=lambda hold: calls.append(('hold', hold)),
        set_stream_enabled=lambda enabled: calls.append(('stream', enabled)),
        tick=lambda: calls.append(('immediate_safety_tick',)),
        node=NS(_accepted_pub=NS(wait_for_all_acked=lambda _timeout: True)))
    value.safety = NS(local_training=adapter)
    value.ingress.last_published_sample_sequence = 9
    value.ingress.last_published_admission_state = LocalTrainingSafetyInput.ADMISSION_POLICY_OPEN
    def inhibit(*, zero_only=False):
        calls.append(('inhibit', zero_only))
        value.ingress.last_published_admission_state = (
            LocalTrainingSafetyInput.ADMISSION_ZERO_ONLY if zero_only
            else LocalTrainingSafetyInput.ADMISSION_INHIBITED)
    value.ingress.inhibit = inhibit
    value.ingress.pause_admission_publication = lambda: calls.append(('pause_admission',))
    watermark = [9]
    value._native_input_watermark = 9
    value.read_native_input_watermark = lambda: watermark[0]
    value.ingress.backend_state = NS(fault_flags=0, applied_final_publish_sequence=20,
        applied_final_publisher_instance_id=55, local_zero_override=False,
        applied_receipt_valid=True, paused=False)
    value.ingress.application_for_receipt = lambda receipt: (
        {'state':NS(applied_receipt_valid=True, local_zero_override=False, fault_flags=0,
            applied_final_publisher_instance_id=55,
            applied_final_publish_sequence=receipt.final_publish_sequence,
            applied_physics_iteration=305, physics_iteration=305,
            applied_sim_stamp=NS(sec=3, nanosec=50_000_000),
            header=NS(stamp=NS(sec=3, nanosec=50_000_000))),
         'received_ns':clock.ns}
        if receipt.final_publish_sequence in (20, 21) else None)
    from mecanum_nav_rl.core.issued_command_cutoff import ReceiptSource
    value.ingress.receipt_for_publication_sequence = lambda sequence: NS(
        source=ReceiptSource.SAFE_STOP, final_publisher_instance_id=55,
        final_command=(0.0, 0.0, 0.0)) if sequence == 22 else None
    value.ingress.lifecycle = object()
    stop = NS(SOURCE_SAFE_STOP=CommandEnvelope.SOURCE_SAFE_STOP)
    exact_receipt = NS(source=stop.SOURCE_SAFE_STOP, source_instance_id=44,
        sequence=8, final_publish_sequence=21)
    prior_receipt = NS(source=stop.SOURCE_SAFE_STOP, source_instance_id=44,
        sequence=7, final_publish_sequence=20, final_publisher_instance_id=55,
        final_command=NS(linear=NS(x=0., y=0.), angular=NS(z=0.)))
    later_receipt = NS(source=stop.SOURCE_SAFE_STOP, source_instance_id=44,
        sequence=9, final_publish_sequence=22)
    selected = []
    value.final = NS(publisher_instance_id=55, last_publication=NS(
        source=stop.SOURCE_SAFE_STOP, source_instance_id=44, sequence=7,
        final_publish_sequence=20),
        publication_for_output=lambda output: prior_receipt,
        publication_for_source_sequence=lambda *, source, sequence: (
            selected.append((source, sequence)) or (
                prior_receipt if (source, sequence) == (stop.SOURCE_SAFE_STOP, 7)
                else exact_receipt if (source, sequence) == (stop.SOURCE_SAFE_STOP, 8)
                else None)))
    value.last_safe_stop_publish_sequence = 20

    async def pause(seconds):
        await clock.pause(seconds)
        if value.ingress.last_published_sample_sequence == 9:
            value.ingress.last_published_sample_sequence = 10
            watermark[0] = 10
        adapter.safe_stop_sequence = 8
        adapter.last_output = NS(source=stop.SOURCE_SAFE_STOP, source_instance_id=44, sequence=8)
        # The exact target remains retained, while the latest receipt advances
        # before freeze_step_streams can inspect the view.
        value.final.last_publication = later_receipt
        # The exact target receipt was applied, then a later native status
        # replaced backend_state before the coroutine could inspect it.
        value.ingress.backend_state.applied_final_publish_sequence = 22
        value.ingress.backend_state.applied_receipt_valid = True
        value.ingress.backend_state.applied_physics_iteration = 306
        value.ingress.backend_state.physics_iteration = 306
        value.ingress.backend_state.applied_final_publisher_instance_id = 55
    value.pause = pause
    value.emit = lambda name, record: (calls.append((name, record)), events.append((name, record)))

    asyncio.run(value.freeze_step_streams(deadline_ns=clock.ns + 20_000_000))

    assert events[-1][0] == 'STEP_STREAMS_FROZEN'
    assert events[-1][1]['publish_sequence'] == 21
    assert events[-1][1]['application_iteration'] == 305
    assert (stop.SOURCE_SAFE_STOP, 8) in selected


def test_r02_held_receipt_path_runs_production_safety_tick_before_native_hold_wait():
    import ast
    import inspect
    import textwrap
    from mecanum_nav_rl.runtime_simulation.b23_runner import TrainingWorkerIO

    tree = ast.parse(textwrap.dedent(inspect.getsource(TrainingWorkerIO.policy_step)))
    hook = next(node for node in ast.walk(tree) if isinstance(node, ast.If)
        and isinstance(node.test, ast.Compare)
        and isinstance(node.test.left, ast.Name)
        and node.test.left.id == 'close_after_held_receipt'
        and any(isinstance(op, ast.IsNot) for op in node.test.ops))
    body = hook.body
    def call_index(method, value):
        for index, statement in enumerate(body):
            calls = [node for node in ast.walk(statement) if isinstance(node, ast.Call)]
            if any(isinstance(call.func, ast.Attribute) and call.func.attr == method
                    and call.args and isinstance(call.args[0], ast.Constant)
                    and call.args[0].value is value for call in calls):
                return index
        raise AssertionError(f'{method}({value}) is missing in held-receipt path')
    release_hold = call_index('set_policy_hold', False)
    stream_on = call_index('set_stream_enabled', True)
    immediate_tick = next(index for index, statement in enumerate(body)
        if any(isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
            and node.func.attr == 'tick_policy_after_deferred_scan_cutoff'
            for node in ast.walk(statement)))
    wait_receipt = next(index for index, statement in enumerate(body)
        if any(isinstance(node, ast.Await) and isinstance(node.value, ast.Call)
            and isinstance(node.value.func, ast.Name)
            and node.value.func.id == 'await_r02_held_policy_receipt'
            for node in ast.walk(statement)))
    assert release_hold < immediate_tick < wait_receipt
    assert release_hold < stream_on < immediate_tick


@pytest.mark.parametrize('close_after', ['safe_stop', 'admission_inhibited'])
def test_r02_close_fault_paths_align_receipt_window_before_pending_bind(close_after):
    from builtin_interfaces.msg import Time

    value, clock = worker()
    events = []
    async def freeze_step_streams(*, deadline_ns):
        events.append('fresh_applied_zero')
        return {'zero_receipt_age_ns': 0}
    async def align_policy_window(*, deadline_ns, zero_witness,
            launch_window_ns=(40_000_000, 60_000_000), receipt_window_ns=None,
            force_safe_stop_tick_window_ns=None):
        events.append(('scan_alignment', launch_window_ns))
        assert zero_witness == {'zero_receipt_age_ns': 0}
        return zero_witness
    async def refresh_zero(*, deadline_ns, zero_witness=None):
        events.append('refresh_zero')
        assert zero_witness is None
        return {'zero_receipt_age_ns': 0, 'refreshed': True}
    value.freeze_step_streams = freeze_step_streams
    value.align_policy_step_launch_window = align_policy_window
    value.refresh_zero_before_pending_bind = refresh_zero
    value.safety = NS(local_training=NS(scan_period_ns=100_000_000,
        set_stream_enabled=lambda enabled: events.append(('stream_enabled', enabled))))
    value.ingress.lifecycle = NS(barrier_stamp=Time())
    value.ros_now = lambda: 1_000_000_000

    class BindReached(Exception):
        pass
    class B1:
        def begin_step(self):
            events.append('begin_pending_step')
            raise BindReached

    with pytest.raises(BindReached):
        asyncio.run(value.policy_step(B1(), (0.4, 0.0, 0.0),
            close_after_held_receipt=close_after))
    expected_window = ((50_000_000, 70_000_000) if close_after == 'safe_stop'
        else (70_000_000, 90_000_000))
    assert expected_window[1] <= value.safety.local_training.scan_period_ns
    assert events == ['fresh_applied_zero', ('scan_alignment', expected_window), 'refresh_zero',
        ('stream_enabled', False), 'begin_pending_step']

    # Ordinary POLICY aligns to the observed post-reset cadence: the exact
    # receipt may be selected at 50-99 ms to cutoff, while its application
    # status must still join inside the 50-90 ms bind window.
    events.clear()
    class AlignmentReached(Exception):
        pass
    async def observe_alignment(*, deadline_ns, zero_witness,
            launch_window_ns=(50_000_000, 90_000_000), receipt_window_ns=None,
            force_alignment=False, max_native_age_ns=100_000_000,
            force_safe_stop_tick_window_ns=None):
        events.append('scan_alignment')
        assert launch_window_ns == (50_000_000, 90_000_000)
        assert receipt_window_ns == (50_000_000, 99_000_000)
        assert force_alignment and max_native_age_ns == 100_000_000
        raise AlignmentReached
    value.align_policy_step_launch_window = observe_alignment
    with pytest.raises(AlignmentReached):
        asyncio.run(value.policy_step(B1(), (0.4, 0.0, 0.0)))
    assert events == ['fresh_applied_zero', 'scan_alignment']


def test_r02_late_receipt_path_runs_immediate_production_safety_tick_before_hold_wait():
    import ast
    import inspect
    import textwrap
    from mecanum_nav_rl.runtime_simulation.b23_runner import TrainingWorkerIO

    tree = ast.parse(textwrap.dedent(inspect.getsource(TrainingWorkerIO.policy_step)))
    close_branch = next(node for node in ast.walk(tree)
        if isinstance(node, ast.If)
        and ast.unparse(node.test) == 'close_after_held_receipt is not None')
    statements = close_branch.body
    tick_line = next(node.lineno for node in ast.walk(close_branch)
        if isinstance(node, ast.Await) and isinstance(node.value, ast.Call)
        and isinstance(node.value.func, ast.Attribute)
        and node.value.func.attr == 'tick_policy_after_deferred_scan_cutoff')
    held_wait_line = next(node.lineno for node in ast.walk(close_branch)
        if isinstance(node, ast.Await) and isinstance(node.value, ast.Call)
        and isinstance(node.value.func, ast.Name)
        and node.value.func.id == 'await_r02_held_policy_receipt')
    assert tick_line < held_wait_line, 'R02 must tick the production selector before waiting on the native hold'
    assert any(isinstance(node, ast.Assign)
        and any(isinstance(target, ast.Name) and target.id == 'policy_receipt'
            for target in node.targets)
        and isinstance(node.value, ast.Await)
        and isinstance(node.value.value, ast.Call)
        and isinstance(node.value.value.func, ast.Attribute)
        and node.value.value.func.attr == 'tick_policy_after_deferred_scan_cutoff'
        for node in statements)


def test_r02d_inhibits_before_waiting_for_native_hold_marker():
    import ast
    import inspect
    import textwrap
    from mecanum_nav_rl.runtime_simulation.b23_runner import TrainingWorkerIO

    tree=ast.parse(textwrap.dedent(inspect.getsource(TrainingWorkerIO.policy_step)))
    close_branch=next(node for node in ast.walk(tree)
        if isinstance(node,ast.If) and ast.unparse(node.test)=='close_after_held_receipt is not None')
    inhibit_line=next(node.lineno for node in ast.walk(close_branch)
        if isinstance(node,ast.Call) and isinstance(node.func,ast.Attribute)
        and node.func.attr=='inhibit' and isinstance(node.func.value,ast.Attribute)
        and node.func.value.attr=='ingress')
    held_wait_line=next(node.lineno for node in ast.walk(close_branch)
        if isinstance(node,ast.Await) and isinstance(node.value,ast.Call)
        and isinstance(node.value.func,ast.Name)
        and node.value.func.id=='await_r02_held_policy_receipt')
    assert inhibit_line < held_wait_line, (
        'R02d must close admission before worker-side native marker parsing consumes watchdog time')


@pytest.mark.parametrize('timing', ['ready','near_scan_cutoff','late_commit','late_publish','r09b_callback',
    'r09b_before_bind','candidate_after_admission','pending_cutoff_dedup',
    'nominal_issued_cutoff','prebind_elapsed_deadline',
    'admission_refresh_after_issue','r02e_first_slot','r02g_close_path'])
def test_policy_step_orders_ack_sample_issue_safety_application_and_commit(timing, monkeypatch):
    import sys
    from builtin_interfaces.msg import Time
    from mecanum_nav_rl_interfaces.msg import CommandEnvelope, LocalTrainingSafetyInput, SafetyLifecycleState
    from mecanum_nav_rl_interfaces.srv import LocalTrainingBackendControl as Control
    from mecanum_nav_rl.runtime_simulation.local_training_coordinator import BackendControlAck, B1SnapshotPending
    from rclpy.serialization import serialize_message
    value, clock = worker()
    def no_live_deferral(**kwargs):
        assert kwargs['identity'] == (1, 2, 3)
        return None
    value._final_policy_deferral_for = no_live_deferral
    if timing == 'r02e_first_slot':
        value.fault_hooks = ('pre_bind_admission_sample',)
    elif timing == 'r02g_close_path':
        value.fault_hooks = ('closing_paths_after_policy_nonzero',)
    clock.ns += 20_000_000
    value.deadline_ns = clock.ns + 3_000_000_000
    ros = lambda: clock.ns
    value.ros_now = ros
    value.document = {'training': {'local_training': {'max_vx_mps': .25, 'max_vy_mps': .2, 'max_wz_radps': .8}}}
    value.policy_source_id = 33
    history = []
    actual_output_drain = runner_module.drain_final_publication_before_close
    output_drain_calls = []
    async def drain_latest_zero(io, selected_adapter, *, deadline_ns,
                                event_name, **_kwargs):
        if not output_drain_calls:
            output_drain_calls.append(event_name)
            return await actual_output_drain(io, selected_adapter,
                deadline_ns=deadline_ns, event_name=event_name, **_kwargs)
        assert io is value and selected_adapter is adapter
        assert deadline_ns > clock.ns
        history.append(('final_zero_writer_fence', event_name))
        history.append(('STEP_PRE_CLOSE_OUTPUT_DRAINED', {'event_name': event_name}))
        return {'receipt': 'exact latest SAFE_STOP'}
    if timing == 'r09b_before_bind':
        monkeypatch.setattr(runner_module, 'drain_final_publication_before_close', drain_latest_zero)
        def direct_zero_ingress(_rows, *, publisher_id, source_sequence):
            assert publisher_id == 55 and source_sequence == 2
            return {'native_receive_ns':clock.ns, 'source_sequence':2,
                'final_publish_sequence':3,
                'native_ingress':{'fields':{'stamp_ns':'1200000000'}}}
        monkeypatch.setattr(runner_module, 'r08_native_safe_stop_ingress_for_output',
            direct_zero_ingress)
    prebind_refresh_times = []
    async def aligned_window(*, deadline_ns, zero_witness, launch_window_ns,
            receipt_window_ns=None, force_alignment=False, max_native_age_ns=100_000_000,
            force_safe_stop_tick_window_ns=None):
        history.append(('scan_alignment', deadline_ns))
        expected_launch_window = ((70_000_000, 90_000_000)
            if timing in ('r09b_callback', 'r09b_before_bind', 'r02e_first_slot', 'r02g_close_path')
            else (50_000_000, 90_000_000))
        assert launch_window_ns == expected_launch_window
        expected_receipt_window = ((80_000_000, 99_000_000)
            if timing in ('r09b_callback', 'r09b_before_bind', 'r02e_first_slot', 'r02g_close_path')
            else (50_000_000, 99_000_000))
        assert receipt_window_ns == expected_receipt_window
        if force_alignment:
            assert max_native_age_ns == 100_000_000
        if timing == 'near_scan_cutoff':
            clock.ns = 1_070_000_000
        if timing == 'prebind_elapsed_deadline':
            await clock.pause(.300 if force_alignment else .150)
        if force_alignment:
            prebind_refresh_times.append(clock.ns)
            history.append(('prebind_fresh_aligned_zero', deadline_ns))
            return {'receipt':'newly applied zero'}
        return zero_witness
    # This test isolates transaction ordering; launch-window cadence is
    # covered by test_policy_step_waits_for_applied_zero_after_cutoff... .
    value.align_policy_step_launch_window = aligned_window
    async def refreshed_zero(*, deadline_ns, zero_witness=None):
        history.append(('prebind_zero_refresh', deadline_ns))
        assert zero_witness is None
        if timing == 'prebind_elapsed_deadline':
            await clock.pause(.150)
        prebind_refresh_times.append(clock.ns)
        return {'receipt':'newly applied zero'}
    value.refresh_zero_before_pending_bind = refreshed_zero
    life = SafetyLifecycleState(); life.barrier_stamp = Time(nanosec=900_000_000)
    life.episode_generation, life.reset_epoch, life.runtime_generation = 1, 2, 3
    value.ingress.backend_state = NS(fault_flags=0, applied_final_publish_sequence=2,
        applied_final_publisher_instance_id=55, applied_receipt_valid=False,
        local_zero_override=False, paused=False,
        applied_physics_iteration=0, physics_iteration=0,
        applied_sim_stamp=NS(sec=0, nanosec=0), header=NS(stamp=NS(sec=0, nanosec=0)))
    def set_stream_enabled(enabled):
        history.append(('stream', enabled))
        if enabled and bind_times and adapter.policy_hold:
            # Model the real Safety timer running between stream enable and
            # hold release: it emits a SAFE_STOP after OP_BIND_PENDING_STEP,
            # which revokes the pending native admission token.
            history.append(('safe_stop_race_after_pending_bind', clock.ns))
        if enabled and timing == 'r09b_callback' and adapter.command is not None:
            value.ingress.backend_state.applied_final_publish_sequence = 4
            value.ingress.backend_state.applied_receipt_valid = True
            value.ingress.backend_received_ns = clock.ns
    def safety_tick():
        if timing == 'ready':
            assert sys.getswitchinterval() == 0.001
        history.append(('safety_tick', clock.ns))
        if timing == 'near_scan_cutoff' and adapter.command is not None:
            if adapter._last_deferred_scan_cutoff_ns is None:
                adapter._last_deferred_scan_cutoff_ns = 1_100_000_000
            else:
                adapter.last_tick_ros_ns = clock.ns
                # Model the production selector accepting the held candidate
                # at the first post-cutoff tick and the publisher receipt
                # becoming observable at that tick.
                value.final.publication_for_source_sequence(
                    source=FinalIssuedCommandReceipt.SOURCE_POLICY, sequence=1)
    adapter = NS(safe_stop_sequence=1, policy_hold=True,
        last_output=NS(source=CommandEnvelope.SOURCE_SAFE_STOP, source_instance_id=44, sequence=1,
            header=NS(stamp=NS(sec=0,nanosec=0)), twist=NS(linear=NS(x=0.,y=0.,z=0.),
                angular=NS(x=0.,y=0.,z=0.)), episode_generation=1, reset_epoch=2,
            runtime_generation=3),
        command=None, noisy=None, set_stream_enabled=set_stream_enabled,
        tick=safety_tick,
        node=NS(_accepted_pub=NS(wait_for_all_acked=lambda _timeout: True),
            get_clock=lambda: NS(now=lambda: NS(nanoseconds=value.ros_now()))),
        set_policy_hold=lambda state: (setattr(adapter, 'policy_hold', state), history.append(('hold', state))),
        scan_period_ns=(1_000_000_000 if timing == 'prebind_elapsed_deadline'
            else 100_000_000), physics_step_ns=10_000_000,
        last_tick_ros_ns=1_000_000_000,
        _last_deferred_scan_cutoff_ns=None,
        lock=threading.RLock())
    value.safety = NS(local_training=adapter)
    from mecanum_nav_rl_interfaces.msg import FinalIssuedCommandReceipt
    prior_safe_stop_receipt = FinalIssuedCommandReceipt()
    prior_safe_stop_receipt.final_publisher_instance_id=55
    prior_safe_stop_receipt.final_publish_sequence=2
    prior_safe_stop_receipt.source=FinalIssuedCommandReceipt.SOURCE_SAFE_STOP
    prior_safe_stop_receipt.sequence=1
    prior_safe_stop_receipt.source_instance_id=44
    zero_policy_receipt = FinalIssuedCommandReceipt()
    zero_policy_receipt.final_publisher_instance_id=55
    zero_policy_receipt.final_publish_sequence=4
    zero_policy_receipt.source=FinalIssuedCommandReceipt.SOURCE_POLICY
    zero_policy_receipt.sequence=1
    zero_policy_receipt.final_publisher_instance_id=55
    zero_policy_receipt.source_instance_id=33
    zero_policy_receipt.episode_generation=1
    zero_policy_receipt.reset_epoch=2
    zero_policy_receipt.runtime_generation=3
    safe_stop_receipt = FinalIssuedCommandReceipt()
    safe_stop_receipt.final_publisher_instance_id=55
    safe_stop_receipt.final_publish_sequence=3
    safe_stop_receipt.source=FinalIssuedCommandReceipt.SOURCE_SAFE_STOP
    safe_stop_receipt.sequence=2
    policy_receipt_observed_ns = []
    def publication_for_source_sequence(*, source, sequence):
        if (source, sequence) == (FinalIssuedCommandReceipt.SOURCE_SAFE_STOP, 1):
            return prior_safe_stop_receipt
        if (source, sequence) == (FinalIssuedCommandReceipt.SOURCE_POLICY, 1):
            policy_receipt_observed_ns.append(clock.ns)
            return zero_policy_receipt
        if (source, sequence) == (FinalIssuedCommandReceipt.SOURCE_SAFE_STOP, 2):
            return safe_stop_receipt
        return None
    value.final = NS(publisher_instance_id=55, last_publication=NS(source=CommandEnvelope.SOURCE_SAFE_STOP,
        source_instance_id=44, sequence=1, final_publish_sequence=2),
        publication_for_output=lambda output: prior_safe_stop_receipt,
        publication_for_source_sequence=publication_for_source_sequence)
    value.ingress.lifecycle = life
    value.ingress.last_published_sample_sequence = 1
    value.ingress.last_published_admission_state = LocalTrainingSafetyInput.ADMISSION_POLICY_OPEN
    def inhibit(*, zero_only=False):
        value.ingress.last_published_admission_state = (LocalTrainingSafetyInput.ADMISSION_ZERO_ONLY
            if zero_only else LocalTrainingSafetyInput.ADMISSION_INHIBITED)
        history.append(('admission_inhibit', zero_only))
    value.ingress.inhibit = inhibit
    value.ingress.pause_admission_publication = lambda: history.append(('freeze_admission',))
    value.ingress.scans = {}
    value.ingress.profile = {'safety_period_ms':20, 'final_command_timeout_ms':100,
        'scan_max_age_ms':500}
    native_watermark = [1]
    value._native_input_watermark = 1
    def read_watermark():
        value._native_input_watermark = native_watermark[0]
        return native_watermark[0]
    value.read_native_input_watermark = read_watermark
    def emit(event, facts):
        history.append((event, facts))
        if event == 'POLICY_STEP_COMPLETE' and timing == 'late_publish':
            clock.ns = b1_begin_times[0] + 2_000_000_001
    value.emit = emit
    bind_times = []
    bind_deadlines = []
    async def transact(operation, **fields):
        bind_times.append(clock.ns)
        bind_deadlines.append(fields.get('deadline_ns'))
        history.append(('bind', operation))
        req, res = Control.Request(), Control.Response()
        req.operation = operation; req.pending_step_index = fields['pending_step_index']
        req.action_barrier_stamp = fields['action_barrier_stamp']
        res.pending_admission_token = [7]*16
        if (timing in ('ready','near_scan_cutoff','late_commit','late_publish',
                'candidate_after_admission','pending_cutoff_dedup','nominal_issued_cutoff',
                'prebind_elapsed_deadline','admission_refresh_after_issue','r02e_first_slot')
                and operation == Control.Request.OP_BIND_PENDING_STEP):
            clock.ns += 1_000_000  # Real bind ACK cannot precede its action barrier.
        return BackendControlAck(serialize_message(req), serialize_message(res), clock.ns)
    value.control = NS(transact=transact)
    armed = []
    def arm(ack, *, publish_admission=True, freeze_after_first=False):
        if timing == 'ready':
            assert sys.getswitchinterval() == 0.001
        assert freeze_after_first is publish_admission
        history.append(('arm', ack.observed_steady_ns, publish_admission)); armed.append(ack)
        if timing == 'r09b_before_bind':
            value.ingress.last_published_sample_sequence = 2
            value.ingress.last_published_admission_state = LocalTrainingSafetyInput.ADMISSION_POLICY_OPEN
    value.ingress.arm_pending = arm
    admission_resumed = [False]
    def resume_admission_publication(**kwargs):
        admission_resumed[0] = True
        history.append(('admission_resume', clock.ns,
            value.ingress.last_published_sample_sequence, kwargs))
    value.ingress.resume_admission_publication = resume_admission_publication
    admission_delivery_phase = [0]
    def publish(envelope):
        history.append(('publish', envelope)); adapter.command = envelope
    value.policy_publisher = NS(publish=publish)
    async def pause(seconds):
        await clock.pause(seconds)
        if timing == 'pending_cutoff_dedup':
            history.append(('yield', seconds))
        if not (timing == 'near_scan_cutoff'
                and adapter._last_deferred_scan_cutoff_ns is not None):
            adapter.last_tick_ros_ns = clock.ns
        if armed:
            value.ingress.last_published_sample_sequence = 3
            value.ingress.last_published_admission_state = LocalTrainingSafetyInput.ADMISSION_POLICY_OPEN
            value.ingress.frozen_policy_admission_sequence = 3
            native_watermark[0] = 3
            if admission_delivery_phase[0] == 0:
                admission_delivery_phase[0] = 1
                history.append(('post_ack_admission_published', clock.ns))
            else:
                adapter.noisy = NS(admission_state=LocalTrainingSafetyInput.ADMISSION_POLICY_OPEN,
                    admission_token=[7]*16, sample_sequence=3)
                history.append(('post_ack_admission_sample_ready', clock.ns))
        else:
            value.ingress.last_published_sample_sequence = 2
            value.ingress.last_published_admission_state = LocalTrainingSafetyInput.ADMISSION_INHIBITED
            native_watermark[0] = 2
            adapter.safe_stop_sequence = 2
            adapter.last_output = NS(source=CommandEnvelope.SOURCE_SAFE_STOP,
                source_instance_id=44, sequence=2, twist=NS(linear=NS(x=0.,y=0.,z=0.),
                    angular=NS(x=0.,y=0.,z=0.)), episode_generation=1, reset_epoch=2,
                runtime_generation=3)
            value.final.last_publication = NS(source=CommandEnvelope.SOURCE_SAFE_STOP,
                source_instance_id=44, sequence=2, final_publish_sequence=3)
            value.ingress.backend_state.applied_final_publish_sequence = 3
            value.ingress.backend_state.applied_receipt_valid = True
            value.ingress.backend_state.applied_physics_iteration = 12
            value.ingress.backend_state.physics_iteration = 12
            value.ingress.backend_state.applied_sim_stamp = NS(sec=1, nanosec=200_000_000)
            value.ingress.backend_state.header.stamp = NS(sec=1, nanosec=200_000_000)
        if adapter.command and timing != 'pending_cutoff_dedup':
            value.ingress.scans[clock.ns] = True
    value.pause = pause
    value.ingress.application_for_receipt = lambda receipt: (
        {'state':NS(applied_receipt_valid=True, local_zero_override=False, fault_flags=0,
                paused=False, applied_final_publisher_instance_id=55,
                applied_final_publish_sequence=2, applied_physics_iteration=11,
                physics_iteration=11, applied_sim_stamp=NS(sec=1, nanosec=100_000_000),
                header=NS(stamp=NS(sec=1, nanosec=100_000_000))),
         'received_ns':clock.ns} if receipt.final_publish_sequence == 2 else
        {'state':value.ingress.backend_state, 'received_ns':clock.ns}
        if (receipt.final_publish_sequence == 3
            and value.ingress.backend_state.applied_final_publish_sequence == 3
            and value.ingress.backend_state.applied_receipt_valid) else None)
    from mecanum_nav_rl.core.issued_command_cutoff import ReceiptSource
    from mecanum_nav_rl.runtime_simulation.local_training_ingress import lifecycle_identity
    value.ingress.receipt_for_publication_sequence = lambda sequence: NS(
        source=ReceiptSource.SAFE_STOP, final_publish_sequence=sequence,
        final_publisher_instance_id=55, source_sequence=2,
        publish_stamp_ns=1_200_000_000, final_command=(0.,0.,0.),
        lifecycle=lifecycle_identity(life)) if sequence == 3 else None
    if timing == 'r09b_before_bind':
        async def exact_zero_application(receipt, *, deadline_ns,
                close_stream=True, prebind_in_flight=False):
            assert receipt.final_publish_sequence == 3
            assert close_stream is False and prebind_in_flight is True
            history.append(('r09b_exact_application_join', clock.ns))
            return {'receipt':receipt, 'state':value.ingress.backend_state,
                'received_ns':clock.ns, 'native_receive_ns':clock.ns,
                'native_age_ns':0}
        value.await_exact_r08_zero_application = exact_zero_application
        value.reuse_exact_zero_before_pending_bind = lambda **kwargs: kwargs['zero_witness']
    pending = NS(step_index=1, transition_id='actual-b1-token')
    b1_begin_times = []
    commit_calls = []
    issue_times = []
    nominal_cutoff = None
    def record(envelope, *, action_barrier_ns):
        nonlocal minimum_cutoff, nominal_cutoff
        issue_times.append(clock.ns)
        history.append(('issued', envelope.sequence))
        assert any(row[0] == 'publish' and row[1] is envelope for row in history)
        assert action_barrier_ns <= envelope.header.stamp.sec*10**9+envelope.header.stamp.nanosec
        issued_stamp = envelope.header.stamp.sec*10**9+envelope.header.stamp.nanosec
        minimum_cutoff = issued_stamp + (1 if timing == 'nominal_issued_cutoff' else 100_000_000)
        if timing == 'nominal_issued_cutoff':
            nominal_cutoff = issued_stamp + 90_000_000
            value.ingress.scans[nominal_cutoff] = True
        if timing == 'pending_cutoff_dedup':
            value.ingress.scans[minimum_cutoff] = True
            value.ingress.scans[minimum_cutoff + 2_000_000] = True
            value.ingress.scans[minimum_cutoff + 4_000_000] = True
            clock.ns = minimum_cutoff + 4_000_000
    transition = object()
    minimum_cutoff = None
    commit_attempts = {}
    def commit(cutoff):
        commit_calls.append(cutoff)
        if timing in ('admission_refresh_after_issue','r02e_first_slot','r02g_close_path'):
            history.append(('commit_attempt', cutoff, admission_resumed[0]))
            if not admission_resumed[0]:
                raise B1SnapshotPending('fresh admission stream has not resumed')
        if timing == 'nominal_issued_cutoff':
            if cutoff == nominal_cutoff:
                return transition
            raise B1SnapshotPending('waiting for the exact nominal-period sample cutoff')
        if timing == 'pending_cutoff_dedup':
            commit_attempts[cutoff] = commit_attempts.get(cutoff, 0) + 1
            if cutoff == max(value.ingress.scans):
                raise B1SnapshotPending('newest cutoff awaits its adjacent receipt')
            if cutoff == min(value.ingress.scans):
                raise B1SnapshotPending('old cutoff is retained only as stale fallback')
            if commit_attempts[cutoff] < 3:
                raise B1SnapshotPending('application facts pending for this cutoff')
            return transition
        if minimum_cutoff is None:
            raise B1SnapshotPending('application not received yet')
        if cutoff == minimum_cutoff:
            raise B1SnapshotPending('receipt boundary at cutoff is not applied')
        if timing == 'late_commit': clock.ns = b1_begin_times[0] + 2_000_000_001
        return transition
    def begin_step():
        history.append(('b1_begin_step',))
        b1_begin_times.append(clock.ns)
        return pending
    b1 = NS(begin_step=begin_step, record_issuance=record, commit_step=commit)
    callback_calls=[]
    async def after_policy_applied(receipt, state, deadline_ns, applied_received_ns):
        history.append(('r09b_fixture_after_exact_zero_application',
            receipt.final_publish_sequence, state.applied_final_publish_sequence,
            applied_received_ns))
        callback_calls.append((receipt,state,deadline_ns,applied_received_ns))
    before_issue_calls=[]
    async def before_pending_bind(deadline_ns, token, barrier_ns, zero_witness):
        callback_started_ns = clock.ns
        assert ('stream', True) in history
        await value.pause(.120)
        assert clock.ns - callback_started_ns >= 120_000_000
        assert adapter.last_output.source == CommandEnvelope.SOURCE_SAFE_STOP
        assert value.final.last_publication.source == CommandEnvelope.SOURCE_SAFE_STOP
        history.append(('r09b_fixture_before_pending_bind', token.step_index,
            token.transition_id, barrier_ns, deadline_ns,
            zero_witness['receipt'].final_publish_sequence,
            zero_witness['state'].applied_final_publish_sequence, clock.ns))
        before_issue_calls.append((deadline_ns, token, barrier_ns, zero_witness,
            callback_started_ns, clock.ns))
    async def wait_r09b_clear_zero(*, deadline_ns):
        history.append(('r09b_clear_scan_zero_applied', deadline_ns))
    if timing == 'r09b_before_bind':
        value.wait_r09b_restored_scan_zero_before_bind = wait_r09b_clear_zero
        value.resume_r09b_fixture_inhibited_admission = lambda: history.append(('r09b_inhibited_refresh',))
        async def freeze_fixture_admission(*, deadline_ns):
            history.append(('r09b_inhibited_drain', deadline_ns))
        value.freeze_admission = freeze_fixture_admission
    async def align_r09b_application_cutoff(b1_adapter, *, policy_receipt,
            minimum_cutoff_ns, deadline_ns):
        history.append(('r09b_application_cutoff_aligned',
            policy_receipt.final_publish_sequence, minimum_cutoff_ns, deadline_ns))
    value.align_r09b_application_cutoff = align_r09b_application_cutoff
    if timing in ('ready','near_scan_cutoff','r09b_callback','r09b_before_bind',
            'candidate_after_admission','nominal_issued_cutoff',
            'prebind_elapsed_deadline','admission_refresh_after_issue',
            'r02e_first_slot','r02g_close_path'):
        kwargs = ({'after_policy_applied':after_policy_applied}
            if timing=='r09b_callback' else
            {'before_pending_bind':before_pending_bind}
            if timing=='r09b_before_bind' else {})
        action = (0.,0.,0.) if timing in ('r09b_callback','r09b_before_bind') else (0.,.4,0.)
        assert asyncio.run(value.policy_step(b1, action, **kwargs)) is transition
    else:
        if timing == 'pending_cutoff_dedup':
            assert asyncio.run(value.policy_step(b1, (0., .4, 0.))) is transition
        else:
            with pytest.raises(TimeoutError, match='step deadline'):
                asyncio.run(value.policy_step(b1, (0., .4, 0.)))
    tags = [row[0] for row in history]
    if timing == 'pending_cutoff_dedup':
        pending_events = [facts for row in history
            if isinstance(row, tuple) and len(row) == 2
            for name, facts in (row,) if name == 'POLICY_CUTOFF_PENDING']
        emitted = [(facts['cutoff_ns'], facts['reason']) for facts in pending_events]
        assert len(emitted) >= 2, f'expected multiple pending cutoffs: {history!r}'
        assert len(emitted) == len(set(emitted)), f'pending cutoff evidence was duplicated: {history!r}'
        ordered_cutoffs = sorted(value.ingress.scans, reverse=True)
        assert commit_calls[:4] == [ordered_cutoffs[0], ordered_cutoffs[1],
            ordered_cutoffs[0], ordered_cutoffs[1]], (
            f'policy step must retry the recent pending cutoff before rotating history: {commit_calls!r}')
        assert ('yield', .002) in history, (
            f'pending B1 cutoff work did not yield to the Safety executor: {history!r}')
        repeated_cutoffs = {cutoff for cutoff in commit_calls
            if commit_calls.count(cutoff) > 1}
        assert len(repeated_cutoffs) >= 2, (
            f'fixture must retry multiple distinct cutoffs: {commit_calls!r}')
    if timing == 'nominal_issued_cutoff':
        assert commit_calls == [nominal_cutoff], (
            f'production runner skipped the actual post-issuance cutoff within the nominal 100 ms period: {commit_calls!r}')
    if timing in ('admission_refresh_after_issue','r02e_first_slot','r02g_close_path'):
        assert admission_resumed[0], f'normal POLICY step did not resume fresh admissions: {history!r}'
        resume_index = tags.index('admission_resume')
        issued_index = tags.index('issued')
        immediate_tick_index = next(i for i, row in enumerate(history)
            if i > issued_index and row[0] == 'safety_tick')
        first_commit_index = tags.index('commit_attempt')
        assert immediate_tick_index < resume_index < first_commit_index, (
            f'admission refresh must resume only after the exact POLICY receipt and before cutoff selection: {history!r}')
    if timing == 'prebind_elapsed_deadline':
        assert bind_deadlines == [b1_begin_times[0] + 2_000_000_000], (
            f'B1 step deadline must start at the actual B1 slot, after pre-bind safety preparation; '
            f'begin={b1_begin_times!r}, bind_deadline={bind_deadlines!r}')
    assert tags.index('hold') < tags.index('bind') < tags.index('arm') < tags.index('publish') < tags.index('issued')
    assert ('hold', True) in history
    assert ('stream', True) in history
    stream_off_indices = [i for i, row in enumerate(history) if row == ('stream', False)]
    stream_off_initial = stream_off_indices[0]
    drain_index = tags.index('STEP_PRE_CLOSE_OUTPUT_DRAINED') if 'STEP_PRE_CLOSE_OUTPUT_DRAINED' in tags else -1
    bind = next(i for i, row in enumerate(history) if row[0] == 'bind')
    issued = next(i for i, row in enumerate(history) if row[0] == 'issued')
    stream_on_after_issue = next(i for i, row in enumerate(history)
        if i > issued and row == ('stream', True))
    immediate_policy_tick = next(i for i, row in enumerate(history)
        if i > issued and row[0] == 'safety_tick')
    hold_off_after_issue = next(i for i, row in enumerate(history)
        if i > issued and row == ('hold', False))
    refresh = next((i for i,row in enumerate(history) if row[0]=='prebind_zero_refresh'),None)
    fresh_aligned = next((i for i,row in enumerate(history) if row[0]=='prebind_fresh_aligned_zero'),None)
    if timing == 'r09b_before_bind':
        assert refresh is None
        stream_on_before_bind = next(i for i, row in enumerate(history)
            if i > stream_off_initial and row == ('stream', True))
        callback_index=tags.index('r09b_fixture_before_pending_bind')
        clear_zero_index=tags.index('r09b_clear_scan_zero_applied')
        assert stream_off_initial < stream_on_before_bind
        assert tags.index('b1_begin_step') < callback_index < clear_zero_index < bind
        early_bind_index=tags.index('R09B_PENDING_BIND_STARTED_AFTER_NATIVE_ZERO_INGRESS')
        assert clear_zero_index < early_bind_index < bind
        assert bind < tags.index('arm') < tags.index('r09b_exact_application_join')
        assert tags.index('r09b_exact_application_join') < issued
        fixture_drain = next(i for i, tag in enumerate(tags)
            if i > clear_zero_index and tag == 'r09b_inhibited_drain')
        assert tags.index('r09b_inhibited_refresh') < callback_index < clear_zero_index < fixture_drain < early_bind_index
        assert bind < issued < hold_off_after_issue < stream_on_after_issue
    else:
        assert not any(row[0] == 'final_zero_writer_fence' for row in history)
        assert refresh is not None
        if fresh_aligned is not None:
            assert fresh_aligned < refresh
        stream_off = max(stream_off_indices)
        zero_ready = refresh
        assert zero_ready < stream_off < bind < issued < hold_off_after_issue < stream_on_after_issue
    admission_published = next(i for i, row in enumerate(history)
        if row[0] == 'post_ack_admission_published')
    sample_ready = next(i for i, row in enumerate(history)
        if row[0] == 'post_ack_admission_sample_ready'
        and (timing != 'r02g_close_path' or i > issued))
    stage_candidate_before_admission = timing not in (
        'r09b_callback','r09b_before_bind','r02g_close_path')
    if stage_candidate_before_admission:
        assert issued < admission_published, (
            f'candidate must be staged after ACK while output is held, before waiting for the '
            f'post-ACK sample whose delivery can approach the scan cutoff: {history!r}')
    else:
        assert admission_published < issued, (
            f'POLICY issuance must follow producer publication of the exact post-ACK admission: {history!r}')
    assert issued < hold_off_after_issue < stream_on_after_issue
    assert issued < sample_ready, (
        f'normal flow must pipeline the candidate after admission publication while Safety consumes its exact input: {history!r}')
    assert value.ingress.frozen_policy_admission_sequence == 3
    assert value.safety.local_training.noisy.sample_sequence == 3
    assert stream_on_after_issue < immediate_policy_tick, (
        f'production POLICY path did not evaluate Safety immediately after enabling the admitted candidate: {history!r}')
    assert not any(row[0] == 'safe_stop_race_after_pending_bind' for row in history)
    envelope = next(row[1] for row in history if row[0] == 'publish')
    frozen = next(row[1] for row in history
        if isinstance(row, tuple) and len(row) == 2 and row[0] == 'STEP_STREAMS_FROZEN')
    scan_period_ns = value.safety.local_training.scan_period_ns
    watchdog_reference_ns = (before_issue_calls[0][5] if timing == 'r09b_before_bind'
        else prebind_refresh_times[-1] if timing in ('prebind_elapsed_deadline','near_scan_cutoff')
        else frozen['steady_ns'])
    assert bind_times and bind_times[0] - watchdog_reference_ns < 100_000_000, (
        f'pending bind waited through an unnecessary scan phase and consumed the native zero watchdog budget: {history!r}')
    assert issue_times and issue_times[0] - watchdog_reference_ns < 100_000_000, (
        f'POLICY issuance exceeded the unchanged native zero watchdog budget: {history!r}')
    issued_ros_ns = envelope.header.stamp.sec * 10**9 + envelope.header.stamp.nanosec
    phase_ns = issued_ros_ns % scan_period_ns
    assert phase_ns > value.safety.local_training.physics_step_ns, (
        f'POLICY issue stamp must be strictly after a scan edge: {history!r}')
    assert scan_period_ns - phase_ns > value.safety.local_training.physics_step_ns, (
        f'POLICY issue stamp must leave a full physics step before the next cutoff: {history!r}')
    assert not any(row[0] == 'POLICY_ISSUE_WINDOW_READY' for row in history), (
        f'normal POLICY flow must not wait through another scan issue window: {history!r}')
    if timing == 'near_scan_cutoff':
        assert any(row[0] == 'POLICY_SAFETY_TICK_RETRIED_AFTER_SCAN_CUTOFF'
            for row in history), f'near-cutoff candidate did not use production retry: {history!r}'
        assert policy_receipt_observed_ns
        assert policy_receipt_observed_ns[0] - watchdog_reference_ns < 100_000_000, (
            f'POLICY receipt exceeded the unchanged native zero-watchdog window: {history!r}')
    assert envelope.twist.linear.y == pytest.approx(
        0. if timing in ('r09b_callback','r09b_before_bind') else .08)
    assert len([row for row in history if row[0] == 'publish']) == 1
    assert len(commit_calls) >= 1
    issued_stamp = envelope.header.stamp.sec*10**9 + envelope.header.stamp.nanosec
    expected_delay = (100_000_000 if timing in (
        'r09b_callback','r09b_before_bind','pending_cutoff_dedup') else 1)
    expected_minimum = issued_stamp + expected_delay
    assert min(commit_calls) >= expected_minimum
    if timing == 'r09b_callback':
        assert len(callback_calls)==1
        callback_index=tags.index('r09b_fixture_after_exact_zero_application')
        assert callback_index > tags.index('issued')
        assert callback_index < tags.index('POLICY_STEP_COMPLETE')
        alignment_index=tags.index('r09b_application_cutoff_aligned')
        assert callback_index < alignment_index < tags.index('POLICY_STEP_COMPLETE')
    if timing == 'r09b_before_bind':
        assert len(before_issue_calls) == 1
        callback_index=tags.index('r09b_fixture_before_pending_bind')
        clear_zero_index=tags.index('r09b_clear_scan_zero_applied')
        assert ('stream', True) in history[:callback_index]
        witness = before_issue_calls[0][3]
        assert witness['receipt'].source == CommandEnvelope.SOURCE_SAFE_STOP
        assert witness['receipt'].final_publish_sequence == witness['state'].applied_final_publish_sequence
        assert bind < tags.index('arm') < tags.index('publish') < tags.index('issued')
        assert before_issue_calls[0][5] - before_issue_calls[0][4] >= 120_000_000
        assert callback_calls == []
    assert commit_calls[-1] >= expected_minimum
    if timing in ('late_commit', 'late_publish'):
        assert clock.ns >= bind_deadlines[0], (
            f'late completion must be rejected at the B1 transaction deadline: {history!r}')
    else:
        assert clock.ns < value.deadline_ns, (
            f'normal completion unexpectedly reached the campaign deadline: {history!r}')
    assert all(row[0] != 'align_policy_boundary' for row in history)
    assert ('stream', False) in history  # pending-step freeze before bind
    assert not any(i > issued and row == ('stream', False) for i, row in enumerate(history))


def test_r02e_old_token_sample_is_built_after_close_before_new_bind():
    import asyncio
    import threading
    from builtin_interfaces.msg import Time
    from mecanum_nav_rl.runtime_simulation.b23_runner import TrainingWorkerIO
    from mecanum_nav_rl.runtime_simulation.local_training_ingress import LocalTrainingIngress
    from mecanum_nav_rl.simulation.simulated_odometry import SimulatedOdometryStatus
    from mecanum_nav_rl_interfaces.msg import LocalTrainingSafetyInput

    class BindReached(Exception):
        pass

    io, clock = worker()
    held_events = []
    previous_token = [0x31] * 16
    old_ack = NS(observed_steady_ns=clock.ns,
        request=NS(request_sequence=7),
        response=NS(pending_admission_token=previous_token,
            applied_sim_stamp=Time(sec=1)))
    sample = NS(
        output=NS(snapshot=NS(timestamp_ns=1_010_000_000,
            status=SimulatedOdometryStatus.VALID,
            measurement=NS(vx_mps=.01, vy_mps=0., wz_radps=0.))),
        received_steady_ns=1_010_000_000,
        lifecycle=NS(episode_generation=1, reset_epoch=2, runtime_generation=3))
    io.ros_now = clock.now
    io._hold_next_safety_input = False
    io._held_safety_input = None
    dds_publications = []
    io.safety_publisher = NS(publish=lambda message: dds_publications.append(message))
    io._publish_safety_input = TrainingWorkerIO._publish_safety_input.__get__(io)
    sink_entered, revoke_done = threading.Event(), threading.Event()
    sink_errors = []
    def controlled_emit(name, facts):
        if name == 'ADMISSION_BUILT':
            sink_entered.set()
            if not revoke_done.wait(1.0):
                sink_errors.append('inhibit blocked behind evidence sink')
                raise AssertionError(sink_errors[-1])
        held_events.append((name, facts))
    io.emit = controlled_emit
    io.ingress.lock = threading.RLock()
    io.ingress.noisy_samples = {1: sample}
    io.ingress.pending_ack = old_ack
    io.ingress.admission_state = LocalTrainingSafetyInput.ADMISSION_POLICY_OPEN
    io.ingress.admission_publication_enabled = True
    io.ingress.lifecycle = NS(episode_generation=1, reset_epoch=2, runtime_generation=3)
    io.ingress.identity = NS(session_id='session-1', config_hash='a'*64,
        coordinator_ingress_instance_id=9)
    io.ingress.profile = {'odometry_max_age_ms':500}
    io.ingress.fault = None
    io.ingress._admission_context_revision = 0
    io.ingress._freeze_after_first_policy_admission = False
    io.ingress.frozen_policy_admission_sequence = None
    io.ingress.now = clock.now
    io.ingress.ros_now = clock.now
    io.ingress._sample_sequence = 30
    io.ingress.last_published_sample_sequence = 29
    io.ingress.last_published_admission_state = LocalTrainingSafetyInput.ADMISSION_POLICY_OPEN
    io.ingress.observation0_ack = NS(request=NS(observation0_cutoff=Time(sec=1),
        selected_zero_final_publisher_instance_id=55,
        selected_zero_final_publish_sequence=11))
    io.ingress.publish = io._publish_safety_input
    io.ingress.emit = io.emit
    io.ingress._prepare_admission_publication = (
        LocalTrainingIngress._prepare_admission_publication.__get__(io.ingress))
    io.ingress._flush_safety_publications = (
        LocalTrainingIngress._flush_safety_publications.__get__(io.ingress))
    io.ingress._publish_safety = LocalTrainingIngress._publish_safety.__get__(io.ingress)
    io.ingress.inhibit = LocalTrainingIngress.inhibit.__get__(io.ingress)

    async def freeze_closing_old_slot(*, deadline_ns):
        assert deadline_ns > io.now()
        held_events.append(('freeze_step_streams', {}))
        clock.ns = 1_020_000_000
        io.ingress.pending_ack = None
        io.ingress.admission_state = LocalTrainingSafetyInput.ADMISSION_INHIBITED
        io.ingress.admission_publication_enabled = False
        io.ingress._admission_context_revision += 1
        io.ingress.last_published_sample_sequence = 30
        io.ingress.last_published_admission_state = LocalTrainingSafetyInput.ADMISSION_INHIBITED

    io.freeze_step_streams = freeze_closing_old_slot
    io.safety = NS(local_training=NS(set_stream_enabled=lambda enabled:
        held_events.append(('stream',enabled))))

    def revoke_during_sink():
        if not sink_entered.wait(1.0):
            sink_errors.append('R02e production caller did not reach ADMISSION_BUILT')
            return
        competing = LocalTrainingSafetyInput()
        competing.sample_sequence = 999
        io._publish_safety_input(competing)
        io.ingress.inhibit()
        revoke_done.set()

    revoker = threading.Thread(target=revoke_during_sink, name='r02e-prebind-inhibit')
    revoker.start()

    class B1:
        def begin_step(self):
            held_events.append(('bind_step_begin',{}))
            raise BindReached

    with pytest.raises(BindReached):
        asyncio.run(io.policy_step(B1(), (0.2, 0.0, 0.0), prebind_admission=True))
    revoker.join(1.0)
    assert not revoker.is_alive(), 'inhibit failed to complete while R02e evidence sink was blocked'
    assert revoke_done.is_set() and not sink_errors, sink_errors

    held = io._held_safety_input
    assert held is not None, f'production ingress did not build and hold a pre-bind input: {held_events!r}'
    tags = [name for name, _ in held_events]
    freeze_index = tags.index('freeze_step_streams')
    held_index = tags.index('R02E_PREBIND_SAFETY_INPUT_HELD')
    bind_index = tags.index('bind_step_begin')
    assert freeze_index < held_index < bind_index, f'held input must be built after close and before new bind: {held_events!r}'
    held_record = held_events[held_index][1]
    assert held_record['admission_token_hex'] == bytes(previous_token).hex()
    assert held.sample_sequence == 31 and held.sample_sequence > 30
    assert io.ingress.pending_ack is None
    assert io.ingress.admission_state == LocalTrainingSafetyInput.ADMISSION_INHIBITED
    assert [message.sample_sequence for message in dds_publications] == [999]
    assert held not in dds_publications, 'R02e old-token sample escaped to DDS'
    assert ('stream',False) in held_events


def test_r09b_holds_policy_before_waiting_for_contact_and_restoring_fixture():
    from builtin_interfaces.msg import Time
    from mecanum_nav_rl_interfaces.msg import FinalIssuedCommandReceipt

    order = []
    class FakeIO:
        descriptor = {'task_fixture': {'entity_name':'obstacle_0'},
            'backend_instance_id':22, 'session_id':'session-a', 'config_hash':'c'*64}
        def __init__(self):
            self.safety = NS(local_training=NS(
                set_policy_hold=lambda value: order.append(('policy_hold', value)),
                set_stream_enabled=lambda value: order.append(('stream', value))))
            self.ingress = NS(backend_state=None)
        def now(self): return 1000
        def emit(self, event, facts): order.append((event, facts))
        async def set_r09b_task_fixture_pose(self, *, pose_name, **kwargs):
            order.append(('fixture_pose', pose_name))
        async def until(self, predicate, *, deadline_ns, phase):
            active = phase == 'R09b healthy fixture contact pulse'
            status = NS(backend_instance_id=22, session_id='session-a', config_hash='c'*64,
                coverage_complete=True, contact_source_healthy=True,
                required_collision_mask=3, observed_collision_mask=3, fault_flags=0,
                paused=False, status_sequence=11 if active else 12,
                physics_iteration=101 if active else 102, contact_active=active,
                header=NS(stamp=Time(sec=1, nanosec=101 if active else 102)))
            self.ingress.backend_state = status
            assert predicate() is not None
            order.append(('observation', phase))
            return status

    io = FakeIO()
    receipt = NS(final_publish_sequence=40,
        source=FinalIssuedCommandReceipt.SOURCE_SAFE_STOP)
    applied = NS(applied_final_publish_sequence=40, status_sequence=10,
        physics_iteration=100)
    result = asyncio.run(TrainingWorkerIO.run_r09b_contact_task_pulse(io,
        zero_receipt=receipt, zero_applied_state=applied,
        deadline_ns=5000, applied_received_ns=900))
    tags = [row[0] for row in order]
    pose_contact = order.index(('fixture_pose', 'contact_pose'))
    held = order.index(('policy_hold', True))
    contact_wait = order.index(('observation', 'R09b healthy fixture contact pulse'))
    pose_restore = order.index(('fixture_pose', 'initial_pose'))
    empty_wait = order.index(('observation', 'R09b fixture restored covered-empty before B1 cutoff'))
    assert held < pose_contact < contact_wait < pose_restore < empty_wait
    assert ('stream', False) not in order and ('stream', True) not in order, (
        'SAFE_STOP receipts must keep refreshing the unchanged native watchdog '
        f'during fixture zero selection/contact: {order!r}')
    assert any(row[0] == 'R09B_ZERO_STREAM_KEPT_ACTIVE_FOR_CONTACT_FIXTURE' for row in order)
    assert tags.count('policy_hold') == 1
    assert any(row[0] == 'R09B_ZERO_STREAM_HELD_DURING_CONTACT_FIXTURE_TASK' for row in order)
    assert result['contact']['physics_iteration'] == 101
    assert result['restored_empty']['physics_iteration'] == 102


def test_r09b_application_cutoff_keeps_zero_stream_active_and_uses_retained_pair():
    from builtin_interfaces.msg import Time
    from mecanum_nav_rl_interfaces.msg import FinalIssuedCommandReceipt
    from mecanum_nav_rl.core.issued_command_cutoff import (
        CutoffStatus, IssuedCommandReceiptView, PolicyActionIssuance,
        ReceiptSource, ReceiptStreamBinding, select_final_issued_at_cutoff,
    )
    from mecanum_nav_rl.core.lifecycle_types import EpisodeLifecycleIdentity

    identity = EpisodeLifecycleIdentity(1, 1, 2)
    policy = IssuedCommandReceiptView(1_250_000_000, 90, 39,
        ReceiptSource.POLICY, 7, 1, 1, 'transition-1', identity,
        'session-a', 'c'*64, (0., 0., 0.), 100, 'base_link', True)
    applied_stop = IssuedCommandReceiptView(1_370_000_000, 90, 40,
        ReceiptSource.SAFE_STOP, 8, 1, 0, '', identity,
        'session-a', 'c'*64, (0., 0., 0.), 101, 'base_link', True)
    boundary = IssuedCommandReceiptView(1_400_000_000, 90, 41,
        ReceiptSource.SAFE_STOP, 8, 2, 0, '', identity,
        'session-a', 'c'*64, (0., 0., 0.), 103, 'base_link', True)
    policy_raw = FinalIssuedCommandReceipt()
    policy_raw.header.stamp = Time(sec=1, nanosec=250_000_000)
    policy_raw.final_publisher_instance_id = 90
    policy_raw.final_publish_sequence = 39
    policy_raw.source = FinalIssuedCommandReceipt.SOURCE_POLICY
    policy_raw.source_instance_id = 7
    policy_raw.sequence = 1
    policy_raw.step_index = 1
    policy_raw.transition_id = 'transition-1'
    status = NS(applied_receipt_valid=True, local_zero_override=False,
        fault_flags=0, episode_generation=1, reset_epoch=1, runtime_generation=2,
        applied_final_publisher_instance_id=90, applied_final_publish_sequence=40,
        applied_physics_iteration=128, physics_iteration=128,
        applied_sim_stamp=Time(sec=1, nanosec=380_000_000),
        header=NS(stamp=Time(sec=1, nanosec=380_000_000)), status_sequence=55)

    class FakeIO:
        def __init__(self):
            self.stream = []
            self.stream_enabled = True
            def set_stream_enabled(value):
                self.stream.append(value)
                self.stream_enabled = value
            self.safety = NS(local_training=NS(set_stream_enabled=set_stream_enabled))
            def application_for_receipt(receipt):
                self.application_requests.append(receipt.final_publish_sequence)
                if receipt.final_publish_sequence != applied_stop.final_publish_sequence:
                    return None
                return {'state':status, 'received_ns':190}
            self.ingress = NS(lock=threading.RLock(), receipts=[policy, applied_stop, boundary],
                _receipt_views={39:policy, 40:applied_stop, 41:boundary}, backend_state=status,
                scans={1_390_000_000:object()}, application_for_receipt=application_for_receipt)
            self.calls = []
            self.application_requests = []

        def now(self):
            return 200

        def check(self):
            return None

        def emit(self, event, facts):
            self.calls.append((event, facts))

        async def until(self, predicate, *, deadline_ns, phase):
            self.calls.append(('wait', phase))
            assert phase == 'R09b applied zero and adjacent SAFE_STOP around paired cutoff'
            value = predicate()
            assert value is not None, 'fake must provide exact application, adjacent receipt, and joined cutoff'
            return value

    class FakeB1:
        def __init__(self):
            self.joined = []

        def _joined(self, cutoff):
            self.joined.append(cutoff)
            return {'cutoff':cutoff}

    io, b1 = FakeIO(), FakeB1()
    cutoff = asyncio.run(TrainingWorkerIO.align_r09b_application_cutoff(io, b1,
        policy_receipt=policy_raw, minimum_cutoff_ns=1_350_000_000,
        deadline_ns=1_000))

    assert cutoff == 1_390_000_000
    assert b1.joined == [1_390_000_000]
    assert io.stream == [], 'alignment must not pause the watchdog-fed SAFE_STOP stream'
    assert io.stream_enabled is True
    assert io.application_requests == [40]
    assert io.calls[-1][0] == 'R09B_APPLICATION_CUTOFF_BOUNDARY_PINNED'
    pinned = io.calls[-1][1]
    assert pinned['selected_publish_sequence'] == 40
    assert pinned['selected_application_stamp_ns'] == 1_380_000_000
    assert pinned['cutoff_ns'] == cutoff
    assert pinned['adjacent_publish_sequence'] == 41
    selected = select_final_issued_at_cutoff(
        (policy, applied_stop, boundary),
        binding=ReceiptStreamBinding(90, 'session-a', 'c'*64, identity, 'base_link'),
        issuance=PolicyActionIssuance(7, 1, identity, 1, 'transition-1'),
        cutoff_ros_ns=cutoff, evaluation_ros_now_ns=boundary.publish_stamp_ns,
        evaluation_steady_now_ns=105, reset_barrier_ros_ns=0,
        action_barrier_ros_ns=1_200_000_000, physical_scales=(1., 1., 1.))
    assert selected.status is CutoffStatus.READY, selected
    assert selected.receipt == applied_stop
    assert selected.adjacent_receipt == boundary
    assert applied_stop.publish_stamp_ns < cutoff < boundary.publish_stamp_ns


def test_evidence_sink_routes_actual_server_output_and_keeps_books_distinct(tmp_path):
    from mecanum_nav_rl.runtime_simulation.b23_runner import RunEvidence
    sink = RunEvidence(tmp_path, 'parent', run_id='run', invocation_id='inv-1')
    facts = dict(process='server', pid=777, command=['gz', 'sim'], stream='stdout',
        text='[Msg] B23_ADMISSION_ACCEPTED session=run backend=22 ingress=11 sample=9')
    sink.record('owned_process_output', facts)
    sink.record('policy_backend_applied', {'step_index': 1})
    sink.close()
    raw = (tmp_path/'native-events.jsonl').read_bytes().splitlines()
    assert len(raw) == 1
    record = json.loads(raw[0])
    assert record['server_leader_pid'] == 777 and record['invocation_id'] == 'inv-1'
    assert record['fields']['sample'] == '9' and record['raw_record']['facts'] == facts
    assert len((tmp_path/'policy_backend_applied.jsonl').read_bytes().splitlines()) == 1
    assert not (tmp_path/'policy_adapter_issued.jsonl').exists()
    with pytest.raises(RuntimeError, match='already closed'):
        sink.record('late', {})


def test_r03_receipt_fault_identity_is_reassembled_from_gazebo_message_chunks(tmp_path):
    from mecanum_nav_rl.runtime_simulation.b23_runner import RunEvidence
    sink = RunEvidence(tmp_path, 'parent', run_id='B23_R03_CHUNKED',
        invocation_id='inv-chunked')
    text = (
        '\x1b[1;32m[Msg] \x1b[0m\x1b[1;32m'
        'B23_RECEIPT_FAULT mode=drop_policy_until_watchdog\x1b[0m'
        '\x1b[1;32m[Msg] \x1b[0m\x1b[1;32m'
        'publisher=7697729344208353595 sequence=45 step=1 '
        'source_sequence=1 receive_ns=122412133998605\x1b[0m'
        '\x1b[1;32m[Msg] \x1b[0m\x1b[1;32m\x1b[0m')
    try:
        sink.record('owned_process_output', {
            'process':'server', 'pid':777, 'command':['gz', 'sim'], 'text':text})
        sink.sync()
        rows = [json.loads(line) for line in
            (tmp_path/'native-events.jsonl').read_text().splitlines()]
        faults = [row for row in rows if row['kind'] == 'B23_RECEIPT_FAULT']
        assert len(faults) == 1
        assert faults[0]['fields'] == {
            'mode':'drop_policy_until_watchdog', 'publisher':'7697729344208353595',
            'sequence':'45', 'step':'1', 'source_sequence':'1',
            'receive_ns':'122412133998605'}
        assert faults[0]['raw_record']['facts']['text'] == text
        assert faults[0]['invocation_id'] == 'inv-chunked'
        assert faults[0]['message_index'] == 1
    finally:
        sink.close()

    malformed = tmp_path/'malformed'
    malformed.mkdir()
    sink = RunEvidence(malformed, 'parent', run_id='B23_R03_CHUNKED_BAD',
        invocation_id='inv-chunked-bad')
    try:
        sink.record('owned_process_output', {
            'process':'server', 'pid':778, 'command':['gz', 'sim'],
            'text':('[Msg] B23_RECEIPT_FAULT mode=drop_policy_until_watchdog'
                '[Msg] publisher=7697729344208353595 sequence=45')})
        sink.sync()
        rows = [json.loads(line) for line in
            (malformed/'native-events.jsonl').read_text().splitlines()]
        assert not any(row['kind'] == 'B23_RECEIPT_FAULT' for row in rows)
        rejected = [row for row in rows if row['kind'] == 'B23_NATIVE_OUTPUT_REJECTED']
        assert len(rejected) == 1
        assert rejected[0]['fields']['reason'] == 'incomplete_native_receipt_fault_identity'
    finally:
        sink.close()


def test_cleanup_ack_is_bound_to_exact_batch_after_flush(tmp_path, monkeypatch):
    from mecanum_nav_rl.runtime_simulation import b23_runner as module
    from mecanum_nav_bringup.local_training_process_supervisor import CleanupEvidenceBatch
    clock = NS(ns=1_000_000_000)
    monkeypatch.setattr(module.time, 'monotonic', lambda: clock.ns/1e9)
    monkeypatch.setattr(module.time, 'monotonic_ns', lambda: clock.ns)
    sink = module.RunEvidence(tmp_path, 'parent', run_id='run', invocation_id='inv-1')
    sink.record('application', {'key': [55, 2]})
    batch = CleanupEvidenceBatch('batch-1', ())
    ack = asyncio.run(sink.cleanup_publisher(batch, 2.))
    assert ack.batch_id == 'batch-1' and ack.acknowledged
    assert json.loads((tmp_path/'cleanup-ack.json').read_bytes())['batch_id'] == 'batch-1'
    sink.close()
    second = tmp_path/'late'; second.mkdir()
    sink = module.RunEvidence(second, 'parent', run_id='run', invocation_id='inv-1')
    def late_sync(): clock.ns = 3_000_000_000
    monkeypatch.setattr(sink, 'sync', late_sync)
    with pytest.raises(TimeoutError, match='after deadline'):
        asyncio.run(sink.cleanup_publisher(batch, 2.))
    assert (second/'cleanup-batch.json').exists() and not (second/'cleanup-ack.json').exists()


def test_immutable_record_refuses_to_overwrite_consumed_evidence(tmp_path):
    from mecanum_nav_rl.runtime_simulation.b23_runner import write_record_once
    import hashlib
    path = tmp_path/'record.json'
    expected = write_record_once(path, {'run_id': 'run'})
    raw = path.read_bytes()
    assert raw.endswith(b'\n') and expected == hashlib.sha256(raw).hexdigest()
    with pytest.raises(FileExistsError): write_record_once(path, {'run_id': 'other'})
    assert path.read_bytes() == raw


def test_proc_identity_argv_and_start_ticks_are_derived_from_saved_bytes(monkeypatch):
    from mecanum_nav_rl.runtime_simulation import b23_runner as module
    from pathlib import Path
    fields = {3:'S', 4:'55', 5:'77', 6:'77', 22:'12345'}
    stat = b'77 (worker (owned)) ' + ' '.join(fields.get(i, '0') for i in range(3, 24)).encode()
    raw = {'stat': stat,
        'status': b'Name:\tworker\nUid:\t1000\t1000\t1000\t1000\n',
        'cmdline': b'/pinned/python\0-B\0-m\0b23_runner\0',
        'cgroup': b'0::/user.slice/user-1000.slice/user@1000.service/app.slice/b23-test.service\n'}
    monkeypatch.setattr(Path, 'read_bytes', lambda path: raw[path.name])
    result = module.process_identity(77)
    assert result['argv'] == ['/pinned/python','-B','-m','b23_runner']
    assert result['start_ticks'] == 12345 and result['uid'] == 1000
    assert result['raw_hex'] == {name:value.hex() for name,value in raw.items()}
    assert (result['ppid'], result['pgid'], result['sid']) == (55,77,77)


def test_cgroup_scan_read_error_and_incomplete_walk_are_never_empty(monkeypatch):
    from mecanum_nav_rl.runtime_simulation import b23_runner as module
    from pathlib import Path
    import os
    path = '/user.slice/user-1000.slice/user@1000.service/app.slice/b23-test.service'
    monkeypatch.setattr(Path, 'stat', lambda p, *a, **k: object())
    monkeypatch.setattr(os, 'walk', lambda p, **kwargs: iter([(str(p), [], ['cgroup.procs'])]))
    def denied(path): raise PermissionError('test denied cgroup.procs')
    monkeypatch.setattr(Path, 'read_bytes', denied)
    result = module.scan_pinned_cgroup(path)
    assert result['status'] == 'incomplete' and result['errors'] and not result['files']
    monkeypatch.setattr(os, 'walk', lambda p, **kwargs: iter([]))
    result = module.scan_pinned_cgroup(path)
    assert result['status'] == 'incomplete'
    def missing(path, *a, **k): raise FileNotFoundError('exact pinned path removed')
    monkeypatch.setattr(Path, 'stat', missing)
    result = module.scan_pinned_cgroup(path)
    assert result['status'] == 'path_removed_confirmed' and not result['errors']
    with pytest.raises(ValueError, match='unverified'):
        module.scan_pinned_cgroup('/')


def test_cgroup_walk_error_is_preserved_even_if_one_procs_file_is_empty(monkeypatch):
    from mecanum_nav_rl.runtime_simulation import b23_runner as module
    from pathlib import Path
    import os
    monkeypatch.setattr(Path, 'stat', lambda *a, **k: object())
    monkeypatch.setattr(Path, 'read_bytes', lambda p: b'')
    def walk(path, **kwargs):
        kwargs['onerror'](OSError('child cgroup unreadable'))
        yield str(path), [], ['cgroup.procs']
    monkeypatch.setattr(os, 'walk', walk)
    result = module.scan_pinned_cgroup('/user.slice/user-1000.slice/user@1000.service/b23-test.service')
    assert result['status'] == 'incomplete' and result['files'] and result['errors']


def test_command_adapter_preserves_timeout_bytes_and_exit(monkeypatch):
    from mecanum_nav_rl.runtime_simulation import b23_runner as module
    import subprocess
    calls = []
    def execute(argv, **kwargs):
        calls.append((argv,kwargs)); raise subprocess.TimeoutExpired(argv, kwargs['timeout'], b'raw output', b'bus denied')
    monkeypatch.setattr(subprocess, 'run', execute)
    result = module.command_record(['systemctl','--user','show'], timeout_s=.5)
    assert result['error'] == 'timeout' and result['returncode'] is None
    assert bytes.fromhex(result['stderr_hex']) == b'bus denied' and result['stdout'] == 'raw output'
    assert calls[0][1]['timeout'] == .5
    assert module.command_record(['systemctl'], timeout_s=0)['error'] == 'no_remaining_budget'
    assert len(calls) == 1


def test_main_invalid_case_and_child_without_guard_never_start_ros(tmp_path, monkeypatch):
    from mecanum_nav_rl.runtime_simulation import b23_runner as module
    with pytest.raises(SystemExit) as error:
        module.main(['invalid-case'])
    assert error.value.code == 2
    path = tmp_path/'descriptor.json'
    path.write_text(json.dumps({'schema':'b23_owned_child/v1','role':'worker','invocation_id':'inv-1'}))
    monkeypatch.delenv('INVOCATION_ID', raising=False)
    with pytest.raises(RuntimeError, match='authority/profile/parent'):
        module.load_child_descriptor(path, 'worker')


def test_launch_plan_serialization_preserves_frozen_environment_and_exact_argv(tmp_path):
    from mecanum_nav_rl.runtime_simulation.b23_runner import launch_plan_record
    from mecanum_nav_bringup.local_training_launch_contract import LaunchPlan
    plan = LaunchPlan(False,tmp_path/'world',tmp_path/'gui',tmp_path/'config', 'run', 'a'*64,'b'*64,11,
        (('gz','sim','--headless-rendering',str(tmp_path/'world')),), {'GZ_PARTITION':'private'},
        ('ros2','run','ros_gz_bridge','parameter_bridge'))
    raw = json.dumps(launch_plan_record(plan)).encode()
    saved = json.loads(raw)
    assert saved['commands'] == [list(plan.commands[0])]
    assert saved['environment'] == {'GZ_PARTITION':'private'}
    saved['environment']['GZ_PARTITION'] = 'changed'
    assert plan.environment['GZ_PARTITION'] == 'private'


def test_pending_cleanup_batch_is_preserved_in_failure_summary(tmp_path):
    from mecanum_nav_rl.runtime_simulation.b23_runner import write_record_once
    from mecanum_nav_bringup.local_training_process_supervisor import CleanupEvidenceBatch
    pending = CleanupEvidenceBatch('batch-not-acked', (('group_residue', (('pid',77),)),))
    path = tmp_path/'failed-summary.json'
    write_record_once(path, {'primary_error':'worker failed', 'pending_batch':pending})
    result = json.loads(path.read_bytes())
    assert result['primary_error'] == 'worker failed'
    assert result['pending_batch']['batch_id'] == 'batch-not-acked'
    assert result['pending_batch']['events'][0][0] == 'group_residue'


def test_actual_unit_properties_are_checked_exactly_without_duration_rounding():
    from mecanum_nav_rl.runtime_simulation.b23_runner import verify_unit_configuration
    properties = dict(Type='exec',Restart='no',KillMode='control-group',RemainAfterExit='yes',
        RuntimeMaxUSec='3min',RuntimeRandomizedExtraUSec='0',TimeoutStartUSec='5s',TimeoutStopUSec='2s',
        MemoryMax='5368709120',OOMPolicy='stop',
        SendSIGKILL='yes',KillSignal='15',FinalKillSignal='9')
    verify_unit_configuration(properties)
    for key,bad in [('RuntimeMaxUSec','3min 500ms'),('RuntimeRandomizedExtraUSec','500ms'),
            ('KillSignal','9'),('KillMode','process'),('TimeoutStopUSec','2.5s')]:
        with pytest.raises(ValueError, match=key): verify_unit_configuration(dict(properties, **{key:bad}))
    properties.pop('RemainAfterExit')
    with pytest.raises(ValueError, match='RemainAfterExit'): verify_unit_configuration(properties)
    soak=dict(Type='exec',Restart='no',KillMode='control-group',RemainAfterExit='yes',
        RuntimeMaxUSec='16min',RuntimeRandomizedExtraUSec='0',TimeoutStartUSec='5s',TimeoutStopUSec='2s',
        MemoryMax='5368709120',OOMPolicy='stop',SendSIGKILL='yes',KillSignal='15',FinalKillSignal='9')
    verify_unit_configuration(soak,active_s=900,cleanup_s=60)
    with pytest.raises(ValueError,match='RuntimeMaxUSec'):
        verify_unit_configuration(dict(soak,RuntimeMaxUSec='16min 1ms'),active_s=900,cleanup_s=60)


def test_terminal_evidence_is_joined_to_actual_main_pid_invocation_and_argv(tmp_path):
    from mecanum_nav_rl.runtime_simulation.b23_runner import terminal_binding_errors, MODULE
    packet = dict(run_id='B23_R01A_TEST',unit='b23-r01a-test.service',python='/pinned/python',run_root=str(tmp_path))
    sha = 'a'*64
    identity = dict(pid=77,start_ticks=12345,uid=1000,argv=[packet['python'],'-B','-m',MODULE,
        'parent','--packet',str(tmp_path/'packet.json'),'--packet-sha256',sha])
    parent = dict(identity=identity,run_id=packet['run_id'],invocation_id='inv-1',packet_sha256=sha)
    terminal = dict(InvocationID='inv-1',Id=packet['unit'],ExecMainPID='77')
    observed = {(77,12345):dict(identity)}
    assert terminal_binding_errors(packet,terminal,parent,observed,'inv-1',sha) == []
    assert terminal_binding_errors(packet,dict(terminal,ExecMainPID='78'),parent,observed,'inv-1',sha)
    assert terminal_binding_errors(packet,terminal,parent,observed,'inv-2',sha)
    assert terminal_binding_errors(packet,terminal,parent,{},'inv-1',sha)
    observed[(77,12345)]['argv'] = ['bash','unrelated']
    assert terminal_binding_errors(packet,terminal,parent,observed,'inv-1',sha)


def test_cleanup_budget_is_not_renewed_when_parent_follows_worker():
    from mecanum_nav_rl.runtime_simulation.b23_runner import cleanup_window_deadline
    marker = dict(run_id='run',invocation_id='inv-1',started_ns=2_000_000_000,deadline_ns=62_000_000_000)
    assert cleanup_window_deadline(marker,run_id='run',invocation='inv-1',total_end=180_000_000_000,
        now_ns=61_000_000_000) == 62_000_000_000
    for invalid in (dict(marker,deadline_ns=122_000_000_000),dict(marker,invocation_id='inv-2')):
        with pytest.raises(ValueError, match='identity/budget'):
            cleanup_window_deadline(invalid,run_id='run',invocation='inv-1',total_end=180_000_000_000,now_ns=61_000_000_000)


def test_unit_wrapper_preserves_real_invocation_and_literal_environment_without_leak():
    from mecanum_nav_rl.runtime_simulation.b23_runner import unit_parent_command
    import subprocess
    command = unit_parent_command({'environment':{'B23_LITERAL':'literal $HOME; $(echo not-executed)\nnext'},
        'python':'/pinned/python'}, '/packet.json', 'a'*64)
    # Thay argv program sau biên env bằng shell in hai biến; không systemd,
    # ROS hoặc helper probe. Cùng wrapper/argv literal production.
    index = command.index('/pinned/python')
    actual = command[:index]+['/bin/bash','-c','printf "%s\\n" "$INVOCATION_ID" "$B23_LITERAL" "${UNRELATED_SECRET-unset}"']
    result = subprocess.run(actual, env={'INVOCATION_ID':'inv-from-systemd','UNRELATED_SECRET':'must-not-leak'},
        capture_output=True,text=True,timeout=2)
    assert result.returncode == 0, result.stderr
    assert result.stdout == 'inv-from-systemd\nliteral $HOME; $(echo not-executed)\nnext\nunset\n'
    missing = subprocess.run(actual,env={},capture_output=True,text=True,timeout=2)
    assert missing.returncode != 0 and 'INVOCATION_ID' in missing.stderr
    assert command[index:] == ['/pinned/python','-B','-m',
        'mecanum_nav_rl.runtime_simulation.b23_runner','parent','--packet','/packet.json','--packet-sha256','a'*64]


def test_launch_template_pins_properties_env_and_only_substitutes_self_hash():
    from mecanum_nav_rl.runtime_simulation.b23_runner import service_launch_command, service_properties_for
    packet = dict(unit='b23-test.service',environment={'ROS_DOMAIN_ID':'84'},python='/pinned/python')
    template = service_launch_command(packet,'/packet.json','{PACKET_SHA256}')
    actual = service_launch_command(packet,'/packet.json','a'*64)
    assert actual == [value.replace('{PACKET_SHA256}','a'*64) for value in template]
    assert actual[:3] == ['systemd-run','--user','--unit=b23-test.service']
    assert '--scope' not in actual and '--collect' not in actual
    assert '--expand-environment=no' in actual
    assert set(value for value in actual if value.startswith('--property=')) == {'--property='+v for v in service_properties_for(120)}
    assert '--property=KillMode=control-group' in actual and '--property=RuntimeMaxSec=180s' in actual


def test_headless_smoke_seed_is_in_real_gazebo_server_argv(tmp_path):
    from mecanum_nav_rl.runtime_simulation.b23_runner import b23_server_argv
    command = b23_server_argv(tmp_path/'bound-world.sdf')
    assert command[:2] == ('gz','sim') and command[-1] == str(tmp_path/'bound-world.sdf')
    assert command[command.index('--seed')+1] == '20261029' and command.count('--seed') == 1
    assert command[command.index('--force-version')+1] == '8'
    assert '-s' in command and '--headless-rendering' in command and '-r' not in command


def test_worker_publishes_envelope_on_architecture_canonical_policy_topic():
    import ast
    from pathlib import Path
    from mecanum_nav_rl.runtime_simulation import b23_runner as module
    from mecanum_nav_rl_interfaces.msg import CommandEnvelope
    tree = ast.parse(Path(module.__file__).read_bytes())
    worker = next(node for node in tree.body if isinstance(node,ast.ClassDef) and node.name == 'TrainingWorkerIO')
    constructor = next(node for node in worker.body if isinstance(node,ast.FunctionDef) and node.name == '__init__')
    assignment = next(node for node in ast.walk(constructor) if isinstance(node,ast.Assign)
        and any(isinstance(target,ast.Attribute) and target.attr == 'policy_publisher' for target in node.targets))
    calls = []
    node = NS(node=NS(create_publisher=lambda *args:calls.append(args)))
    qos = object()
    statement = ast.fix_missing_locations(ast.Module(body=[assignment],type_ignores=[]))
    exec(compile(statement,module.__file__,'exec'), {'self':node,'CommandEnvelope':CommandEnvelope,'reliable':qos})
    assert calls == [(CommandEnvelope,'/mecanum/cmd_policy',qos)]


def test_packet_argv_is_stable_across_canonical_json_roundtrip():
    from mecanum_nav_rl.runtime_simulation.b23_runner import service_launch_command
    packet = dict(unit='b23-test.service',python='/pinned/python',
        environment={'Z_LAST':'literal value','A_FIRST':'other'})
    before = service_launch_command(packet,'/packet.json','{PACKET_SHA256}')
    restored = json.loads(json.dumps(packet,sort_keys=True,separators=(',',':')))
    after = service_launch_command(restored,'/packet.json','{PACKET_SHA256}')
    assert before == after


def test_prepared_session_identity_satisfies_real_readiness_contract():
    import ast,uuid
    from pathlib import Path
    from mecanum_nav_rl.runtime_simulation import b23_runner as module
    from mecanum_nav_bringup.local_training_process_supervisor import RclpyReadiness
    tree=ast.parse(Path(module.__file__).read_bytes())
    producer=next(node for node in tree.body if isinstance(node,ast.FunctionDef) and node.name=='prepare_packet')
    call=next(node for node in ast.walk(producer) if isinstance(node,ast.Call)
        and isinstance(node.func,ast.Name) and node.func.id=='build_launch_plan')
    namespace={'args':NS(run_id='B23_R01A_TEST'),'uuid':uuid,'str':str}
    for node in producer.body:
        if isinstance(node,ast.Assign) and any(isinstance(target,ast.Name) and target.id=='session_id' for target in node.targets):
            exec(compile(ast.fix_missing_locations(ast.Module(body=[node],type_ignores=[])),module.__file__,'exec'),namespace)
    expression=next(keyword.value for keyword in call.keywords if keyword.arg=='session_id')
    session=eval(compile(ast.fix_missing_locations(ast.Expression(expression)),module.__file__,'eval'),namespace)
    plan=NS(session_id=session,coordinator_ingress_instance_id=11,config_hash='a'*64,
        asset_manifest_sha256='b'*64,environment={'ROS_DOMAIN_ID':'84','GZ_PARTITION':'private'})
    request=RclpyReadiness()._make_request(plan,'a'*64,1_000_000_000)
    assert request['session_id']==session and session != namespace['args'].run_id
    assert str(uuid.UUID(session))==session


def test_failed_state_clear_only_targets_the_bound_completed_invocation(monkeypatch):
    from mecanum_nav_rl.runtime_simulation import b23_runner as module
    import subprocess
    calls,events=[],[]
    props=dict(Id='b23-test.service',InvocationID='inv-1',ExecMainPID='77',MainPID='0',
        ActiveState='failed',ControlGroup='',ExecStart='pinned argv --packet-sha256 '+'a'*64)
    def execute(argv,**kwargs):
        calls.append(argv)
        return NS(returncode=0,stdout=('\n'.join(k+'='+v for k,v in props.items())+'\n').encode()
            if 'show' in argv else b'',stderr=b'')
    monkeypatch.setattr(subprocess,'run',execute)
    module.clear_owned_failed_state('b23-test.service','inv-1','77','a'*64,deadline_ns=2_000_000_000,
        now_ns=lambda:1_000_000_000,emit=lambda n,r:events.append((n,r)))
    assert calls[-1]==['systemctl','--user','reset-failed','b23-test.service']
    for key,bad in [('InvocationID','inv-2'),('ExecMainPID','88'),('MainPID','88'),('ControlGroup','/foreign')]:
        original=props[key];props[key]=bad;calls.clear()
        with pytest.raises(RuntimeError,match='ownership changed'):
            module.clear_owned_failed_state('b23-test.service','inv-1','77','a'*64,deadline_ns=2_000_000_000,
                now_ns=lambda:1_000_000_000,emit=lambda n,r:events.append((n,r)))
        assert not any('reset-failed' in a for a in calls)
        props[key]=original
    calls.clear()
    with pytest.raises(TimeoutError):
        module.clear_owned_failed_state('b23-test.service','inv-1','77','a'*64,deadline_ns=1_000_000_000,
            now_ns=lambda:1_000_000_000,emit=lambda n,r:None)
    assert not calls


def test_packet_environment_keeps_gazebo_vendor_discovery_and_install_ament_prefix(tmp_path):
    import ast
    import os
    from pathlib import Path
    from mecanum_nav_rl.runtime_simulation import b23_runner as module
    tree=ast.parse(Path(module.__file__).read_bytes())
    producer=next(node for node in tree.body if isinstance(node,ast.FunctionDef) and node.name=='prepare_packet')
    statements=[node for node in producer.body if isinstance(node,ast.Assign) and
        any(isinstance(target,ast.Name) and target.id in ('environment_keys','environment') for target in node.targets)]
    install=tmp_path/'install'; install.mkdir()
    namespace={'os':NS(environ={'GZ_CONFIG_PATH':'/vendor/sim/share/gz:/vendor/transport/share/gz',
        'PATH':'/vendor/bin','AMENT_PREFIX_PATH':'/opt/ros/jazzy','UNLISTED_SECRET':'must-not-leak'}),
        'Path':Path, 'prefix':install, 'bind_install_ament_prefix':module.bind_install_ament_prefix}
    exec(compile(ast.fix_missing_locations(ast.Module(body=statements,type_ignores=[])),module.__file__,'exec'),namespace)
    environment=namespace['environment']
    assert environment.get('GZ_CONFIG_PATH')==namespace['os'].environ['GZ_CONFIG_PATH'], environment
    assert environment['PATH']=='/vendor/bin' and 'UNLISTED_SECRET' not in environment
    assert environment['AMENT_PREFIX_PATH'].split(os.pathsep)==[str(install.resolve()),'/opt/ros/jazzy']


def test_graph_failure_preserves_observed_endpoint_identity_without_binding():
    value,clock=worker();events=[];bound=[]
    def endpoint(name):return NS(node_name=name,node_namespace='/',topic_type='actual/type',endpoint_gid=bytes(range(16)))
    groups={'/cmd_vel':[endpoint('unexpected')],'/mecanum/safety_state':[endpoint('safety_supervisor')],
        '/mecanum/local_training/safety_input':[endpoint('b23_coordinator_ingress')],
        '/mecanum/local_training/backend_state':[]}
    value.node.get_publishers_info_by_topic=lambda topic:groups[topic]
    value.emit=lambda event,facts:events.append((event,facts))
    value.ingress.bind_safety_publisher_gid=lambda gid:bound.append(gid)
    with pytest.raises(RuntimeError,match='unexpected graph publisher ownership'):
        asyncio.run(value.pin_graph(deadline_ns=clock.ns+10_000_000))
    assert not bound and [event for event,_ in events]==['GRAPH_OBSERVATION']
    assert events[0][1]['cmd_vel'][0]==dict(node='unexpected',namespace='/',type='actual/type',
        gid_hex=bytes(range(16)).hex(),qos={'qos_available':False})


def test_ros_endpoint_qos_evidence_keeps_observed_profile_values():
    endpoint = NS(qos_profile=NS(history=1, depth=50, reliability=2, durability=2,
        liveliness=1, deadline=NS(nanoseconds=0), lifespan=NS(nanoseconds=0),
        liveliness_lease_duration=NS(nanoseconds=0)))
    assert runner_module.ros_endpoint_qos_evidence(endpoint) == {
        'qos_available':True, 'history':1, 'depth':50, 'reliability':2,
        'durability':2, 'liveliness':1, 'deadline_ns':0, 'lifespan_ns':0,
        'liveliness_lease_duration_ns':0}
    assert runner_module.ros_endpoint_qos_evidence(NS()) == {'qos_available':False}
    assert runner_module.ros_message_lost_evidence('/backend',
        NS(total_count=5, total_count_change=3), 123456) == {
            'topic':'/backend','total_count':5,'total_count_change':3,
            'received_steady_ns':123456}


def test_message_lost_callback_keeps_subscription_topic_when_factory_is_reused():
    events = []
    emit = lambda event, facts: events.append((event, facts))
    now = lambda: 123456
    ground_truth_callback = runner_module.make_message_lost_callback(
        '/mecanum/internal/ground_truth/odom', emit, now)
    # Creating a later subscription must not change the topic captured by the
    # already-registered Ground Truth event callback.
    backend_callback = runner_module.make_message_lost_callback(
        '/mecanum/local_training/backend_state', emit, now)
    info = NS(total_count=7, total_count_change=2)

    ground_truth_callback(info)
    backend_callback(info)

    assert [facts['topic'] for _event, facts in events] == [
        '/mecanum/internal/ground_truth/odom',
        '/mecanum/local_training/backend_state',
    ]
    assert all(event == 'RMW_SUBSCRIPTION_MESSAGE_LOST' for event, _facts in events)


def test_dds_publication_sequence_gap_reports_only_missing_reader_sequences():
    message_info = {
        'publication_sequence_number':221,
        'source_timestamp':1_796_314_820_094_462_839,
        'received_timestamp':1_796_314_820_094_590_473,
    }
    gap = runner_module.dds_publication_sequence_gap(
        '/mecanum/internal/ground_truth/odom', 219, message_info,
        callback_system_ns=1_796_314_820_095_000_000,
        callback_steady_ns=214_932_994_749_365)
    assert gap == {
        'topic':'/mecanum/internal/ground_truth/odom',
        'previous_publication_sequence':219,
        'received_publication_sequence':221,
        'missing_sequence_first':220,
        'missing_sequence_last':220,
        'missing_count':1,
        'source_timestamp_system_ns':message_info['source_timestamp'],
        'received_timestamp_system_ns':message_info['received_timestamp'],
        'callback_system_ns':1_796_314_820_095_000_000,
        'callback_steady_ns':214_932_994_749_365,
    }
    assert runner_module.dds_publication_sequence_gap(
        '/mecanum/internal/ground_truth/odom', 220,
        {'publication_sequence_number':221}, callback_system_ns=1,
        callback_steady_ns=2) is None


def test_ground_truth_receiver_records_sequence_gap_with_exact_source_stamp():
    import hashlib
    from nav_msgs.msg import Odometry
    from rclpy.serialization import serialize_message

    worker = object.__new__(TrainingWorkerIO)
    # This fixture translates real system-clock DDS receive stamps into the
    # callback's monotonic domain; keep the callback monotonic origin later
    # than the synthetic queue age.
    worker.now = lambda:10**18
    worker.ros_now = lambda:2_210_000_000
    worker.emit = lambda event, facts:events.append((event, facts))
    worker._last_dds_publication_sequences = {}
    worker._r07c_restart_started_ns = None
    worker.fault_hooks = set()
    worker.descriptor = {}
    worker.ingress = None
    worker._pending_future_receipts = []
    worker._pending_future_receipts_lock = threading.Lock()
    worker._pending_future_ground_truth = []
    worker._pending_future_ground_truth_lock = threading.Lock()
    worker._ground_truth_max_age_ns = 200_000_000
    worker._reset_oracle_trace_state = {'lock':threading.Lock(), 'remaining':1, 'producer_detail':False}
    worker._event_sink_owner = NS(begin_producer_timing=lambda:pytest.fail('detail must stay disabled'))
    events = []
    delivered = []
    message = Odometry()
    message.header.stamp.sec = 2
    message.header.stamp.nanosec = 210_000_000
    receive = worker.observed_callback(Odometry,
        '/mecanum/internal/ground_truth/odom',
        lambda message, received_steady_ns=None: delivered.append(
            (message, received_steady_ns)))
    wire = serialize_message(message)

    class Handler:
        def __call__(self):
            runner_module._B23_EXECUTOR_DISPATCH.current.update(
                take_started_ns=11, take_returned_ns=12, take_returned_system_ns=13)
            receive(wire, {'publication_sequence_number':219,
                'source_timestamp':1_796_314_820_074_120_036,
                'received_timestamp':1_796_314_820_074_200_595})
        def exception(self): return None
        def result(self): return None
    entity = NS(topic_name='/mecanum/internal/ground_truth/odom')
    executor = NS(wait_for_ready_callbacks=lambda **_kwargs: (Handler(), entity, NS(get_name=lambda:'oracle')))
    assert runner_module.spin_ready_callback_batch(executor, max_callbacks=1) == 1
    runner_module._B23_EXECUTOR_DISPATCH.oracle_gap={'wait_count':1,'wait_total_ns':44,
        'yield_count':1,'yield_total_ns':55}
    runner_module._B23_EXECUTOR_DISPATCH.current={'take_clock_before_ns':11,
        'take_clock_after_ns':12,'take_returned_system_ns':1,
        'ready_selected_ns':1,'wait_started_ns':1}
    try:
        receive(wire, {'publication_sequence_number':221,
            'source_timestamp':1_796_314_820_094_462_839,
            'received_timestamp':1_796_314_820_094_590_473})
    finally:
        runner_module._B23_EXECUTOR_DISPATCH.current=None

    traces = [facts for event, facts in events if event == 'RESET_ORACLE_CALLBACK_TIMING']
    assert len(traces) == 1
    assert traces[0]['callback_stages']['publication_sequence_number'] == 219
    assert traces[0]['callback_stages']['wire_sha256'] == hashlib.sha256(wire).hexdigest()
    dispatch = traces[0]['callback_stages']['executor_dispatch']
    assert dispatch['entity_topic'] == '/mecanum/internal/ground_truth/odom'
    assert dispatch['wait_started_ns'] <= dispatch['ready_selected_ns'] <= dispatch['callback_entry_ns']
    wire_fact=next(facts for event,facts in events if event=='INGRESS_WIRE_RECEIVED')
    assert (wire_fact['executor_take_started_ns'],wire_fact['executor_take_returned_ns'],
        wire_fact['executor_take_returned_system_ns'])==(11,12,13)
    assert wire_fact['executor_take_clock_status']=='unavailable'
    wire_facts=[facts for event,facts in events if event=='INGRESS_WIRE_RECEIVED']
    assert wire_facts[1]['executor_previous_callback']['wire_sha256']==hashlib.sha256(wire).hexdigest()
    assert wire_facts[1]['executor_gap_since_previous']['wait_total_ns']==44
    assert wire_facts[1]['executor_gap_since_previous']['yield_total_ns']==55
    assert wire_facts[1]['executor_take_clock_status']=='clock_or_order_mismatch'
    assert runner_module._B23_EXECUTOR_DISPATCH.current is None
    assert worker._reset_oracle_trace_state['remaining'] == 0

    gap = next(facts for event, facts in events
        if event == 'INGRESS_DDS_PUBLICATION_SEQUENCE_GAP')
    assert gap['missing_sequence_first'] == 220
    assert gap['missing_sequence_last'] == 220
    assert gap['source_stamp_ns'] == 2_210_000_000
    assert gap['received_timestamp_system_ns'] == 1_796_314_820_094_590_473
    assert len(delivered) == 2
    assert len([1 for name, _ in events if name == 'INGRESS_WIRE_RECEIVED']) == 2
    assert 'producer_timing' not in traces[0]['callback_stages']
    service_event = NS(info=NS(event_type=3, sequence_number=42,
        client_gid=bytes(range(16)), stamp=NS(sec=17, nanosec=29)))
    assert runner_module.ros_service_event_evidence(service_event, 987654) == {
        'service_event_type':3, 'service_event_name':'RESPONSE_RECEIVED',
        'sequence_number':42, 'client_gid_hex':bytes(range(16)).hex(),
        'stamp_sec':17, 'stamp_nanosec':29, 'received_steady_ns':987654}


def test_worker_imports_clock_for_world_control_service_introspection():
    tree = ast.parse(Path(runner_module.__file__).read_text())
    worker = next(node for node in tree.body
        if isinstance(node, ast.ClassDef) and node.name == 'TrainingWorkerIO')
    initializer = next(node for node in worker.body
        if isinstance(node, ast.FunctionDef) and node.name == '__init__')
    imports_clock = any(isinstance(node, ast.ImportFrom) and node.module == 'rclpy.clock'
        and any(alias.name == 'Clock' for alias in node.names)
        for node in ast.walk(initializer))
    creates_clock = any(isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
        and node.func.id == 'Clock' for node in ast.walk(initializer))
    assert imports_clock and creates_clock


def test_graph_undiscovered_ros_node_waits_without_binding_or_extending_deadline():
    value,clock=worker();events=[];bound=[]
    def endpoint(name):return NS(node_name=name,node_namespace='/',topic_type='actual/type',endpoint_gid=bytes(range(16)))
    cmd=endpoint('_NODE_NAME_UNKNOWN_');cmd.node_namespace='_NODE_NAMESPACE_UNKNOWN_'
    groups={'/cmd_vel':[cmd],'/mecanum/safety_state':[endpoint('safety_supervisor')],
        '/mecanum/local_training/safety_input':[endpoint('b23_coordinator_ingress')],
        '/mecanum/local_training/backend_state':[]}
    value.node.get_publishers_info_by_topic=lambda topic:groups[topic]
    value.emit=lambda event,facts:events.append((event,facts))
    value.ingress.bind_safety_publisher_gid=lambda gid:bound.append(gid)
    async def pause(seconds):
        assert not bound
        await clock.pause(seconds)
        cmd.node_name='final_twist_publisher';cmd.node_namespace='/'
    value.pause=pause
    asyncio.run(value.pin_graph(deadline_ns=clock.ns+5_000_000))
    assert bound==[bytes(range(16))] and clock.ns==1_002_000_000
    assert [name for name,_ in events]==['GRAPH_OBSERVATION','GRAPH_OBSERVATION','GRAPH_BOUND']
    cmd.node_name='_NODE_NAME_UNKNOWN_';cmd.node_namespace='_NODE_NAMESPACE_UNKNOWN_'
    bound.clear();value.pause=clock.pause
    deadline=clock.ns+5_000_000
    with pytest.raises(TimeoutError,match='source graph binding'):
        asyncio.run(value.pin_graph(deadline_ns=deadline))
    assert not bound and clock.ns==deadline


def test_graph_binding_waits_for_world_control_service_within_same_startup_deadline():
    value, clock = worker()
    events, bound, polls = [], [], []
    def endpoint(name):
        return NS(node_name=name, node_namespace='/', topic_type='actual/type',
            endpoint_gid=bytes(range(16)))
    groups = {
        '/cmd_vel':[endpoint('final_twist_publisher')],
        '/mecanum/safety_state':[endpoint('safety_supervisor')],
        '/mecanum/local_training/safety_input':[endpoint('b23_coordinator_ingress')],
        '/mecanum/local_training/backend_state':[],
    }
    value.node.get_publishers_info_by_topic = lambda topic: groups[topic]
    value.node.get_service_names_and_types = lambda: (
        [('/world/b2_training_arena/control', ['ros_gz_interfaces/srv/ControlWorld'])]
        if ready['value'] else [])
    value.emit = lambda event, facts: events.append((event, facts))
    value.ingress.bind_safety_publisher_gid = lambda gid: bound.append(gid)
    ready = {'value':False}
    value.world_client.service_is_ready = lambda: polls.append(clock.ns) or ready['value']
    async def pause(seconds):
        await clock.pause(seconds)
        if len(polls) == 2:
            ready['value'] = True
    value.pause = pause

    asyncio.run(value.pin_graph(deadline_ns=clock.ns + 5_000_000))

    assert len(polls) == 3, polls
    assert bound == [bytes(range(16))]
    observations = [facts for event, facts in events if event == 'GRAPH_OBSERVATION']
    assert [row['world_control_service_ready'] for row in observations] == [False, False, True]
    assert [row['world_control_service_discovery'] for row in observations] == [[], [], [
        {'name':'/world/b2_training_arena/control',
         'types':['ros_gz_interfaces/srv/ControlWorld']}]]
    assert events[-1][0] == 'GRAPH_BOUND'


def test_graph_service_not_ready_at_deadline_does_not_bind_publishers():
    value, clock = worker()
    bound = []
    def endpoint(name):
        return NS(node_name=name, node_namespace='/', topic_type='actual/type',
            endpoint_gid=bytes(range(16)))
    groups = {
        '/cmd_vel':[endpoint('final_twist_publisher')],
        '/mecanum/safety_state':[endpoint('safety_supervisor')],
        '/mecanum/local_training/safety_input':[endpoint('b23_coordinator_ingress')],
        '/mecanum/local_training/backend_state':[],
    }
    value.node.get_publishers_info_by_topic = lambda topic: groups[topic]
    value.node.get_service_names_and_types = lambda: []
    value.ingress.bind_safety_publisher_gid = lambda gid: bound.append(gid)
    value.world_client.service_is_ready = lambda: False
    deadline = clock.ns + 5_000_000
    with pytest.raises(TimeoutError, match='source graph binding'):
        asyncio.run(value.pin_graph(deadline_ns=deadline))
    assert not bound
    assert clock.ns == deadline


def test_subscription_keeps_actual_wire_before_decode_and_callback_failure():
    from nav_msgs.msg import Odometry
    from rclpy.serialization import serialize_message
    import hashlib
    value,clock=worker();events=[];seen=[]
    value.emit=lambda event,facts:events.append((event,facts))
    original=Odometry();original.header.frame_id='world';original.pose.pose.orientation.w=1.
    wire=serialize_message(original);info={'source_timestamp':123,'received_timestamp':456}
    def consumer(msg):
        seen.append(msg)
        assert events[-1][0]=='INGRESS_WIRE_RECEIVED'
        assert events[-1][1]['wire_bytes']==len(wire)
        assert events[-1][1]['wire_sha256']==hashlib.sha256(wire).hexdigest()
        assert 'wire_cdr_hex' not in events[-1][1]
        return 'actual-result'
    receive=value.observed_callback(Odometry,'/actual/oracle',consumer)
    assert receive(wire,info)=='actual-result' and seen==[original]
    assert events[0][1]['message_info']==info
    def reject(msg):raise ValueError('actual rejected sample')
    receive=value.observed_callback(Odometry,'/actual/oracle',reject)
    with pytest.raises(ValueError,match='actual rejected sample'):receive(wire,info)
    assert [x[0] for x in events][-2:]==['INGRESS_WIRE_RECEIVED','INGRESS_CALLBACK_ERROR']
    assert events[-1][1]['wire_sha256']==hashlib.sha256(wire).hexdigest()


def test_backend_status_omits_generic_wire_event_and_keeps_applied_join_hash(monkeypatch):
    from mecanum_nav_rl_interfaces.msg import SimulationContactState
    from rclpy.serialization import serialize_message
    import hashlib
    import time
    from types import SimpleNamespace

    value, _ = worker()
    value._r07c_restart_started_ns = None
    value.ingress = SimpleNamespace(r08_selected_application_sequence=None)
    events = []
    value.emit = lambda event, facts: events.append((event, facts))
    message = SimulationContactState()
    message.applied_receipt_valid = False
    wire = serialize_message(message)
    receive = value.observed_callback(
        SimulationContactState, '/mecanum/local_training/backend_state',
        lambda _message, **_kwargs: 'consumed')
    received_system_ns = time.time_ns()
    assert receive(wire, {'source_timestamp':received_system_ns-1,
        'received_timestamp':received_system_ns}) == 'consumed'
    assert not any(name == 'INGRESS_WIRE_RECEIVED' for name, _ in events)
    assert not any(name == 'R08_APPLIED_STATUS_CLOCK_JOIN' for name, _ in events)

    events.clear()
    message.applied_receipt_valid = True
    message.applied_final_publisher_instance_id = 123
    message.applied_final_publish_sequence = 9
    message.applied_physics_iteration = 42
    message.status_sequence = 77
    wire = serialize_message(message)
    value.ingress.r08_selected_application_sequence = 8
    receive = value.observed_callback(
        SimulationContactState, '/mecanum/local_training/backend_state',
        lambda _message, **_kwargs: 'consumed')
    received_system_ns = time.time_ns()
    assert receive(wire, {'source_timestamp':received_system_ns-1,
        'received_timestamp':received_system_ns}) == 'consumed'
    assert not any(name == 'R08_APPLIED_STATUS_CLOCK_JOIN' for name, _ in events)

    events.clear()
    value.ingress.r08_selected_application_sequence = 9
    receive = value.observed_callback(
        SimulationContactState, '/mecanum/local_training/backend_state',
        lambda _message, **_kwargs: 'consumed')
    received_system_ns = time.time_ns()
    assert receive(wire, {'source_timestamp':received_system_ns-1,
        'received_timestamp':received_system_ns}) == 'consumed'
    assert [name for name, _ in events] == [
        'B23_EXACT_INGRESS_CALLBACK', 'R08_APPLIED_STATUS_CLOCK_JOIN']
    exact = events[0][1]
    assert exact['source'] == 'backend_application'
    assert exact['publisher_instance_id'] == 123
    assert exact['final_publish_sequence'] == 9
    assert exact['source_stamp_ns'] == 0
    assert type(exact['dds_receive_steady_ns']) is int
    assert type(exact['callback_steady_ns']) is int
    assert exact['executor_thread_name']
    facts = events[1][1]
    assert facts['wire_bytes'] == len(wire)
    assert facts['wire_sha256'] == hashlib.sha256(wire).hexdigest()
    assert facts['source_system_ns'] == received_system_ns-1
    assert facts['dds_received_system_ns'] == received_system_ns


def test_delayed_backend_diagnostic_does_not_read_scheduler_state_on_ingress_thread(monkeypatch):
    from mecanum_nav_rl_interfaces.msg import SimulationContactState
    from rclpy.serialization import serialize_message

    value, _clock = worker()
    value._r07c_restart_started_ns = None
    value.ingress = NS(r08_selected_application_sequence=9,
        _oracles={}, _states={})
    events = []
    value.emit = lambda name, facts: events.append((name, facts))
    # Scheduler inspection reads several procfs/cgroup files and was measured
    # at 36-55 ms in the live callback. It must never run inline on the 100 Hz
    # exact status/oracle ingress path.
    monkeypatch.setattr(runner_module, 'worker_scheduler_snapshot',
        lambda: pytest.fail('scheduler snapshot ran synchronously in ingress'))
    monkeypatch.setattr(runner_module.time, 'time_ns', lambda: 1_100_000_000)

    status = SimulationContactState()
    status.applied_receipt_valid = True
    status.applied_final_publisher_instance_id = 123
    status.applied_final_publish_sequence = 9
    status.applied_physics_iteration = 42
    status.status_sequence = 77
    receive = value.observed_callback(SimulationContactState,
        '/mecanum/local_training/backend_state', lambda message, **_kwargs: message)
    result = receive(serialize_message(status), {
        'source_timestamp':1_078_000_000,
        'received_timestamp':1_079_000_000})

    assert result.status_sequence == 77
    exact = next(facts for name, facts in events
        if name == 'B23_EXACT_INGRESS_CALLBACK')
    assert exact['status_sequence'] == 77
    assert exact['physics_iteration'] == 42
    assert not any(name == 'B23_BACKEND_STATUS_CALLBACK_DELAY_THREAD_SNAPSHOT'
        for name, _ in events)


def test_future_receipt_drain_does_not_hold_queue_lock_while_processing_new_receipt(monkeypatch):
    from collections import deque
    from threading import Event, Thread
    from mecanum_nav_rl_interfaces.msg import FinalIssuedCommandReceipt
    from rclpy.serialization import serialize_message

    value, clock = worker()
    value._pending_future_receipts = deque()
    value._receipt_max_age_ns = 500_000_000
    value._future_receipt_dispatch_active = False
    ros_now = [clock.ns]
    value.ros_now = lambda: ros_now[0]
    deferred = Event()
    process_entered, release_process = Event(), Event()
    events, delivered = [], []
    def emit(name, facts):
        events.append((name, facts))
        if name == 'RECEIPT_CLOCK_CATCHUP_DEFERRED':
            deferred.set()
    value.emit = emit

    def prior_process(_message, _wire, _received_ns, **_kwargs):
        process_entered.set()
        if not release_process.wait(1):
            raise TimeoutError('test did not release prior receipt processing')
        delivered.append('prior')
    prior = (clock.ns, clock.ns, prior_process, object(), b'prior-wire')
    value._pending_future_receipts.append(prior)
    drain = Thread(target=value._deliver_future_receipts_after_clock)
    drain.start()
    assert process_entered.wait(.5)

    message = FinalIssuedCommandReceipt()
    message.header.frame_id = 'base_link'
    message.header.stamp.sec, message.header.stamp.nanosec = divmod(
        clock.ns + 10_000_000, 1_000_000_000)
    message.source = message.SOURCE_SAFE_STOP
    message.sequence = 2
    message.final_publish_sequence = 2
    receive = value.observed_callback(FinalIssuedCommandReceipt,
        '/mecanum/final_issued_command',
        lambda receipt, *, received_ns: delivered.append(
            ('later', receipt.final_publish_sequence, received_ns)))
    received_system_ns = runner_module.time.time_ns()
    incoming = Thread(target=lambda: receive(serialize_message(message), {
        'source_timestamp':received_system_ns,
        'received_timestamp':received_system_ns}))
    incoming.start()
    enqueued_while_processing = deferred.wait(.1)
    release_process.set()
    drain.join(1)
    incoming.join(1)

    assert enqueued_while_processing, 'new receipt callback blocked behind drain consumer'
    assert not drain.is_alive() and not incoming.is_alive()
    assert delivered[0] == 'prior'
    assert len(value._pending_future_receipts) == 1
    ros_now[0] = clock.ns + 10_000_000
    value._deliver_future_receipts_after_clock()
    assert [item[0] if isinstance(item, tuple) else item for item in delivered] == [
        'prior', 'later']
    assert not value._pending_future_receipts


def test_future_receipt_waits_for_owned_ros_clock_and_keeps_original_receive_age(monkeypatch):
    from collections import deque
    from mecanum_nav_rl_interfaces.msg import FinalIssuedCommandReceipt
    from rclpy.serialization import serialize_message

    value, clock = worker()
    value._pending_future_receipts = deque()
    value._receipt_max_age_ns = 500_000_000
    ros_now = [1_000_000_000]
    value.ros_now = lambda: ros_now[0]
    events, delivered = [], []
    value.emit = lambda name, facts: events.append((name, facts))

    message = FinalIssuedCommandReceipt()
    message.header.frame_id = 'base_link'
    message.header.stamp.sec, message.header.stamp.nanosec = 1, 10_000_000
    message.final_publish_sequence = 7
    wire = serialize_message(message)
    received_ns = clock.ns
    def consume(receipt, *, received_ns):
        delivered.append((receipt.final_publish_sequence, received_ns))
        return 'accepted'

    receive = value.observed_callback(FinalIssuedCommandReceipt,
        '/mecanum/final_issued_command', consume)
    assert receive(wire, raw_dds_message_info(monkeypatch)) is None
    assert delivered == [] and len(value._pending_future_receipts) == 1
    assert events[-1][0] == 'RECEIPT_CLOCK_CATCHUP_DEFERRED'
    assert events[-1][1]['received_steady_ns'] == received_ns

    ros_now[0] = 1_010_000_000
    value._deliver_future_receipts_after_clock()
    assert delivered == [(7, received_ns)]
    assert not value._pending_future_receipts


def test_receipt_after_future_receipt_stays_behind_it_until_fifo_drain(monkeypatch):
    """A caught-up newer receipt cannot overtake an older clock-deferred one."""
    from collections import deque
    from mecanum_nav_rl_interfaces.msg import FinalIssuedCommandReceipt
    from rclpy.serialization import serialize_message

    value, clock = worker()
    value._pending_future_receipts = deque()
    value._receipt_max_age_ns = 500_000_000
    value.fault_hooks = ()
    ros_now = [1_000_000_000]
    value.ros_now = lambda: ros_now[0]
    events, delivered = [], []
    value.emit = lambda name, facts: events.append((name, facts))

    def receipt(sequence, stamp_ns):
        message = FinalIssuedCommandReceipt()
        message.header.frame_id = 'base_link'
        message.header.stamp.sec, message.header.stamp.nanosec = divmod(stamp_ns, 1_000_000_000)
        message.final_publish_sequence = sequence
        return message

    def consume(message, *, received_ns):
        delivered.append((message.final_publish_sequence, received_ns))
        return message.final_publish_sequence

    receive = value.observed_callback(FinalIssuedCommandReceipt,
        '/mecanum/final_issued_command', consume)
    first = receipt(29, 1_010_000_000)
    first_received_ns = clock.ns
    dds_info = raw_dds_message_info(monkeypatch)
    assert receive(serialize_message(first), dds_info) is None
    assert delivered == [] and len(value._pending_future_receipts) == 1

    # The source clock catches up past receipt 30 before the pump drains 29.
    ros_now[0] = 1_020_000_000
    second = receipt(30, 1_020_000_000)
    second_received_ns = clock.ns
    assert receive(serialize_message(second), dds_info) is None
    assert delivered == [] and len(value._pending_future_receipts) == 2
    assert events[-1][0] == 'RECEIPT_CLOCK_CATCHUP_DEFERRED'
    assert events[-1][1]['reason'] == 'behind_prior_future_receipt'

    value._deliver_future_receipts_after_clock()
    assert delivered == [(29, first_received_ns), (30, second_received_ns)]
    assert not value._pending_future_receipts


def test_future_receipt_deferral_expires_at_original_freshness_budget(monkeypatch):
    from collections import deque
    from mecanum_nav_rl_interfaces.msg import FinalIssuedCommandReceipt
    from rclpy.serialization import serialize_message

    value, clock = worker()
    value._pending_future_receipts = deque()
    value._receipt_max_age_ns = 500_000_000
    value.ros_now = lambda: 1_000_000_000
    events = []
    value.emit = lambda name, facts: events.append((name, facts))
    message = FinalIssuedCommandReceipt()
    message.header.frame_id = 'base_link'
    message.header.stamp.sec, message.header.stamp.nanosec = 1, 10_000_000
    message.final_publish_sequence = 7
    receive = value.observed_callback(FinalIssuedCommandReceipt,
        '/mecanum/final_issued_command', lambda _msg, **_kwargs: pytest.fail('future receipt dispatched'))
    assert receive(serialize_message(message), raw_dds_message_info(monkeypatch)) is None
    clock.ns += 500_000_001
    with pytest.raises(TimeoutError, match='original B1 receipt freshness age'):
        value._deliver_future_receipts_after_clock()
    assert events[-1][0] == 'RECEIPT_CLOCK_CATCHUP_EXPIRED'


def test_r06c_withholds_receipt_only_from_b1_after_real_ingress_callback(monkeypatch):
    from collections import deque
    from threading import Lock
    from rclpy.serialization import serialize_message
    from mecanum_nav_rl_interfaces.msg import FinalIssuedCommandReceipt

    value, _clock = worker()
    events=[]
    value.emit=lambda event,facts:events.append((event,facts))
    value.fault_hooks={'hold_observation0_adjacent_receipt_until_reset_deadline'}
    value._r06c_hold_after_sequence=25
    value._r06c_reset_deadline_ns=15_000_000_000
    value._r06c_held_receipts=[]
    value.ros_now=lambda:1_000_000_000
    receipts=deque()
    receipt_views={}
    value.ingress=NS(lock=Lock(),receipts=receipts,_receipt_views=receipt_views)
    delivered=[]
    def production_receipt_consumer(message, *, received_ns):
        view=NS(final_publish_sequence=message.final_publish_sequence)
        with value.ingress.lock:
            receipts.append(view)
            receipt_views[view.final_publish_sequence]=view
        delivered.append(message.final_publish_sequence)
        return view

    message=FinalIssuedCommandReceipt()
    message.header.frame_id='base_link'
    message.header.stamp.sec=1
    message.source=message.SOURCE_SAFE_STOP
    message.final_publisher_instance_id=9
    message.final_publish_sequence=26
    wire=serialize_message(message)
    receive=value.observed_callback(FinalIssuedCommandReceipt,
        '/mecanum/final_issued_command',production_receipt_consumer)
    returned=receive(wire,raw_dds_message_info(monkeypatch))

    assert delivered==[26]
    assert returned is receipt_views[26]
    assert not receipts  # B1 selection cannot consume the withheld receipt.
    assert receipt_views[26] is returned  # Native application join remains live.
    assert events[-1][0]=='B23_R06C_OBSERVATION0_RECEIPT_WITHHELD_FROM_B1'
    assert events[-1][1]['wire_cdr_hex']==wire.hex()
    assert value._r06c_held_receipts[0]['final_publish_sequence']==26


def test_reset_physics_snapshot_profiles_busy_lock_and_releases_on_error(monkeypatch):
    class Lock:
        def __init__(self, busy): self.busy=busy; self.held=False
        def acquire(self, blocking=True):
            if not blocking and self.busy: return False
            assert not self.held
            self.held=True
            return True
        def release(self):
            assert self.held
            self.held=False

    events=[]
    captures=[]
    monkeypatch.setattr(runner_module,'worker_thread_identity_snapshot',
        lambda **kwargs: captures.append(kwargs) or ['snapshot'])
    state={}
    clock=iter(range(100,200))
    def emit(name,facts):
        assert not ingress.lock.held
        events.append((name,facts))
    ingress=NS(lock=Lock(True),physics_pairs=[1,2])
    snapshot=lambda:runner_module.reset_physics_pair_snapshot(
        ingress,now_ns=lambda:next(clock),emit=emit,profile=state)
    assert snapshot()==(1,2)
    assert snapshot()==(1,2)
    assert len(captures)==1 and len(events)==2
    assert events[0][1]['stack_capture_once']==['snapshot']
    assert events[1][1]['stack_capture_once'] is None
    ingress.lock=Lock(False)
    assert snapshot()==(1,2)
    assert len(events)==2 and not ingress.lock.held
    class Broken:
        def __iter__(self): raise RuntimeError('snapshot failed')
    ingress.physics_pairs=Broken()
    with pytest.raises(RuntimeError,match='snapshot failed'):
        snapshot()
    assert not ingress.lock.held


def test_reset_prescan_batch_never_skips_first_eligible_or_invalid_pair():
    from collections import deque
    pairs=deque(NS(iteration=i,stamp_ns=i*10,oracle_received_steady_ns=99,
        backend_received_steady_ns=98) for i in range(1,8))
    events=[]
    snapshot=tuple(pairs)
    # A pair received after the snapshot remains visible to the next poll.
    first=NS(iteration=8,stamp_ns=80,oracle_received_steady_ns=100,
        backend_received_steady_ns=100)
    pairs.append(first)
    find=lambda data,last:runner_module.first_post_scan_physics_pair(data,last=last,
        scan_received_ns=100,now_ns=lambda:101,emit=lambda name,facts:events.append((name,facts)),
        check=lambda:None,deadline_ns=200)
    selected,last=find(snapshot,0)
    assert selected is None and last==7
    assert [facts['iteration'] for _,facts in events]==list(range(1,8))
    later=NS(iteration=9,stamp_ns=90,oracle_received_steady_ns=101,
        backend_received_steady_ns=101)
    pairs.append(later)
    selected,last=find(tuple(pairs),last)
    assert selected is first and last==7
    # Invalid receive metadata is passed to the validator, never discarded.
    invalid=NS(iteration=8,stamp_ns=80,oracle_received_steady_ns=None,
        backend_received_steady_ns=100)
    selected,last=find((invalid,later),7)
    assert selected is invalid and last==7
    with pytest.raises(TimeoutError,match='observation completed late'):
        runner_module.first_post_scan_physics_pair((first,),last=7,scan_received_ns=100,
            now_ns=lambda:200,emit=lambda *_:None,check=lambda:None,deadline_ns=200)
    with pytest.raises(RuntimeError,match='stop requested'):
        runner_module.first_post_scan_physics_pair((first,),last=7,scan_received_ns=100,
            now_ns=lambda:101,emit=lambda *_:None,
            check=lambda:(_ for _ in ()).throw(RuntimeError('stop requested')),deadline_ns=200)


def test_physics_pair_notifier_only_wakes_during_real_reset_wait():
    async def exercise():
        io = object.__new__(TrainingWorkerIO)
        io.now = time.monotonic_ns
        io.pause = asyncio.sleep
        io.deadline_ns = io.now() + 1_000_000_000
        io.check = lambda **_kwargs: None
        io.emit = lambda *_args: None
        io._physics_pair_event = asyncio.Event()
        loop = asyncio.get_running_loop()
        calls = []
        def record_wake(callback):
            calls.append(callback)
            return loop.call_soon_threadsafe(callback)
        io._policy_input_loop = NS(call_soon_threadsafe=record_wake)
        first, second = NS(iteration=1), NS(iteration=2)
        retained = [first]
        selected = await io.until(lambda: retained[-1], deadline_ns=io.deadline_ns,
            phase='fresh reset physics pair')
        assert selected is first
        # Cặp được giữ giữa hai lần until, giống cửa sổ validator đang xử lý.
        retained.append(second)
        io._notify_physics_pair_waiter(2, 20)
        assert calls == []
        selected = await io.until(lambda: retained[-1], deadline_ns=io.deadline_ns,
            phase='fresh reset physics pair')
        assert selected is second
        assert calls == []
        # Wake cross-thread vẫn cần thiết khi predicate chưa có pair mới.
        task = asyncio.create_task(io.until(lambda: retained[-1] if len(retained) > 2 else None,
            deadline_ns=io.deadline_ns, phase='fresh reset physics pair'))
        await asyncio.sleep(0)
        third = NS(iteration=3)
        def produce():
            retained.append(third)
            io._notify_physics_pair_waiter(3, 30)
        thread = threading.Thread(target=produce)
        thread.start()
        thread.join()
        assert await task is third
        assert len(calls) == 1
    asyncio.run(exercise())


def test_reset_physics_wait_rechecks_clear_race_thread_wakeup_deadline_and_cancel():
    async def exercise():
        io=object.__new__(TrainingWorkerIO)
        io.now=time.monotonic_ns
        io.pause=asyncio.sleep
        io.deadline_ns=io.now()+1_000_000_000
        io.check=lambda **_kwargs:None
        events=[]
        io.emit=lambda event,facts:events.append((event,facts))
        io._reset_wake_trace_state={'lock':threading.Lock(),'remaining':1,
            'wait_remaining':8,'next_id':0,'records':[]}
        io._policy_input_loop=asyncio.get_running_loop()
        retained=[]
        expected=NS(iteration=3)
        class ClearRace:
            def clear(self): retained.append(expected)
            async def wait(self): pytest.fail('clear race must recheck retained pair')
        io._physics_pair_event=ClearRace()
        predicate=lambda:retained[0] if retained else None
        result=await io.until(predicate,deadline_ns=io.deadline_ns,phase='fresh reset physics pair')
        assert result is expected

        retained.clear()
        io._physics_pair_event=asyncio.Event()
        def produce():
            retained.append(expected)
            io._notify_physics_pair_waiter(3, 100)
        task=asyncio.create_task(io.until(predicate,deadline_ns=io.deadline_ns,
            phase='fresh reset physics pair'))
        await asyncio.sleep(0)
        thread=threading.Thread(target=produce)
        thread.start(); thread.join()
        result=await task
        assert result is expected
        wakes=[facts for event,facts in events if event=='RESET_PHYSICS_WAKE_TRACE']
        assert len(wakes)==1 and wakes[0]['remaining']==0
        assert wakes[0]['records'][0]['wake_id']==1
        wake=wakes[0]['records'][0]
        assert wake['iteration']==3 and wake['stamp_ns']==100
        assert wake['enqueue_ns'] <= wake['loop_set_ns'] <= wakes[0]['wait_completed_ns']

        retained.clear()
        io._physics_pair_event=asyncio.Event()
        with pytest.raises(TimeoutError,match='deadline expired'):
            await io.until(predicate,deadline_ns=io.now()+8_000_000,phase='fresh reset physics pair')
        assert io._physics_pair_waiters == 0
        task=asyncio.create_task(io.until(predicate,deadline_ns=io.deadline_ns,
            phase='fresh reset physics pair'))
        await asyncio.sleep(0)
        task.cancel()
        with pytest.raises(asyncio.CancelledError): await task
        assert io._physics_pair_waiters == 0
    asyncio.run(exercise())


def test_reset_physics_event_wakeup_does_not_hide_measurement_gap():
    from nav_msgs.msg import Odometry
    from mecanum_nav_rl_interfaces.msg import SimulationContactState
    from rclpy.serialization import serialize_message
    from mecanum_nav_rl.simulation.local_training_reset import LocalTrainingResetAdapter

    async def exercise():
        io=object.__new__(TrainingWorkerIO)
        io.now=time.monotonic_ns; io.pause=asyncio.sleep
        io.deadline_ns=io.now()+1_000_000_000
        io.check=lambda **_kwargs:None; io.emit=lambda *_args:None
        io._policy_input_loop=asyncio.get_running_loop(); io._physics_pair_event=asyncio.Event()
        io.ros_now=lambda:2_000_000_000
        io.ingress=NS(physics_pairs=[],profile={'reset_footprint_clearance_expansion_m':0.0})
        io.fresh_reset_scan=lambda **_kwargs:NS(stamp_ns=1_000_000_000,received_steady_ns=0)
        io.scan_clearance=lambda **_kwargs:2.0
        io._r06b_measurement_fault=None; io.fault_hooks=()
        adapter=object.__new__(LocalTrainingResetAdapter)
        adapter._expected_session_id='reset-test'; adapter._expected_config_hash='a'*64
        adapter._expected_backend_instance_id=9; adapter._expected_episode_generation=1
        adapter._expected_reset_epoch=1; adapter._expected_runtime_generation=1
        adapter._oracle_max_age_ns=None; adapter._monotonic=time.monotonic
        adapter._validation_trace=None

        def pair(iteration):
            now=io.now(); stamp=1_000_000_000+iteration*10_000_000
            oracle=Odometry(); oracle.pose.pose.orientation.w=1.0
            state=SimulationContactState(); state.session_id='reset-test'; state.config_hash='a'*64
            state.backend_instance_id=9; state.episode_generation=state.reset_epoch=state.runtime_generation=1
            state.contact_source_healthy=True; state.coverage_complete=True
            state.required_collision_mask=state.observed_collision_mask=1
            return NS(iteration=iteration,stamp_ns=stamp,oracle_bytes=serialize_message(oracle),
                backend_bytes=serialize_message(state),oracle_received_steady_ns=now,backend_received_steady_ns=now)

        async def producer():
            await asyncio.sleep(.005)
            for iteration in (1,3):
                actual=pair(iteration)
                io.ingress.physics_pairs.append(actual)
                io._notify_physics_pair_waiter(actual.iteration, actual.stamp_ns)
                await asyncio.sleep(.005)
        task=asyncio.create_task(producer())
        try:
            with pytest.raises(ValueError,match='missing physics iteration'):
                await adapter._collect_window_async(io.measurements(deadline_ns=io.deadline_ns,after_iteration=0),
                    deadline=time.monotonic()+.5,after_steady_s=time.monotonic()-1)
        finally:
            await task
    asyncio.run(exercise())


def test_reset_measurements_wait_for_scan_with_original_deadline():
    value, clock=worker()
    value.ingress.scans={}
    value.ingress.lifecycle=NS(barrier_stamp=NS(sec=0,nanosec=90))
    value.ingress.profile={"scan_max_age_ms":500}
    value.ingress.scan_reset_stamp_ns=90
    value.ingress.physics_pairs=[]
    value.ros_now=lambda:100
    async def consume():
        async for _ in value.measurements(deadline_ns=clock.ns+5_000_000,after_iteration=0):
            pytest.fail('measurement requires actual physics pair')
    with pytest.raises(TimeoutError,match='fresh reset scan'):
        asyncio.run(consume())
    assert clock.ns==1_005_000_000


@pytest.mark.parametrize('pre_scan_count', [1, 7])
def test_reset_measurements_start_after_fresh_scan_watermark_not_stale_backlog(pre_scan_count):
    from nav_msgs.msg import Odometry
    from mecanum_nav_rl_interfaces.msg import SimulationContactState
    from rclpy.serialization import serialize_message

    class Clock:
        def __init__(self): self.steady=10_000_000_000; self.ros=1_100_000_000
    clock=Clock()
    value=TrainingWorkerIO.__new__(TrainingWorkerIO)
    value.now=lambda:clock.steady
    value.ros_now=lambda:clock.ros
    value.deadline_ns=clock.steady+2_000_000_000
    value.stop_requested=False; value.abort_requested=None; value.pump_error=None
    value.expected_paused=False; value.last_clock_ns=clock.ros
    value.last_clock_advance_ns=clock.steady
    value.fault_hooks=()
    value._r06b_measurement_fault=None
    value.ingress=NS(fault=None,backend_state=None,lifecycle=NS(
        barrier_stamp=NS(sec=1,nanosec=0)),scan_reset_stamp_ns=1_000_000_000,
        profile={'scan_max_age_ms':250,'reset_footprint_clearance_expansion_m':0.0},scans={})
    value.events=[]
    value.emit=lambda event,facts:value.events.append((event,facts))
    clearance_delays=[]
    def scan_clearance(**_kwargs):
        # Exercise the production diagnostic without changing the sample.
        if not clearance_delays:
            clearance_delays.append(clock.steady)
            clock.steady+=12_000_000
        return 2.0
    value.scan_clearance=scan_clearance

    def pair(iteration, stamp_ns, received_ns, *, oracle_received_ns=None):
        oracle=Odometry(); oracle.header.frame_id='world'; oracle.child_frame_id='base_link'
        oracle.header.stamp.sec,oracle.header.stamp.nanosec=divmod(stamp_ns,1_000_000_000)
        oracle.pose.pose.position.z=0.066; oracle.pose.pose.orientation.w=1.0
        status=SimulationContactState(); status.header.frame_id='b2_training_arena'
        status.header.stamp.sec,status.header.stamp.nanosec=divmod(stamp_ns,1_000_000_000)
        status.session_id='reset-scan-test'; status.config_hash='a'*64
        status.backend_instance_id=9; status.reset_epoch=1
        status.episode_generation=1; status.runtime_generation=1
        status.physics_iteration=iteration; status.contact_source_healthy=True
        status.coverage_complete=True; status.required_collision_mask=1
        status.observed_collision_mask=1
        return NS(iteration=iteration,stamp_ns=stamp_ns,
            oracle_bytes=serialize_message(oracle),backend_bytes=serialize_message(status),
            oracle_received_steady_ns=(received_ns if oracle_received_ns is None else oracle_received_ns),
            backend_received_steady_ns=received_ns)

    # These exact pairs accumulated while the reset waited for a fresh scan.
    value.ingress.physics_pairs=[pair(i,1_000_000_000+i*10_000_000,clock.steady-1_000_000_000)
        for i in range(1,11)]
    scan=NS(stamp_ns=1_050_000_000,received_steady_ns=clock.steady,message_bytes=b'scan')
    value.ingress.scans[1_050_000_000]=scan
    produced=[]
    async def pause(seconds):
        clock.steady+=round(seconds*1_000_000_000)
        clock.ros+=round(seconds*1_000_000_000)
        count = pre_scan_count + 1 if not produced else 1
        for _ in range(count):
            if len(produced)>=pre_scan_count+21: break
            index = len(produced)
            iteration=11+index
            produced.append(pair(iteration,1_100_000_000+index*10_000_000,clock.steady,
                oracle_received_ns=(scan.received_steady_ns-1 if index<pre_scan_count else None)))
            value.ingress.physics_pairs.append(produced[-1])
    value.pause=pause

    async def collect():
        samples=[]
        async for sample in value.measurements(
                deadline_ns=value.deadline_ns,after_iteration=0):
            samples.append(sample)
            if len(samples)==1:
                clock.steady+=3_000_000
            if len(samples)==21: break
        return samples

    samples=asyncio.run(collect())
    assert [sample.iteration for sample in samples]==list(range(11+pre_scan_count,32+pre_scan_count))
    assert samples[0].oracle_receive_steady_ns==samples[0].receive_steady_ns
    assert all(clock.steady-s.oracle_receive_steady_ns<=250_000_000 for s in samples)
    assert [s.stamp_ns for s in samples]==list(range(1_100_000_000+pre_scan_count*10_000_000,
        1_310_000_000+pre_scan_count*10_000_000,10_000_000))
    event=dict(value.events)['RESET_PHYSICS_BASELINE_AFTER_SCAN']
    assert event['scan_stamp_ns']==1_050_000_000
    assert event['latest_pre_window_iteration']==10
    assert event['discarded_pair_count']==10
    discarded=[facts for name,facts in value.events
        if name=='RESET_PRE_SCAN_ORACLE_PAIR_DISCARDED']
    assert len(discarded)==pre_scan_count
    assert discarded[0]['iteration']==11
    assert discarded[0]['stamp_ns']==1_100_000_000
    assert discarded[0]['oracle_received_steady_ns']==scan.received_steady_ns-1
    assert discarded[0]['backend_received_steady_ns']>scan.received_steady_ns
    assert discarded[0]['scan_received_steady_ns']==scan.received_steady_ns
    assert discarded[0]['steady_ns']==discarded[0]['backend_received_steady_ns']
    timing=[facts for name,facts in value.events if name=='RESET_MEASUREMENT']
    assert len(timing)==21
    assert timing[0]['iteration']==11+pre_scan_count
    assert timing[0]['clearance_completed_ns']-timing[0]['decode_completed_ns']==12_000_000
    assert timing[0]['previous_yield_ns'] is None
    assert timing[1]['join_started_ns']-timing[1]['previous_yield_ns']==3_000_000
    for row in timing:
        assert (row['join_started_ns']<=row['join_completed_ns']
            <=row['decode_completed_ns']<=row['clearance_completed_ns']<=row['steady_ns'])
    profiles=[facts for name,facts in value.events if name=='RESET_PHYSICS_JOIN_PROFILE']
    assert [row['iteration'] for row in profiles]==list(range(11+pre_scan_count,32+pre_scan_count))
    assert all(row['polls']>=1 and row['check_ns']>=0 and row['predicate_ns']>=0
        and row['pause_ns']>=0 and row['thread_cpu_ns']>=0 for row in profiles)


def test_reset_measurements_do_not_fall_back_to_stale_pairs_if_fresh_pair_absent():
    from nav_msgs.msg import Odometry
    from mecanum_nav_rl_interfaces.msg import SimulationContactState
    from rclpy.serialization import serialize_message

    clock=NS(steady=10_000_000_000,ros=1_100_000_000)
    value=TrainingWorkerIO.__new__(TrainingWorkerIO)
    value.now=lambda:clock.steady; value.ros_now=lambda:clock.ros
    value.deadline_ns=clock.steady+20_000_000
    value.stop_requested=False; value.abort_requested=None; value.pump_error=None
    value.expected_paused=False; value.last_clock_ns=clock.ros
    value.last_clock_advance_ns=clock.steady
    value.ingress=NS(fault=None,backend_state=None,lifecycle=NS(
        barrier_stamp=NS(sec=1,nanosec=0)),scan_reset_stamp_ns=1_000_000_000,
        profile={'scan_max_age_ms':250,'reset_footprint_clearance_expansion_m':0.0},scans={})
    value.emit=lambda _event,_facts:None
    value.scan_clearance=lambda **_kwargs:2.0
    pairs=[]
    for i in range(1,11):
        oracle=Odometry(); oracle.header.frame_id='world'; oracle.child_frame_id='base_link'
        stamp=1_000_000_000+i*10_000_000
        oracle.header.stamp.sec,oracle.header.stamp.nanosec=divmod(stamp,1_000_000_000)
        status=SimulationContactState(); status.header.frame_id='b2_training_arena'
        status.header.stamp=oracle.header.stamp; status.physics_iteration=i
        status.session_id='reset-scan-test'; status.config_hash='a'*64; status.backend_instance_id=9
        status.reset_epoch=1; status.episode_generation=1; status.runtime_generation=1
        pairs.append(NS(iteration=i,stamp_ns=stamp,oracle_bytes=serialize_message(oracle),
            backend_bytes=serialize_message(status),oracle_received_steady_ns=clock.steady-1_000_000_000,
            backend_received_steady_ns=clock.steady-1_000_000_000))
    value.ingress.physics_pairs=pairs
    value.ingress.scans[1_050_000_000]=NS(stamp_ns=1_050_000_000,
        received_steady_ns=clock.steady,message_bytes=b'scan')
    async def pause(seconds):
        clock.steady+=round(seconds*1_000_000_000); clock.ros+=round(seconds*1_000_000_000)
    value.pause=pause
    async def consume():
        async for _ in value.measurements(deadline_ns=value.deadline_ns,after_iteration=0):
            pytest.fail('stale buffered physics pair must not be used')
    with pytest.raises(TimeoutError,match='fresh reset physics pair'):
        asyncio.run(consume())


def test_reset_scan_rejects_old_delayed_and_stale_samples():
    value,clock=worker()
    value.ingress.lifecycle=NS(barrier_stamp=NS(sec=1,nanosec=0))
    value.ingress.profile={'scan_max_age_ms':100}
    value.ingress.scan_reset_stamp_ns=1_001_000_000
    value.ingress.scans={999_999_999:NS(received_steady_ns=clock.ns)}
    assert value.fresh_reset_scan(now_ros_ns=1_010_000_000,now_steady_ns=clock.ns) is None
    value.ingress.scans[1_001_000_000]=NS(received_steady_ns=clock.ns)
    assert value.fresh_reset_scan(now_ros_ns=1_010_000_000,now_steady_ns=clock.ns) is None
    value.ingress.scans[1_001_000_001]=NS(received_steady_ns=clock.ns-200_000_000)
    assert value.fresh_reset_scan(now_ros_ns=1_010_000_000,now_steady_ns=clock.ns) is None
    fresh=NS(received_steady_ns=clock.ns)
    value.ingress.scans[1_002_000_000]=fresh
    assert value.fresh_reset_scan(now_ros_ns=1_010_000_000,now_steady_ns=clock.ns) is fresh
    later=NS(received_steady_ns=clock.ns)
    value.ingress.scans[1_009_000_000]=later
    assert value.fresh_reset_scan(now_ros_ns=1_010_000_000,now_steady_ns=clock.ns,
        at_or_before_ns=1_005_000_000) is fresh


def test_observation0_handoff_rejects_pre_reset_scan_until_deadline():
    from mecanum_nav_rl_interfaces.msg import LocalTrainingSafetyInput
    value,clock=worker();calls=[]
    value.ros_now=lambda:100
    value.ingress.lifecycle=NS(barrier_stamp=NS(sec=0,nanosec=90))
    value.ingress.scan_reset_stamp_ns=95
    value.ingress.profile={'scan_max_age_ms':500}
    value.ingress.scans={95:NS(stamp_ns=95,received_steady_ns=clock.ns)}
    value.ingress.admission_state=LocalTrainingSafetyInput.ADMISSION_INHIBITED
    value.ingress.confirm_observation0=lambda ack:calls.append('confirmed')
    b1=NS(commit_observation0=lambda cutoff:calls.append('committed'))
    with pytest.raises(TimeoutError,match='observation0 did not confirm'):
        asyncio.run(value.commit_and_confirm_observation0(b1,deadline_ns=clock.ns+5_000_000))
    assert calls==[] and value.ingress.admission_state==LocalTrainingSafetyInput.ADMISSION_INHIBITED


def test_observation0_handoff_uses_fresh_scan_after_zero_anchor():
    from mecanum_nav_rl_interfaces.msg import LocalTrainingSafetyInput
    from mecanum_nav_rl_interfaces.srv import LocalTrainingBackendControl as Control
    from mecanum_nav_rl.runtime_simulation import local_training_coordinator

    value,clock=worker(); calls=[]; ack=NS(request_bytes=b'confirm-request',response_bytes=b'confirm-response')
    value.ros_now=lambda:1_010_000_000
    value.ingress.lifecycle=NS(barrier_stamp=NS(sec=0,nanosec=90))
    value.ingress.scan_reset_stamp_ns=95
    value.ingress.profile={'scan_max_age_ms':500}
    fresh=NS(stamp_ns=1_000_000_000,received_steady_ns=clock.ns)
    value.ingress.scans={fresh.stamp_ns:fresh}
    value.ingress.admission_state=LocalTrainingSafetyInput.ADMISSION_INHIBITED
    value.final=NS(publisher_instance_id=33)
    value.ingress.confirm_observation0=lambda result:calls.append(('confirmed',result))
    receipt=NS(final_publish_sequence=27,final_publisher_instance_id=33,receipt_key=('p',27))
    adjacent=NS(final_publish_sequence=28,final_publisher_instance_id=33,receipt_key=('p',28))
    selection=NS(receipt=receipt,adjacent_receipt=adjacent)
    b1=NS(preview_observation0_selection=lambda cutoff:selection,
        _prove_application=lambda _receipt, _cutoff:{'iteration':9,'stamp_ns':1_090_000_000},
        commit_observation0=lambda cutoff, **kwargs:(calls.append(('committed',cutoff,kwargs)) or ('observation0',selection)))
    value.native_adjacent_boundary_application=lambda _selection, _cutoff:{'iteration':10,'stamp_ns':1_120_000_000}
    async def transact(operation,**kwargs):
        calls.append(('control',operation,kwargs['observation0_cutoff']))
        return ack
    value.control=NS(transact=transact)
    original=local_training_coordinator.lifecycle_request_fields
    local_training_coordinator.lifecycle_request_fields=lambda _snapshot:{}
    try:
        result,cutoff=asyncio.run(value.commit_and_confirm_observation0(
            b1,deadline_ns=clock.ns+5_000_000,
            zero_receipt=NS(applied_sim_stamp_ns=990_000_000)))
    finally:
        local_training_coordinator.lifecycle_request_fields=original

    assert result=='observation0' and cutoff==fresh.stamp_ns, calls
    assert calls[0][0:2]==('committed',fresh.stamp_ns), calls
    assert calls[0][2]['expected_selection_keys']==(receipt.receipt_key,adjacent.receipt_key)
    assert calls[1][0]=='control' and calls[1][1]==Control.Request.OP_CONFIRM_OBSERVATION0, calls
    assert calls[2]==('confirmed',ack), calls
    assert value.ingress.admission_state==LocalTrainingSafetyInput.ADMISSION_INHIBITED


def test_observation0_waits_for_native_adjacent_receipt_application_before_b1_commit():
    import threading
    from builtin_interfaces.msg import Time
    from mecanum_nav_rl_interfaces.msg import LocalTrainingSafetyInput, SimulationContactState
    from mecanum_nav_rl_interfaces.srv import LocalTrainingBackendControl as Control
    from mecanum_nav_rl.runtime_simulation import local_training_coordinator
    from rclpy.serialization import serialize_message

    value, clock = worker()
    cutoff = 1_100_000_000
    adjacent_stamp = 1_120_000_000
    value.ros_now = lambda: 1_200_000_000
    value.ingress.lifecycle = NS(barrier_stamp=Time(sec=0, nanosec=900_000_000))
    value.ingress.scan_reset_stamp_ns = 900_000_000
    value.ingress.profile = {'scan_max_age_ms': 500}
    scan = NS(stamp_ns=cutoff, received_steady_ns=clock.ns)
    value.ingress.scans = {cutoff: scan}
    value.ingress.admission_state = LocalTrainingSafetyInput.ADMISSION_INHIBITED
    value.ingress.lock = threading.Lock()
    value.ingress._application_bytes = {}
    value.final = NS(publisher_instance_id=55)
    receipt = NS(receipt_key=('session', 8), final_publish_sequence=8,
        final_publisher_instance_id=55)
    adjacent = NS(receipt_key=('session', 9), final_publish_sequence=9,
        final_publisher_instance_id=55)
    selection = NS(receipt=receipt, adjacent_receipt=adjacent)
    commit_calls, control_calls, confirmations, events = [], [], [], []

    def commit(selected_cutoff, *, expected_selection_keys=None):
        assert 9 in value.ingress._application_bytes, 'B1 commit preceded native application'
        commit_calls.append((selected_cutoff, expected_selection_keys))
        return 'observation0', selection

    b1 = NS(preview_observation0_selection=lambda selected_cutoff:selection,
        _prove_application=lambda _receipt, _cutoff:{'iteration':11,'stamp_ns':1_090_000_000},
        commit_observation0=commit)
    value.ingress.confirm_observation0 = lambda ack: confirmations.append(ack)
    value.emit = lambda name, fields: events.append((name, fields))
    async def transact(operation, **fields):
        control_calls.append((operation, fields['selected_zero_final_publish_sequence'],
            fields['adjacent_boundary_final_publish_sequence']))
        return 'confirm-ack'
    value.control = NS(transact=transact)

    status = SimulationContactState()
    status.applied_receipt_valid = True
    status.local_zero_override = False
    status.applied_final_publisher_instance_id = 55
    status.applied_final_publish_sequence = 9
    status.applied_physics_iteration = 12
    status.physics_iteration = 12
    status.applied_sim_stamp = Time(sec=1, nanosec=120_000_000)
    status.header.stamp = Time(sec=1, nanosec=120_000_000)
    raw_application = serialize_message(status)
    pause_calls = []
    async def pause(seconds):
        pause_calls.append(seconds)
        await clock.pause(seconds)
        value.ingress._application_bytes[9] = raw_application
    value.pause = pause
    original = local_training_coordinator.lifecycle_request_fields
    local_training_coordinator.lifecycle_request_fields = lambda _snapshot:{}
    try:
        result, selected_cutoff = asyncio.run(value.commit_and_confirm_observation0(
            b1, deadline_ns=clock.ns + 20_000_000,
            zero_receipt=NS(applied_sim_stamp_ns=1_000_000_000)))
    finally:
        local_training_coordinator.lifecycle_request_fields = original

    assert result == 'observation0' and selected_cutoff == cutoff
    assert len(pause_calls) == 1, 'caller must wait after receipt publication until native application'
    assert commit_calls == [(cutoff, (receipt.receipt_key, adjacent.receipt_key))]
    assert control_calls == [(Control.Request.OP_CONFIRM_OBSERVATION0, 8, 9)]
    assert confirmations == ['confirm-ack']
    deferred = [fields for name, fields in events if name == 'RESET_ADJACENT_BOUNDARY_DEFERRED']
    applied = [fields for name, fields in events if name == 'RESET_ADJACENT_BOUNDARY_NATIVE_APPLIED']
    assert len(deferred) == len(applied) == 1
    assert deferred[0]['adjacent_publish_sequence'] == applied[0]['adjacent_publish_sequence'] == 9
    assert applied[0]['application_iteration'] == 12
    assert applied[0]['application_stamp_ns'] == adjacent_stamp


def test_observation0_handoff_rejects_scan_before_zero_anchor():
    from mecanum_nav_rl_interfaces.msg import LocalTrainingSafetyInput
    value,clock=worker()
    value.ros_now=lambda:1_010_000_000
    value.ingress.lifecycle=NS(barrier_stamp=NS(sec=0,nanosec=90))
    value.ingress.scan_reset_stamp_ns=95
    value.ingress.profile={'scan_max_age_ms':500}
    value.ingress.scans={980_000_000:NS(stamp_ns=980_000_000,received_steady_ns=clock.ns)}
    value.ingress.admission_state=LocalTrainingSafetyInput.ADMISSION_INHIBITED
    value.ingress.confirm_observation0=lambda _ack:pytest.fail('pre-anchor scan cannot confirm')
    b1=NS(preview_observation0_selection=lambda _cutoff:pytest.fail('pre-anchor scan cannot preview'),
        commit_observation0=lambda _cutoff, **_kwargs:pytest.fail('pre-anchor scan cannot commit'))
    with pytest.raises(TimeoutError,match='observation0 did not confirm'):
        asyncio.run(value.commit_and_confirm_observation0(
            b1,deadline_ns=clock.ns+5_000_000,
            zero_receipt=NS(applied_sim_stamp_ns=990_000_000)))
    assert value.ingress.admission_state==LocalTrainingSafetyInput.ADMISSION_INHIBITED


def test_observation0_aligns_safe_stop_receipt_away_from_scan_cutoff():
    from collections import deque
    from builtin_interfaces.msg import Time
    from mecanum_nav_rl.core.issued_command_cutoff import (
        IssuedCommandReceiptView, ReceiptSource, ReceiptStreamBinding,
        CutoffStatus, select_reset_zero_at_cutoff,
    )
    from mecanum_nav_rl.core.lifecycle_types import EpisodeLifecycleIdentity
    from mecanum_nav_rl_interfaces.msg import (
        CommandEnvelope, LocalTrainingSafetyInput, SimulationContactState,
    )
    from mecanum_nav_rl_interfaces.srv import LocalTrainingBackendControl as Control
    from mecanum_nav_rl.runtime_simulation import local_training_coordinator
    from mecanum_nav_rl.runtime_simulation.local_training_coordinator import B1SnapshotPending
    from rclpy.serialization import serialize_message

    value, clock = worker()
    value.deadline_ns = clock.ns + 1_000_000_000
    ros_ns = [1_090_000_000]
    value.ros_now = lambda: ros_ns[0]
    lifecycle = NS(episode_generation=1, reset_epoch=2, runtime_generation=3,
        barrier_stamp=Time(sec=0, nanosec=800_000_000))
    value.ingress.lifecycle = lifecycle
    value.ingress.scan_reset_stamp_ns = 800_000_000
    value.ingress.profile = {'scan_max_age_ms': 500, 'safety_period_ms': 20,
        'final_command_timeout_ms': 100}
    value.ingress.scans = {
        900_000_000: NS(stamp_ns=900_000_000, received_steady_ns=clock.ns),
        1_000_000_000: NS(stamp_ns=1_000_000_000, received_steady_ns=clock.ns),
    }
    value.ingress.admission_state = LocalTrainingSafetyInput.ADMISSION_INHIBITED
    value.ingress.last_published_admission_state = LocalTrainingSafetyInput.ADMISSION_INHIBITED
    value.ingress.fault = None
    value.ingress.backend_state = NS(fault_flags=0)
    value.ingress.receipts = deque()
    identity = EpisodeLifecycleIdentity(1, 2, 3)
    receipt = NS(source=ReceiptSource.SAFE_STOP, lifecycle=identity,
        publish_stamp_ns=1_080_000_000, final_publisher_instance_id=55,
        final_publish_sequence=8, final_command=(0.0, 0.0, 0.0),
        received_steady_ns=clock.ns)
    value.ingress.receipts.append(receipt)
    status = SimulationContactState()
    status.applied_receipt_valid = True
    status.local_zero_override = False
    status.applied_final_publisher_instance_id = 55
    status.applied_final_publish_sequence = 8
    status.applied_physics_iteration = 9
    status.applied_sim_stamp = Time(sec=1, nanosec=90_000_000)
    value.ingress.physics_pairs = [NS(stamp_ns=1_090_000_000, iteration=9,
        backend_bytes=serialize_message(status))]

    stream_history, events = [], []
    alignment_calls = []
    adapter = NS(policy_hold=True,
        last_output=NS(source=CommandEnvelope.SOURCE_SAFE_STOP),
        set_stream_enabled=lambda enabled: stream_history.append((enabled, clock.ns)))
    value.safety = NS(local_training=adapter)
    async def align(*, failed_cutoff_ns, deadline_ns):
        alignment_calls.append((failed_cutoff_ns, deadline_ns))
        return True
    value.align_reset_zero_receipt_boundary = align
    value.final = NS(publisher_instance_id=55)
    value.emit = lambda name, fields: events.append((name, fields))
    async def pause(seconds):
        await clock.pause(seconds)
        ros_ns[0] += 10_000_000
        if ros_ns[0] == 1_100_000_000:
            value.ingress.scans[ros_ns[0]] = NS(stamp_ns=ros_ns[0], received_steady_ns=clock.ns)
        if ros_ns[0] == 1_120_000_000:
            value.ingress.receipts.append(NS(source=ReceiptSource.SAFE_STOP, lifecycle=identity,
                publish_stamp_ns=ros_ns[0], final_publisher_instance_id=55,
                final_publish_sequence=9, final_command=(0.0, 0.0, 0.0),
                received_steady_ns=clock.ns))
    value.pause = pause

    cutoffs = []
    binding = ReceiptStreamBinding(55, 'session', 'a' * 64, identity, 'base_link')
    def receipt_view(sequence, stamp, received):
        return IssuedCommandReceiptView(stamp, 55, sequence, ReceiptSource.SAFE_STOP,
            66, sequence, 0, '', identity, 'session', 'a' * 64, (0.0, 0.0, 0.0),
            received, 'base_link', True)
    selected_view = receipt_view(8, 1_080_000_000, clock.ns)
    adjacent_view = receipt_view(9, 1_120_000_000, clock.ns + 40_000_000)
    selection = select_reset_zero_at_cutoff((selected_view, adjacent_view), binding=binding,
        cutoff_ros_ns=1_100_000_000, evaluation_ros_now_ns=1_120_000_000,
        evaluation_steady_now_ns=clock.ns + 50_000_000, reset_barrier_ros_ns=800_000_000,
        physical_scales=(0.25, 0.2, 0.8))
    assert selection.status is CutoffStatus.READY, selection.reason
    assert selection.receipt.final_publish_sequence == 8
    assert selection.adjacent_receipt.final_publish_sequence == 9
    def preview(cutoff):
        previewed.append(cutoff)
        return selection
    previewed=[]
    def commit(cutoff, *, expected_selection_keys=None):
        cutoffs.append(cutoff)
        assert expected_selection_keys == (selection.receipt.receipt_key,
            selection.adjacent_receipt.receipt_key)
        return 'observation0', selection

    application_checks = []
    def prove_selected_application(_receipt, cutoff):
        application_checks.append(cutoff)
        if len(application_checks) == 1:
            raise B1SnapshotPending('selected receipt lacks native application at/before cutoff')
        return {'iteration':11,'stamp_ns':cutoff}
    confirmations, control_calls = [], []
    value.ingress.confirm_observation0 = lambda ack: confirmations.append(ack)
    value.native_adjacent_boundary_application=lambda _selection, cutoff:{
        'iteration':10,'stamp_ns':cutoff+20_000_000}
    async def transact(operation, **fields):
        control_calls.append((operation, fields['observation0_cutoff'].nanosec))
        return 'actual-ack'
    value.control = NS(transact=transact)
    original = local_training_coordinator.lifecycle_request_fields
    local_training_coordinator.lifecycle_request_fields = lambda _snapshot: {}
    try:
        result, cutoff = asyncio.run(value.commit_and_confirm_observation0(
            NS(preview_observation0_selection=preview,
                _prove_application=prove_selected_application, commit_observation0=commit),
            deadline_ns=clock.ns + 500_000_000))
    finally:
        local_training_coordinator.lifecycle_request_fields = original

    assert result == 'observation0' and cutoff == 1_100_000_000
    assert previewed == [1_000_000_000, 1_100_000_000]
    assert application_checks == [1_000_000_000, 1_100_000_000]
    assert cutoffs == [1_100_000_000]
    assert alignment_calls and alignment_calls[0][0] == 1_000_000_000
    assert not stream_history
    assert not [name for name, _ in events if name == 'RESET_RECEIPT_ALIGNMENT_DEFERRED']
    assert 'RESET_ADJACENT_BOUNDARY_NATIVE_APPLIED' in [name for name, _ in events]
    assert control_calls == [(Control.Request.OP_CONFIRM_OBSERVATION0, 100_000_000)]
    assert confirmations == ['actual-ack']


def test_observation0_waits_for_fresh_zero_when_b1_cutoff_receipt_is_stale():
    from collections import OrderedDict
    from builtin_interfaces.msg import Time
    from mecanum_nav_rl.core.issued_command_cutoff import (
        IssuedCommandReceiptView, ReceiptSource,
    )
    from mecanum_nav_rl.core.lifecycle_types import EpisodeLifecycleIdentity
    from mecanum_nav_rl.runtime_simulation.local_training_coordinator import (
        LocalTrainingB1Adapter,
    )
    from mecanum_nav_rl.runtime_simulation import local_training_coordinator

    value, clock = worker()
    identity = EpisodeLifecycleIdentity(1, 2, 3)
    ros_ns = [1_100_000_000]
    lifecycle = NS(barrier_stamp=Time(sec=0, nanosec=200_000_000))
    source = NS(
        final_publisher_id=55,
        identity=NS(session_id='session', config_hash='a' * 64),
        lifecycle=lifecycle,
        receipts=[],
    )
    selector = NS(ingress=source, scales=(0.25, 0.2, 0.8))

    def receipt(sequence, stamp, received):
        return IssuedCommandReceiptView(
            stamp, 55, sequence, ReceiptSource.SAFE_STOP, 66, sequence, 0, '',
            identity, 'session', 'a' * 64, (0.0, 0.0, 0.0), received,
            'base_link', True)

    # Lượt đầu: B1 chọn zero mới nhất trước cutoff, nhưng dữ liệu đó đã quá
    # tuổi 500 ms. Receipt kế tiếp nằm sau cutoff và chỉ làm bằng chứng biên.
    source.receipts.extend((
        receipt(7, 300_000_000, 800_000_000),
        receipt(8, 1_020_000_000, 950_000_000),
    ))
    value.ingress = NS(
        fault=None,
        backend_state=None,
        lifecycle=lifecycle,
        scan_reset_stamp_ns=200_000_000,
        profile={'scan_max_age_ms': 500},
        scans=OrderedDict(((1_000_000_000,
            NS(stamp_ns=1_000_000_000, received_steady_ns=clock.ns)),)),
        confirm_observation0=lambda _ack: confirmations.append('ack'),
    )
    value.ros_now = lambda: ros_ns[0]
    events, previews, commits, confirmations, control_calls = [], [], [], [], []
    value.final = NS(publisher_instance_id=55)
    value.emit = lambda name, facts: events.append((name, facts))
    value.native_adjacent_boundary_application = lambda _selection, cutoff: {
        'iteration': 10, 'stamp_ns': cutoff + 20_000_000}
    async def pause(seconds):
        await clock.pause(seconds)
        ros_ns[0] = 1_120_000_000
        value.ingress.scans[1_100_000_000] = NS(
            stamp_ns=1_100_000_000, received_steady_ns=clock.ns)
        source.receipts.extend((
            receipt(9, 1_050_000_000, clock.ns),
            receipt(10, 1_120_000_000, clock.ns),
        ))
    value.pause = pause
    def preview(cutoff):
        previews.append(cutoff)
        facts = {'identity': identity, 'cutoff': cutoff,
            'ros_now': ros_ns[0], 'steady_now': clock.ns}
        return LocalTrainingB1Adapter._selection(selector, facts, reset=True)
    def prove(_receipt, cutoff):
        return NS(stamp_ns=cutoff)
    preview_selection = []
    def commit(cutoff, *, expected_selection_keys):
        commits.append((cutoff, expected_selection_keys))
        selected = preview_selection[0]
        assert expected_selection_keys == (
            selected.receipt.receipt_key,
            selected.adjacent_receipt.receipt_key)
        return 'observation0', selected
    b1 = NS(preview_observation0_selection=preview,
        _prove_application=prove,
        commit_observation0=commit)
    # Capture the ready selection only after the production selector returns it.
    def capture_preview(cutoff):
        selected = preview(cutoff)
        preview_selection[:] = [selected]
        return selected
    b1.preview_observation0_selection = capture_preview
    async def transact(operation, **fields):
        control_calls.append((operation, fields['observation0_cutoff']))
        return 'actual-confirm-ack'
    value.control = NS(transact=transact)
    original = local_training_coordinator.lifecycle_request_fields
    local_training_coordinator.lifecycle_request_fields = lambda _snapshot: {}
    try:
        result, cutoff = asyncio.run(value.commit_and_confirm_observation0(
            b1, deadline_ns=clock.ns + 300_000_000))
    finally:
        local_training_coordinator.lifecycle_request_fields = original

    assert result == 'observation0' and cutoff == 1_100_000_000, (result, cutoff, events)
    assert previews == [1_000_000_000, 1_100_000_000], (previews, events)
    assert len(commits) == 1 and commits[0][0] == 1_100_000_000, (commits, events)
    deferred = [facts for name, facts in events
        if name == 'RESET_ZERO_RECEIPT_FRESHNESS_DEFERRED']
    assert len(deferred) == 1 and '500 ms' in deferred[0]['reason'], events
    assert confirmations == ['ack'] and control_calls


def test_reset_cutoff_future_receipt_remains_rejected_not_pending():
    from mecanum_nav_rl.core.issued_command_cutoff import (
        IssuedCommandReceiptView, ReceiptSource, ReceiptStreamBinding,
        select_reset_zero_at_cutoff,
    )
    from mecanum_nav_rl.core.lifecycle_types import EpisodeLifecycleIdentity

    identity = EpisodeLifecycleIdentity(1, 2, 3)
    binding = ReceiptStreamBinding(55, 'session', 'a' * 64, identity, 'base_link')
    def receipt(sequence, stamp, received):
        return IssuedCommandReceiptView(stamp, 55, sequence, ReceiptSource.SAFE_STOP,
            66, sequence, 0, '', identity, 'session', 'a' * 64,
            (0.0, 0.0, 0.0), received, 'base_link', True)
    selection = select_reset_zero_at_cutoff(
        (receipt(1, 900_000_000, 1_000_000_001),
         receipt(2, 1_010_000_000, 1_000_000_001)),
        binding=binding, cutoff_ros_ns=1_000_000_000,
        evaluation_ros_now_ns=1_010_000_000,
        evaluation_steady_now_ns=1_000_000_000,
        reset_barrier_ros_ns=800_000_000,
        physical_scales=(0.25, 0.2, 0.8))
    assert selection.status.value == 'rejected'
    assert selection.reason == 'ready selection receipt has a future timestamp'


def test_observation0_defers_scan_alignment_until_two_post_reset_scans():
    from builtin_interfaces.msg import Time
    from mecanum_nav_rl.runtime_simulation import local_training_coordinator
    from mecanum_nav_rl.runtime_simulation.local_training_coordinator import B1SnapshotPending

    value, clock = worker()
    value.deadline_ns = clock.ns + 200_000_000
    ros_ns = [1_020_000_000]
    value.ros_now = lambda: ros_ns[0]
    value.node = NS(get_clock=lambda: NS(now=lambda: NS(nanoseconds=ros_ns[0])))
    life = NS(barrier_stamp=Time(sec=0, nanosec=900_000_000))
    first = NS(stamp_ns=1_000_000_000, received_steady_ns=clock.ns)
    second = NS(stamp_ns=1_100_000_000, received_steady_ns=clock.ns)
    value.ingress = NS(lifecycle=life, scan_reset_stamp_ns=900_000_000,
        scans={first.stamp_ns:first}, profile={'scan_max_age_ms':500}, fault=None,
        backend_state=NS(fault_flags=0), admission_state=0,
        confirm_observation0=lambda ack: confirmations.append(ack))
    value.final = NS(publisher_instance_id=55)
    value.control = NS(transact=lambda *args, **kwargs: asyncio.sleep(0, result='ack'))
    confirmations, cutoffs, align_calls, events = [], [], [], []
    receipt = NS(receipt_key=('session', 8), final_publish_sequence=8,
        final_publisher_instance_id=55)
    adjacent = NS(receipt_key=('session', 9), final_publish_sequence=9,
        final_publisher_instance_id=55)
    selection = NS(receipt=receipt, adjacent_receipt=adjacent)
    previewed = []

    def preview(cutoff):
        previewed.append(cutoff)
        if len(previewed) < 3:
            raise B1SnapshotPending('selected receipt lacks native application at/before cutoff')
        return selection

    def commit(cutoff, *, expected_selection_keys=None):
        cutoffs.append(cutoff)
        assert expected_selection_keys == (receipt.receipt_key, adjacent.receipt_key)
        return 'observation0', selection

    b1 = NS(preview_observation0_selection=preview,
        _prove_application=lambda _receipt, _cutoff:{'iteration':12,'stamp_ns':1_120_000_000},
        commit_observation0=commit)
    value.native_adjacent_boundary_application = lambda _selection, cutoff:{
        'iteration':12, 'stamp_ns':cutoff + 20_000_000}

    async def pause(duration):
        await clock.pause(duration)
        ros_ns[0] = 1_120_000_000
        value.ingress.scans[second.stamp_ns] = second

    async def align(*, failed_cutoff_ns, deadline_ns):
        stamps = sorted(stamp for stamp in value.ingress.scans
            if value.ingress.scan_reset_stamp_ns < stamp <= failed_cutoff_ns)
        align_calls.append((failed_cutoff_ns, stamps))
        return True

    value.pause = pause
    value.align_reset_zero_receipt_boundary = align
    value.emit = lambda name, fields: events.append((name, fields))
    original = local_training_coordinator.lifecycle_request_fields
    local_training_coordinator.lifecycle_request_fields = lambda _snapshot: {}
    try:
        result, cutoff = asyncio.run(value.commit_and_confirm_observation0(
            b1, deadline_ns=clock.ns + 100_000_000,
            zero_receipt=NS(applied_sim_stamp_ns=950_000_000)))
    finally:
        local_training_coordinator.lifecycle_request_fields = original

    assert result == 'observation0' and cutoff == second.stamp_ns
    assert previewed == [first.stamp_ns, second.stamp_ns, second.stamp_ns]
    assert cutoffs == [second.stamp_ns]
    assert align_calls == [(second.stamp_ns, [first.stamp_ns, second.stamp_ns])]
    assert [name for name, _ in events] == [
        'RESET_RECEIPT_ALIGNMENT_DEFERRED', 'RESET_ADJACENT_BOUNDARY_NATIVE_APPLIED']
    assert confirmations == ['ack']


@pytest.mark.parametrize('application_delta_ns, accepted', [(0, True), (1, False)])
def test_reset_zero_alignment_uses_observed_applied_receipt_not_predicted_stamp(
        application_delta_ns, accepted):
    """Timer phase may skip target-safety_period; pin the real applied zero."""
    from builtin_interfaces.msg import Time
    from mecanum_nav_rl_interfaces.msg import SimulationContactState
    from rclpy.serialization import serialize_message
    from mecanum_nav_rl.core.issued_command_cutoff import ReceiptSource
    from mecanum_nav_rl.runtime_simulation.local_training_ingress import lifecycle_identity

    value, clock = worker()
    value.deadline_ns = clock.ns + 300_000_000
    ros_ns = [1_000_000_000]
    target = 1_100_000_000
    life = NS(episode_generation=1, reset_epoch=2, runtime_generation=3,
        barrier_stamp=Time(sec=0, nanosec=800_000_000))
    identity = lifecycle_identity(life)
    applied = SimulationContactState()
    applied.applied_receipt_valid = True
    applied.local_zero_override = False
    applied.applied_final_publisher_instance_id = 55
    applied.applied_final_publish_sequence = 11
    applied.applied_physics_iteration = 110
    # The reset contract accepts native application exactly at the scan cutoff.
    applied.applied_sim_stamp = Time(sec=1, nanosec=100_000_000 + application_delta_ns)
    receipt = NS(source=ReceiptSource.SAFE_STOP, lifecycle=identity,
        publish_stamp_ns=1_060_000_000, received_steady_ns=clock.ns,
        final_publisher_instance_id=55, final_publish_sequence=11,
        final_command=(0., 0., 0.))
    # Receipt callbacks may coalesce sequences 12 and 13. This candidate only
    # unblocks resynchronization; B1 must still prove its own exact adjacent
    # pair before observation0 can be committed.
    adjacent = NS(source=ReceiptSource.SAFE_STOP, lifecycle=identity,
        publish_stamp_ns=1_120_000_000, received_steady_ns=0,
        final_publisher_instance_id=55, final_publish_sequence=14,
        final_command=(0., 0., 0.))
    suppressed = NS(_reset_boundary_suppressed_stamp_ns=None,
        _reset_scan_boundary_stamp_ns=None, policy_hold=True,
        last_output=NS(source=1))
    armed = []
    def arm(stamp):
        armed.append(stamp)
        suppressed._reset_scan_boundary_stamp_ns = stamp
    suppressed.arm_reset_scan_boundary = arm
    suppressed.cancel_reset_scan_boundary = lambda stamp: setattr(
        suppressed, '_reset_scan_boundary_stamp_ns', None)
    value.node = NS(get_clock=lambda: NS(now=lambda: NS(nanoseconds=ros_ns[0])))
    value.ros_now = lambda: ros_ns[0]
    value.ingress = NS(lifecycle=life, scan_reset_stamp_ns=800_000_000,
        scans={900_000_000: NS(stamp_ns=900_000_000), 1_000_000_000: NS(stamp_ns=1_000_000_000)},
        profile={'safety_period_ms': 20, 'scan_max_age_ms': 500,
            'final_command_timeout_ms': 100, 'b1_receipt_max_age_ms': 500}, receipts=[receipt],
        # The native status/oracle join is delayed past the scan callback.
        # Production must retain the same pinned receipt and wait inside its
        # existing freshness window rather than fail on callback ordering.
        physics_pairs=[], admission_state=0,
        last_published_admission_state=0, fault=None, backend_state=NS(fault_flags=0),
        lock=threading.RLock())
    from mecanum_nav_rl_interfaces.msg import CommandEnvelope
    suppressed.last_output.source = CommandEnvelope.SOURCE_SAFE_STOP
    value.safety = NS(local_training=suppressed)
    value.final = NS(publisher_instance_id=55)
    value.pause = None
    events = []
    value.emit = lambda name, fields: events.append((name, fields))

    boundary_overrun_polls = [0]
    scan_delivered_ns = [None]
    application_delivered_ns = [None]
    async def advance(seconds):
        before = ros_ns[0]
        await clock.pause(seconds)
        ros_ns[0] = min(target + 10_000_000, before + 10_000_000)
        if ros_ns[0] == target:
            suppressed._reset_boundary_suppressed_stamp_ns = target
        elif ros_ns[0] > target:
            boundary_overrun_polls[0] += 1
        if ros_ns[0] > target and boundary_overrun_polls[0] >= 60 and len(value.ingress.receipts) == 1:
            # Clock/suppression may advance before the scan callback is
            # delivered. The production wait must keep polling in the same
            # 500 ms receipt-age budget, independent of the 100 ms command
            # watchdog, until that exact post-barrier sample is visible.
            value.ingress.scans[target] = NS(stamp_ns=target)
            adjacent.received_steady_ns = clock.ns
            value.ingress.receipts.append(adjacent)
            scan_delivered_ns[0] = clock.ns
        elif scan_delivered_ns[0] is not None and not value.ingress.physics_pairs:
            value.ingress.physics_pairs.append(NS(stamp_ns=target + application_delta_ns, iteration=110,
                backend_bytes=serialize_message(applied)))
            application_delivered_ns[0] = clock.ns

    value.pause = advance
    if not accepted:
        with pytest.raises(TimeoutError, match='exact native SAFE_STOP application before reset scan boundary'):
            asyncio.run(value.align_reset_zero_receipt_boundary(
                failed_cutoff_ns=1_000_000_000, deadline_ns=clock.ns + 300_000_000))
        assert not any(name == 'RESET_RECEIPT_ALIGNMENT_BOUNDARY_CANDIDATE' for name, _ in events)
        return
    result = asyncio.run(value.align_reset_zero_receipt_boundary(
        failed_cutoff_ns=1_000_000_000, deadline_ns=clock.ns + 300_000_000))
    assert result is True
    assert armed == [target]
    boundary = next(fields for name, fields in events
        if name == 'RESET_RECEIPT_ALIGNMENT_BOUNDARY_CANDIDATE')
    assert boundary['target_scan_ns'] == target
    assert boundary['selected_receipt_sequence'] == 11
    assert boundary['post_boundary_receipt_sequence'] == 14
    assert boundary['post_boundary_receipt_stamp_ns'] > target
    assert boundary['receipt_receive_gap_ns'] <= 500_000_000
    assert scan_delivered_ns[0] < application_delivered_ns[0]
    assert application_delivered_ns[0] <= boundary['steady_ns']
    pending = next(fields for name, fields in events
        if name == 'RESET_RECEIPT_ALIGNMENT_BOUNDARY_PENDING')
    assert pending['suppressed'] is True
    assert pending['target_scan_ns'] == target
    assert events.index(('RESET_RECEIPT_ALIGNMENT_BOUNDARY_PENDING', pending)) < events.index(
        ('RESET_RECEIPT_ALIGNMENT_BOUNDARY_CANDIDATE', boundary))


def test_observation0_reanchors_zero_after_pause_before_b1_cutoff():
    """A >500 ms W1 is retained for pause, while B1 receives fresh L2 zero."""
    value, clock = worker()
    clock.ns = 2_000_000_000
    w1 = NS(final_publish_sequence=24, received_steady_ns=1_400_000_000,
        applied_sim_stamp_ns=630_000_000)
    fresh = NS(final_publish_sequence=25, received_steady_ns=clock.ns,
        applied_sim_stamp_ns=900_000_000, applied_physics_iteration=90)
    order, events = [], []
    b1 = NS(begin_reset=lambda: order.append(('begin_reset', clock.ns)))
    value.ingress = NS(inhibit=lambda: order.append(('inhibit', clock.ns)))
    value.safety = NS(local_training=NS(set_stream_enabled=lambda enabled:
        order.append(('stream', enabled, clock.ns))))
    async def freeze_zero(*, deadline_ns):
        order.append(('fresh_zero_applied', clock.ns, deadline_ns))
        return fresh
    async def confirm(b1_arg, *, deadline_ns, zero_receipt):
        order.append(('b1_cutoff', clock.ns, deadline_ns, zero_receipt))
        assert b1_arg is b1
        assert zero_receipt is fresh
        assert clock.ns - zero_receipt.received_steady_ns <= 500_000_000
        assert clock.ns - w1.received_steady_ns > 500_000_000
        return 'confirmed-observation0', 910_000_000
    value.freeze_zero = freeze_zero
    value.commit_and_confirm_observation0 = confirm
    value.now = clock.now
    value.emit = lambda name, fields: events.append((name, fields))

    result = asyncio.run(value.confirm_observation0_after_resume(
        b1, deadline_ns=clock.ns + 15_000_000_000,
        seed=2026102900, w0=NS(final_publish_sequence=11), w1=w1,
        l1=NS(sequence=3), l2=NS(sequence=4), started_ns=1_000_000_000))

    assert result == 'confirmed-observation0'
    assert [item[0] for item in order] == [
        'begin_reset', 'inhibit', 'stream', 'fresh_zero_applied', 'stream', 'b1_cutoff']
    assert order[-1][3] is fresh
    assert events[0][0] == 'OBSERVATION0_ZERO_ANCHOR'
    assert events[0][1]['publish_sequence'] == 25
    assert events[-1][0] == 'RESET_COMPLETE'
    assert events[-1][1]['W1'] == 24
    assert events[-1][1]['zero_anchor_sequence'] == 25


def test_observation0_reanchor_keeps_real_b1_receipt_selection_within_500ms():
    """Old W1 fails the real cutoff selector; the post-resume anchor is selected."""
    from mecanum_nav_rl.core.issued_command_cutoff import (
        CutoffStatus, IssuedCommandReceiptView, ReceiptSource, ReceiptStreamBinding,
        select_reset_zero_at_cutoff,
    )
    from mecanum_nav_rl.core.lifecycle_types import EpisodeLifecycleIdentity

    value, clock = worker()
    clock.ns = 2_000_000_000
    lifecycle = EpisodeLifecycleIdentity(1, 2, 3)
    binding = ReceiptStreamBinding(90, 'session-1', 'a' * 64, lifecycle, 'base_link')
    scales = (0.25, 0.2, 0.8)

    def receipt(sequence, stamp_ns, received_ns):
        return IssuedCommandReceiptView(
            stamp_ns, 90, sequence, ReceiptSource.SAFE_STOP, 7, sequence,
            0, '', lifecycle, 'session-1', 'a' * 64, (0.0, 0.0, 0.0),
            received_ns, 'base_link', True)

    # Reproduce _005: W1 #24 is the last zero at/before 890 ms. The next
    # receipt is after the scan cutoff, while B1 evaluates #24 at +547.8 ms.
    old_w1 = receipt(24, 630_000_000, 1_400_000_000)
    after_old_cutoff = receipt(25, 900_000_000, 1_900_000_000)
    stale = select_reset_zero_at_cutoff(
        (old_w1, after_old_cutoff), binding=binding,
        cutoff_ros_ns=890_000_000, evaluation_ros_now_ns=900_000_000,
        evaluation_steady_now_ns=1_947_800_000,
        reset_barrier_ros_ns=600_000_000, physical_scales=scales)
    assert stale.status is CutoffStatus.REJECTED
    assert 'stale or future' in stale.reason

    refreshed = receipt(26, 910_000_000, 2_000_000_000)
    adjacent = receipt(27, 920_000_000, 2_020_000_000)
    calls, events = [], []
    b1 = NS(begin_reset=lambda: calls.append(('begin_reset', clock.ns)))
    value.ingress = NS(inhibit=lambda: calls.append(('inhibit', clock.ns)))
    value.safety = NS(local_training=NS(set_stream_enabled=lambda enabled:
        calls.append(('stream', enabled, clock.ns))))

    async def freeze_zero(*, deadline_ns):
        calls.append(('fresh_zero_applied', clock.ns, deadline_ns))
        return NS(final_publish_sequence=26, received_steady_ns=2_000_000_000,
            applied_sim_stamp_ns=910_000_000, applied_physics_iteration=91)

    async def commit_with_real_selector(b1_arg, *, deadline_ns, zero_receipt):
        assert b1_arg is b1
        assert zero_receipt.final_publish_sequence == 26
        selection = select_reset_zero_at_cutoff(
            (refreshed, adjacent), binding=binding,
            cutoff_ros_ns=910_000_000, evaluation_ros_now_ns=930_000_000,
            evaluation_steady_now_ns=2_030_000_000,
            reset_barrier_ros_ns=600_000_000, physical_scales=scales)
        assert selection.status is CutoffStatus.READY, selection.reason
        assert selection.receipt.final_publish_sequence == 26
        calls.append(('b1_selected', selection.receipt.final_publish_sequence,
            selection.evaluation_steady_now_ns - selection.receipt.received_steady_ns))
        return 'confirmed-observation0', 910_000_000

    value.freeze_zero = freeze_zero
    value.commit_and_confirm_observation0 = commit_with_real_selector
    value.now = clock.now
    value.emit = lambda name, fields: events.append((name, fields))
    result = asyncio.run(value.confirm_observation0_after_resume(
        b1, deadline_ns=clock.ns + 15_000_000_000, seed=2026102900,
        w0=NS(final_publish_sequence=11), w1=NS(final_publish_sequence=24),
        l1=NS(sequence=3), l2=NS(sequence=4), started_ns=1_000_000_000))

    assert result == 'confirmed-observation0'
    assert ('b1_selected', 26, 30_000_000) in calls
    assert events[0][0] == 'OBSERVATION0_ZERO_ANCHOR'
    assert events[0][1]['publish_sequence'] == 26
    assert events[-1][0] == 'RESET_COMPLETE'


def test_r02d_late_policy_receipt_requires_exact_old_sequence_rejection_and_inhibited_zero(
        tmp_path):
    from mecanum_nav_rl.runtime_simulation.b23_runner import verify_r02_late_receipt_rejected
    from mecanum_nav_rl_interfaces.msg import CommandEnvelope
    native=tmp_path/'native-events.jsonl'
    rows = [
        {'kind':'B23_POLICY_RECEIPT_HELD','fields':{
            'mode':'hold_policy_until_inhibit','sequence':'52','source_sequence':'1','receive_ns':'100'}},
        {'kind':'B23_POLICY_RECEIPT_RELEASED_AFTER_CLOSE','fields':{
            'reason':'admission_inhibited','sequence':'52','source_sequence':'1','receive_ns':'200'}},
        {'kind':'B23_RECEIPT_GATE_RESULT','fields':{
            'disposition':'5','reason':'replay_or_old_sequence','key':'52','source':'1',
            'source_sequence':'1','watermark':'53','steady_ns':'300'}},]
    native.write_text('\n'.join(json.dumps(row) for row in rows)+'\n')
    receipt=NS(final_publish_sequence=52,final_publisher_instance_id=81)
    safe_stop=NS(source=CommandEnvelope.SOURCE_SAFE_STOP,final_publish_sequence=53,
        final_publisher_instance_id=81,final_command=NS(
            linear=NS(x=0.0,y=0.0),angular=NS(z=0.0)))
    state=NS(fault_flags=0,local_zero_override=False,actuator_inhibited=True,
        applied_receipt_valid=True,applied_final_publisher_instance_id=81,
        applied_final_publish_sequence=53)
    io=NS(descriptor={'native_events_path':str(native)},
        ingress=NS(backend_state=state,policy_application_for_receipt=lambda _r:None),events=[])
    checked=verify_r02_late_receipt_rejected(io,case='R02d',step_index=1,receipt=receipt,
        safe_stop_receipt=safe_stop,safe_stop_application={'state':state,'received_ns':350})
    assert checked['release_reason'] == 'admission_inhibited'
    assert checked['native_rejection'] == 'replay_or_old_sequence'
    assert checked['policy_backend_applied'] is False
    assert checked['b1_transition_committed'] is False
    assert checked['safe_stop_final_publish_sequence'] == 53

    wrong_sequence = dict(rows[2])
    wrong_sequence['fields'] = {**rows[2]['fields'],'key':'54'}
    native.write_text('\n'.join(json.dumps(row) for row in rows[:2]+[wrong_sequence])+'\n')
    with pytest.raises(RuntimeError,match='exact native fail-closed disposition'):
        verify_r02_late_receipt_rejected(io,case='R02d',step_index=1,receipt=receipt,
            safe_stop_receipt=safe_stop,safe_stop_application={'state':state,'received_ns':350})

    native.write_text('\n'.join(json.dumps(row) for row in rows)+'\n')
    state.actuator_inhibited=False
    with pytest.raises(RuntimeError,match='inhibited zero'):
        verify_r02_late_receipt_rejected(io,case='R02d',step_index=1,receipt=receipt,
            safe_stop_receipt=safe_stop,safe_stop_application={'state':state,'received_ns':350})
    state.actuator_inhibited=True
    io.ingress.policy_application_for_receipt=lambda _r:{'applied':True}
    with pytest.raises(RuntimeError,match='backend application ledger'):
        verify_r02_late_receipt_rejected(io,case='R02d',step_index=1,receipt=receipt,
            safe_stop_receipt=safe_stop,safe_stop_application={'state':state,'received_ns':350})


def test_r02d_inhibited_admission_rejects_exact_held_policy_with_native_zero_override(tmp_path):
    from mecanum_nav_rl_interfaces.msg import SimulationContactState
    from mecanum_nav_rl.runtime_simulation.b23_runner import verify_r02_late_receipt_rejected
    native=tmp_path/'native-events.jsonl'
    rows=[
        {'kind':'B23_POLICY_RECEIPT_HELD','fields':{
            'sequence':'52','source_sequence':'1','receive_ns':'100'}},
        {'kind':'B23_POLICY_RECEIPT_RELEASED_AFTER_CLOSE','fields':{
            'sequence':'52','source_sequence':'1','reason':'admission_inhibited','receive_ns':'200'}},
        {'kind':'B23_RECEIPT_GATE_RESULT','fields':{
            'disposition':'6','reason':'policy_admission_revoked','key':'52',
            'source':'1','source_sequence':'1','watermark':'51','steady_ns':'300'}},]
    native.write_text('\n'.join(json.dumps(row) for row in rows)+'\n')
    receipt=NS(final_publish_sequence=52,final_publisher_instance_id=81)
    state=NS(fault_flags=SimulationContactState.FAULT_COMMAND_SEQUENCE,
        local_zero_override=True,actuator_inhibited=True,applied_receipt_valid=False)
    io=NS(descriptor={'native_events_path':str(native)},
        ingress=NS(backend_state=state,policy_application_for_receipt=lambda _r:None),events=[])
    checked=verify_r02_late_receipt_rejected(io,case='R02d',step_index=1,
        receipt=receipt,rejection_rows=[{**rows[2], '_verified_backend_state':state}])
    assert checked['native_rejection']=='policy_admission_revoked'
    assert checked['native_fault_flags']==SimulationContactState.FAULT_COMMAND_SEQUENCE
    assert checked['local_zero_override'] is True
    assert checked['actuator_inhibited'] is True
    assert checked['policy_backend_applied'] is False
    assert checked['b1_transition_committed'] is False

    wrong=NS(fault_flags=0,local_zero_override=False,actuator_inhibited=True,
        applied_receipt_valid=False)
    io.ingress.backend_state=wrong
    with pytest.raises(RuntimeError,match='native zero override'):
        verify_r02_late_receipt_rejected(io,case='R02d',step_index=1,
            receipt=receipt,rejection_rows=[{**rows[2], '_verified_backend_state':wrong}])


def test_r02d_closed_admission_binding_mismatch_is_exact_fail_closed_result(tmp_path):
    from mecanum_nav_rl_interfaces.msg import SimulationContactState
    from mecanum_nav_rl.runtime_simulation.b23_runner import (
        r02d_held_receipt_rejection_rows, verify_r02_late_receipt_rejected)
    native=tmp_path/'native-events.jsonl'
    rows=[
        {'kind':'B23_POLICY_RECEIPT_HELD','fields':{
            'sequence':'48','source_sequence':'1','receive_ns':'100',
            'publisher':'81'}},
        {'kind':'B23_POLICY_RECEIPT_RELEASED_AFTER_CLOSE','fields':{
            'sequence':'48','source_sequence':'1','reason':'admission_inhibited',
            'receive_ns':'200'}},
        {'kind':'B23_RECEIPT_GATE_RESULT','fields':{
            'disposition':'6','reason':'policy_issuance_binding_mismatch','key':'48',
            'source':'1','source_sequence':'1','watermark':'47','steady_ns':'300'}},]
    native.write_text('\n'.join(json.dumps(row) for row in rows)+'\n')
    receipt=NS(final_publish_sequence=48,final_publisher_instance_id=81)
    state=NS(fault_flags=SimulationContactState.FAULT_COMMAND_SEQUENCE,
        local_zero_override=True,actuator_inhibited=True,applied_receipt_valid=False)
    io=NS(descriptor={'native_events_path':str(native)},
        ingress=NS(backend_state=state,policy_application_for_receipt=lambda _r:None),events=[])
    rejection=r02d_held_receipt_rejection_rows(rows,receipt=receipt,step_index=1)
    assert len(rejection)==1
    checked=verify_r02_late_receipt_rejected(io,case='R02d',step_index=1,
        receipt=receipt,rejection_rows=rejection)
    assert checked['native_rejection']=='policy_issuance_binding_mismatch'
    assert checked['local_zero_override'] is True
    assert checked['actuator_inhibited'] is True
    assert checked['policy_backend_applied'] is False
    assert checked['b1_transition_committed'] is False

    wrong=NS(fault_flags=SimulationContactState.FAULT_COMMAND_SEQUENCE,
        local_zero_override=False,actuator_inhibited=True,applied_receipt_valid=False)
    io.ingress.backend_state=wrong
    with pytest.raises(RuntimeError,match='native zero override'):
        verify_r02_late_receipt_rejected(io,case='R02d',step_index=1,
            receipt=receipt,rejection_rows=rejection)


def test_r02d_rebinds_exact_later_zero_safe_stop_from_retained_receipt_ledger():
    from threading import RLock
    from mecanum_nav_rl.core.issued_command_cutoff import ReceiptSource
    from mecanum_nav_rl.core.lifecycle_types import EpisodeLifecycleIdentity
    from mecanum_nav_rl_interfaces.msg import CommandEnvelope
    from mecanum_nav_rl.runtime_simulation.b23_runner import r02d_closing_safe_stop_receipt
    identity=EpisodeLifecycleIdentity(1,1,2)
    def view(source, publisher, source_sequence, publish_sequence, life, command=(0.,0.,0.)):
        return NS(source=source,final_publisher_instance_id=publisher,
            source_sequence=source_sequence,final_publish_sequence=publish_sequence,
            lifecycle=life,final_command=command)
    retained=[
        view(ReceiptSource.SAFE_STOP,81,47,48,identity),
        view(ReceiptSource.POLICY,81,49,50,identity),
        view(ReceiptSource.SAFE_STOP,99,49,51,identity),
        view(ReceiptSource.SAFE_STOP,81,48,52,identity),
        view(ReceiptSource.SAFE_STOP,81,49,53,EpisodeLifecycleIdentity(1,1,3)),
        view(ReceiptSource.SAFE_STOP,81,49,54,identity,(0.1,0.,0.)),
        view(ReceiptSource.SAFE_STOP,81,49,55,identity),
    ]
    def receipt(source_sequence,publish_sequence):
        return NS(source=CommandEnvelope.SOURCE_SAFE_STOP,sequence=source_sequence,
            final_publish_sequence=publish_sequence,final_publisher_instance_id=81,
            episode_generation=1,reset_epoch=1,runtime_generation=2,
            final_command=NS(linear=NS(x=0.,y=0.,z=0.),
                angular=NS(x=0.,y=0.,z=0.)))
    by_sequence={49:receipt(49,55)}
    final=NS(publisher_instance_id=81,
        publication_for_source_sequence=lambda *,source,sequence:
            by_sequence.get(sequence) if source==CommandEnvelope.SOURCE_SAFE_STOP else None)
    ingress=NS(lifecycle=NS(episode_generation=1,reset_epoch=1,runtime_generation=2),
        lock=RLock(),receipts=retained)
    io=NS(ingress=ingress,final=final)
    policy=NS(final_publish_sequence=49)
    selected=r02d_closing_safe_stop_receipt(io,policy_receipt=policy,
        safe_stop_sequence_before_close=48)
    assert selected is by_sequence[49]

    ingress.receipts=retained[:-1]
    assert r02d_closing_safe_stop_receipt(io,policy_receipt=policy,
        safe_stop_sequence_before_close=48) is None


def _r02c_gap_close_fixture(tmp_path):
    from mecanum_nav_rl_interfaces.msg import SimulationContactState
    native=tmp_path/'native-events.jsonl'
    native.write_text('\n'.join(json.dumps(row) for row in (
        {'kind':'B23_POLICY_RECEIPT_HELD','run_id':'R02C-TEST','invocation_id':'inv-1',
            'fields':{'sequence':'52','source_sequence':'1','receive_ns':'100'}},
        {'kind':'B23_POLICY_RECEIPT_RELEASED_AFTER_CLOSE','run_id':'R02C-TEST','invocation_id':'inv-1',
            'fields':{'sequence':'52','source_sequence':'1','reason':'safe_stop','receive_ns':'200'}},
        {'kind':'B23_RECEIPT_GATE_RESULT','run_id':'R02C-TEST','invocation_id':'inv-1',
            'fields':{'disposition':'6','reason':'final_publication_sequence_gap',
                'sim_ns':'2000000000','steady_ns':'300','watermark':'51','key':'53',
                'source':'4','source_sequence':'4','next_safe_stop':'4'}}))+'\n')
    policy=NS(final_publish_sequence=52,step_index=1)
    stop=NS(final_publish_sequence=53,final_publisher_instance_id=81,sequence=4,
        final_command=NS(linear=NS(x=0.0,y=0.0),angular=NS(z=0.0)))
    view=NS(final_publish_sequence=53,source_sequence=4,received_steady_ns=250)
    state=NS(applied_receipt_valid=False,applied_final_publisher_instance_id=0,
        applied_final_publish_sequence=0,
        fault_flags=(SimulationContactState.FAULT_COMMAND_SEQUENCE
            | SimulationContactState.FAULT_COMMAND_STALE),local_zero_override=True,
        actuator_inhibited=True)
    io=NS(descriptor={'native_events_path':str(native),'run_id':'R02C-TEST',
            'invocation_id':'inv-1'},
        ingress=NS(policy_application_for_receipt=lambda _r:None,backend_state=state),events=[])
    return io,policy,stop,view,state


def test_r02c_gap_fault_closes_inhibited_zero_and_cancels_policy(tmp_path):
    from mecanum_nav_rl_interfaces.msg import SimulationContactState
    io,policy,stop,view,state=_r02c_gap_close_fixture(tmp_path)
    result=verify_r02c_safe_stop_close(io,step_index=1,policy_receipt=policy,
        safe_stop_receipt=stop,safe_stop_receipt_view=view,
        safe_stop_fault={'state':state,'received_ns':301})
    assert result['native_gap_reason']=='final_publication_sequence_gap'
    assert result['safe_stop_final_publish_sequence']==53
    assert result['native_fault_flags']==(SimulationContactState.FAULT_COMMAND_SEQUENCE
        | SimulationContactState.FAULT_COMMAND_STALE)
    assert result['local_zero_override'] is True
    assert result['actuator_inhibited'] is True
    assert result['policy_backend_applied'] is False
    assert result['b1_transition_committed'] is False

    state.local_zero_override=False
    with pytest.raises(RuntimeError,match='inhibited zero'):
        verify_r02c_safe_stop_close(io,step_index=1,policy_receipt=policy,
            safe_stop_receipt=stop,safe_stop_receipt_view=view)


def test_r02c_expected_fault_before_gap_then_verdict(tmp_path):
    io, policy, stop, view, state = _r02c_gap_close_fixture(tmp_path)
    path = Path(io.descriptor['native_events_path'])
    rows = path.read_text().splitlines()
    path.write_text('\n'.join(rows[:2]) + '\n')
    worker_io, clock = worker()
    worker_io.ros_now = clock.now
    worker_io.deadline_ns = clock.ns + 100_000_000
    worker_io.last_clock_ns = clock.ns
    worker_io.last_clock_advance_ns = clock.ns
    worker_io.expected_paused = False
    worker_io.ingress = NS(fault=None, backend_state=state)
    async def append_gap(seconds):
        await clock.pause(seconds)
        path.write_text('\n'.join(rows) + '\n')
    worker_io.pause = append_gap
    def verdict():
        if len(path.read_text().splitlines()) < 3:
            return None
        return verify_r02c_safe_stop_close(io, step_index=1, policy_receipt=policy,
            safe_stop_receipt=stop, safe_stop_receipt_view=view,
            safe_stop_fault={'state':state, 'received_ns':301})
    result = asyncio.run(worker_io.until(verdict, deadline_ns=clock.ns + 10_000_000,
        phase='R02c evidence and verdict', expected_native_fault_flags=6))
    assert result['native_gap_reason'] == 'final_publication_sequence_gap'
    assert not result['policy_backend_applied'] and not result['b1_transition_committed']
    state.local_zero_override=True
    io.ingress.policy_application_for_receipt=lambda _r:{'applied':True}
    with pytest.raises(RuntimeError,match='POLICY receipt was applied'):
        verify_r02c_safe_stop_close(io,step_index=1,policy_receipt=policy,
            safe_stop_receipt=stop,safe_stop_receipt_view=view)
    io.ingress.policy_application_for_receipt=lambda _r:None
    io.events.append(('POLICY_STEP_COMPLETE',{'step_index':1}))
    with pytest.raises(RuntimeError,match='B1 commit'):
        verify_r02c_safe_stop_close(io,step_index=1,policy_receipt=policy,
            safe_stop_receipt=stop,safe_stop_receipt_view=view)


def test_r02c_wait_pins_k_plus_one_when_safety_already_advanced(tmp_path):
    from mecanum_nav_rl.runtime_simulation import b23_runner as module
    from mecanum_nav_rl_interfaces.msg import FinalIssuedCommandReceipt
    from rclpy.serialization import serialize_message
    io, policy, _, _, state = _r02c_gap_close_fixture(tmp_path)
    native = tmp_path/'native-events.jsonl'
    rows = native.read_text().splitlines()
    native.write_text('\n'.join(rows[:2])+'\n')
    receipt = FinalIssuedCommandReceipt()
    receipt.header.frame_id = 'base_link'
    receipt.header.stamp.sec = 2
    receipt.source = receipt.SOURCE_SAFE_STOP
    receipt.source_instance_id, receipt.sequence = 44, 4
    receipt.final_publisher_instance_id, receipt.final_publish_sequence = 81, 53
    receipt.episode_generation, receipt.reset_epoch, receipt.runtime_generation = 1, 2, 3
    final_row = {'event':'FINAL_PUBLISHED','run_id':'R02C-TEST','invocation_id':'inv-1',
        'facts':{'identity':[1,2,3], 'publisher_instance_id':81, 'publish_sequence':53,
            'source_instance_id':44,'source_sequence':4,'steady_ns':200,
            'receipt_publish_started_steady_ns':199,
            'receipt_cdr_hex':serialize_message(receipt).hex()}}
    ingress_row = {'kind':'B23_SAFE_STOP_RECEIPT_INGRESS','run_id':'R02C-TEST',
        'invocation_id':'inv-1','fields':{'publisher':'81','key':'53',
        'source_sequence':'4','stamp_ns':'2000000000','receive_ns':'250'}}
    io.descriptor['run_root'] = str(tmp_path)
    io.final = NS(publisher_instance_id=81)
    io.ingress.lifecycle = NS(episode_generation=1,reset_epoch=2,runtime_generation=3)
    io.ingress.identity = NS(session_id='session',config_hash='a'*64)
    io.safety = NS(local_training=NS(last_output=NS(sequence=5)))
    worker_io, clock = worker()
    worker_io.ros_now = clock.now
    worker_io.deadline_ns = clock.ns + 100_000_000
    worker_io.last_clock_ns = clock.ns
    worker_io.last_clock_advance_ns = clock.ns
    worker_io.expected_paused = False
    worker_io.ingress = NS(fault=None, backend_state=state)
    async def deliver(seconds):
        await clock.pause(seconds)
        (tmp_path/'final-events.jsonl').write_text(json.dumps(final_row)+'\n')
        native.write_text('\n'.join(rows[:2]+[json.dumps(ingress_row),rows[2]])+'\n')
    worker_io.pause = deliver
    async def exercise():
        selected = await worker_io.until(lambda: module.r02c_published_safe_stop_for_policy(io, policy),
            deadline_ns=clock.ns+10_000_000, phase='R02c publication', expected_native_fault_flags=6)
        view = await worker_io.until(lambda: module.r02c_safe_stop_receipt_view_from_ledgers(io, selected, selected),
            deadline_ns=clock.ns+10_000_000, phase='R02c ingress', expected_native_fault_flags=6)
        return selected, module.verify_r02c_safe_stop_close(io, step_index=1,
            policy_receipt=policy, safe_stop_receipt=selected, safe_stop_receipt_view=view,
            safe_stop_fault={'state':state,'received_ns':301})
    selected, result = asyncio.run(exercise())
    assert io.safety.local_training.last_output.sequence == 5
    assert selected.final_publish_sequence == 53 and selected.sequence == 4
    assert result['native_gap_reason'] == 'final_publication_sequence_gap'


def test_r02c_gap_close_uses_captured_fault_status_without_relookup(tmp_path):
    io,policy,stop,view,state=_r02c_gap_close_fixture(tmp_path)
    io.ingress.backend_state=None
    result=verify_r02c_safe_stop_close(io,step_index=1,policy_receipt=policy,
        safe_stop_receipt=stop,safe_stop_receipt_view=view,
        safe_stop_fault={'state':state,'received_ns':301})
    assert result['safe_stop_native_receive_ns']==250
    assert result['safe_stop_final_publish_sequence']==53


def _postmortem_residue_fixture(tmp_path):
    import hashlib
    from mecanum_nav_rl.runtime_simulation.b23_runner import verify_postmortem_residue_attestation

    evidence_root = tmp_path / 'evidence'
    run_id = 'B23_R02B_TEST_001'
    unit = 'b23-r02b-test-001.service'
    run_root = evidence_root / run_id
    run_root.mkdir(parents=True)
    source_commit = 'a' * 40
    packet_raw = json.dumps({'run_id': run_id, 'unit': unit,
        'source_commit': source_commit}, sort_keys=True).encode()
    packet_hash = hashlib.sha256(packet_raw).hexdigest()
    (run_root / 'packet.json').write_bytes(packet_raw)
    raw_paths = {
        'unit_properties': run_root / 'unit_properties.json',
        'postmortem_summary': run_root / 'summary.json',
        'controller_events': run_root / 'controller-events.jsonl',
        'parent_identity': run_root / 'parent-identity.json',
        'parent_events': run_root / 'parent-events.jsonl',
    }
    cgroup_root = tmp_path / 'cgroup'
    cgroup_path = str(cgroup_root / 'user.slice/user-1000.slice/user@1000.service/app.slice' / unit)
    raw_values = {
        'unit_properties': json.dumps({'returncode': 0, 'stdout':
            'Id=' + unit + '\nInvocationID=' + '1' * 32 + '\nActiveState=failed\n'
            'MainPID=0\nControlGroup=\n'}).encode(),
        'postmortem_summary': json.dumps({'run_id': run_id, 'unit': unit,
            'expected_invocation_id': '1' * 32, 'pinned_cgroup_scan': {
                'path': cgroup_path, 'path_exists': False,
                'status': 'path_removed_confirmed', 'errors': [], 'members': []},
            'recorded_pid_checks': [{'pid': 989897, 'present': False}]}).encode(),
        'controller_events': (json.dumps({'event': 'PID_OBSERVATION', 'facts': {
            'pid': 989897, 'start_ticks': 123456}}) + '\n'
            + json.dumps({'event': 'CGROUP_OBSERVATION', 'facts': {
                'status': 'complete_members', 'members': [989897]}}) + '\n').encode(),
        'parent_identity': json.dumps({'run_id': run_id, 'packet_sha256': packet_hash,
            'identity': {'pid': 989897, 'start_ticks': 123456}}).encode(),
        'parent_events': (json.dumps({'event': 'owned_process_output',
            'facts': {'output': 'captured'}}) + '\n').encode(),
    }
    for key, path in raw_paths.items():
        path.write_bytes(raw_values[key])
    evidence_files = {str(raw_paths[key]): hashlib.sha256(raw_values[key]).hexdigest()
        for key in raw_paths}
    attestation_dir = evidence_root / 'B23_POSTMORTEM' / run_id
    attestation_dir.mkdir(parents=True)
    attestation_path = attestation_dir / 'terminal-residue.json'
    record = {
        'schema': 'b23_postmortem_residue/v1', 'run_id': run_id,
        'packet_sha256': packet_hash, 'source_commit': source_commit,
        'unit': unit, 'invocation_id': '1' * 32,
        'terminal_unit': {'invocation_id': '1' * 32, 'active_state': 'failed',
            'main_pid': 0, 'control_group': '', 'result': 'exit-code'},
        'pinned_cgroup': '/user.slice/user-1000.slice/user@1000.service/app.slice/' + unit,
        'process_identities': [{'pid': 989897, 'start_ticks': 123456}],
        'cleanup_ack_present': False,
        'evidence_files': evidence_files,
        'evidence_roles': {key: str(path) for key, path in raw_paths.items()},
        'unparsed_jsonl_tails': [],
    }
    attestation_path.write_text(json.dumps(record, sort_keys=True))
    return (evidence_root, run_id, unit, packet_hash, attestation_path,
        raw_paths['unit_properties'], cgroup_root)


def test_postmortem_residue_requires_packet_bound_raw_evidence_and_absent_cgroup(tmp_path):
    from mecanum_nav_rl.runtime_simulation.b23_runner import (
        verify_postmortem_residue_attestation, verify_previous_run_residue)

    evidence_root, run_id, unit, packet_hash, attestation_path, _raw, cgroup_root = \
        _postmortem_residue_fixture(tmp_path)
    proc_root = tmp_path / 'proc'
    proc_root.mkdir()
    result = verify_postmortem_residue_attestation(attestation_path,
        run_id=run_id, packet_sha256=packet_hash, evidence_root=evidence_root,
        cgroup_root=cgroup_root, proc_root=proc_root)
    assert result['residue_absent'] is True, result
    assert result['cleanup_ack_present'] is False, result
    assert result['cgroup_status'] == 'path_removed_confirmed', result

    guard = tmp_path / 'guards' / run_id
    guard.mkdir(parents=True)
    authority = {'run_id': run_id, 'packet_sha256': packet_hash}
    consumed = {'run_id': run_id, 'packet_sha256': packet_hash}
    (guard / 'authority.json').write_text(json.dumps(authority))
    (guard / 'consumed.json').write_text(json.dumps(consumed))
    verified = verify_previous_run_residue(guard.parent, guard,
        evidence_root=evidence_root, cgroup_root=cgroup_root, proc_root=proc_root)
    assert verified['residue_absent'] is True, verified
    assert verified['postmortem']['cleanup_ack_present'] is False, verified


def test_postmortem_residue_rejects_tampered_or_outside_evidence_and_live_identity(tmp_path):
    from mecanum_nav_rl.runtime_simulation.b23_runner import verify_postmortem_residue_attestation

    evidence_root, run_id, _unit, packet_hash, attestation_path, raw_evidence, cgroup_root = \
        _postmortem_residue_fixture(tmp_path)
    proc_root = tmp_path / 'proc'
    proc_root.mkdir()
    raw_evidence.write_bytes(b'changed')
    with pytest.raises(ValueError, match='raw evidence changed'):
        verify_postmortem_residue_attestation(attestation_path,
            run_id=run_id, packet_sha256=packet_hash, evidence_root=evidence_root,
            cgroup_root=cgroup_root, proc_root=proc_root)

    evidence_root, run_id, _unit, packet_hash, attestation_path, _raw, cgroup_root = \
        _postmortem_residue_fixture(tmp_path / 'second')
    external = tmp_path / 'outside.json'
    external.write_text(attestation_path.read_text())
    with pytest.raises(ValueError, match='outside canonical evidence root'):
        verify_postmortem_residue_attestation(external,
            run_id=run_id, packet_sha256=packet_hash, evidence_root=evidence_root,
            cgroup_root=cgroup_root, proc_root=proc_root)

    evidence_root, run_id, _unit, packet_hash, attestation_path, _raw, cgroup_root = \
        _postmortem_residue_fixture(tmp_path / 'third')
    live_proc = tmp_path / 'live-proc'
    pid_dir = live_proc / '989897'
    pid_dir.mkdir(parents=True)
    fields = ['S'] + ['1'] * 18 + ['123456']
    (pid_dir / 'stat').write_text('989897 (helper) ' + ' '.join(fields))
    with pytest.raises(ValueError, match='process identity still exists'):
        verify_postmortem_residue_attestation(attestation_path,
            run_id=run_id, packet_sha256=packet_hash, evidence_root=evidence_root,
            cgroup_root=cgroup_root, proc_root=live_proc)


def _residue_revalidation_fixture(tmp_path):
    import hashlib
    from mecanum_nav_rl.runtime_simulation.b23_runner import verify_residue_revalidation_attestation

    evidence_root = tmp_path / 'evidence'
    run_id = 'B23_R02B_20261115_001'
    unit = 'b23-r02b-20261115-001.service'
    packet_hash = '39aea4d9253f5f93daac5541e1c82df2a712a508e87432a2701f6e04b9ac1bce'
    cgroup_root = tmp_path / 'cgroup'
    cgroup_path = str(cgroup_root / 'user.slice/user-1000.slice/user@1000.service/app.slice' / unit)
    run_root = evidence_root / 'B23_RESIDUE_REVALIDATION' / run_id
    run_root.mkdir(parents=True)
    identities = [{'pid': 989897, 'start_ticks': 123456}]
    legacy_text = ("sha256 64cb78edb4e73cbc14a11d900ec193df98335fea0c37ef7f58989e04e795da4e\n"
        "identities [{'pid': 989897, 'start_ticks': 123456}]\ncleanup_ack_present False\n")
    source_record_raw = json.dumps({'type': 'response_item', 'payload': {
        'type': 'custom_tool_call_output', 'output': [{'type': 'input_text', 'text': legacy_text}]}}).encode()+b'\n'
    source_session = tmp_path / 'legacy-session.jsonl'
    source_session.write_bytes(source_record_raw)
    property_list = ('Id,LoadState,ActiveState,SubState,Result,InvocationID,ControlGroup,'
        'MainPID,ExecMainPID,ExecMainCode,ExecMainStatus,ExecStart,Type,KillMode,RuntimeMaxUSec,'
        'RuntimeRandomizedExtraUSec,TimeoutStartUSec,TimeoutStopUSec,SendSIGKILL,KillSignal,'
        'FinalKillSignal,Restart,RemainAfterExit,ExecMainExitTimestampMonotonic,MemoryMax,'
        'MemoryCurrent,MemoryPeak,OOMPolicy')
    unit_argv = ['systemctl', '--user', 'show', unit, '--no-pager', '--property=' + property_list]
    unit_stdout = ('Id=' + unit + '\nLoadState=not-found\nActiveState=inactive\nSubState=dead\n'
        'MainPID=0\nControlGroup=\nInvocationID=\n')
    raw = {
        'unit_properties': json.dumps({'argv': unit_argv, 'returncode': 0, 'error': None,
            'stdout': unit_stdout, 'stderr': '', 'stdout_hex': unit_stdout.encode().hex(),
            'stderr_hex': '', 'started_ns': 100, 'completed_ns': 200}).encode(),
        'pinned_cgroup': json.dumps({'path': cgroup_path, 'status': 'path_removed_confirmed',
            'errno': 2, 'errors': [], 'members': [],
            'started_monotonic_ns': 100, 'completed_monotonic_ns': 200}).encode(),
        'process_identities': json.dumps({'identities': identities,
            'observations': [{'pid': 989897, 'state': 'absent'}],
            'started_monotonic_ns': 100, 'completed_monotonic_ns': 200}).encode(),
        'legacy_identity_source': legacy_text.encode(),
        'legacy_source_record': source_record_raw,
    }
    roles = {}
    evidence_files = {}
    for name, value in raw.items():
        path = run_root / (name + '.json' if name != 'legacy_identity_source' else 'legacy-identity-source.txt')
        if name == 'legacy_source_record': path = run_root / 'legacy-source-record.json'
        path.write_bytes(value)
        roles[name] = str(path)
        evidence_files[str(path)] = hashlib.sha256(value).hexdigest()
    record = {'schema': 'b23_residue_revalidation/v1', 'run_id': run_id,
        'packet_sha256': packet_hash, 'unit': unit,
        'pinned_cgroup': '/user.slice/user-1000.slice/user@1000.service/app.slice/' + unit,
        'process_identities': identities, 'historical_verdict': 'UNRECOVERABLE',
        'historical_attestation_sha256': '64cb78edb4e73cbc14a11d900ec193df98335fea0c37ef7f58989e04e795da4e',
        'cleanup_ack_present': False, 'evidence_files': evidence_files, 'evidence_roles': roles,
        'legacy_record_source': {'sha256': hashlib.sha256(source_record_raw).hexdigest(),
            'path': str(source_session), 'line_number': 1}}
    attestation = run_root / 'residue-revalidation.json'
    attestation.write_text(json.dumps(record, sort_keys=True))
    guard = tmp_path / 'guards' / run_id
    guard.mkdir(parents=True)
    (guard / 'authority.json').write_text(json.dumps({'run_id': run_id, 'packet_sha256': packet_hash}))
    (guard / 'consumed.json').write_text(json.dumps({'run_id': run_id, 'packet_sha256': packet_hash}))
    proc_root = tmp_path / 'proc'
    proc_root.mkdir()
    (cgroup_root / 'user.slice/user-1000.slice/user@1000.service/app.slice').mkdir(parents=True)
    return evidence_root, run_id, packet_hash, attestation, cgroup_root, proc_root, guard, roles


def test_residue_revalidation_requires_live_unit_cgroup_and_process_absence(tmp_path):
    import hashlib
    from pathlib import Path
    from mecanum_nav_rl.runtime_simulation.b23_runner import (
        verify_previous_run_residue, verify_residue_revalidation_attestation)

    evidence_root, run_id, packet_hash, attestation, cgroup_root, proc_root, guard, roles = \
        _residue_revalidation_fixture(tmp_path)
    result = verify_residue_revalidation_attestation(attestation, run_id=run_id,
        packet_sha256=packet_hash, evidence_root=evidence_root,
        cgroup_root=cgroup_root, proc_root=proc_root)
    assert result['residue_absent'] is True, result
    assert result['cleanup_ack_present'] is False, result
    assert result['historical_verdict'] == 'UNRECOVERABLE', result
    verified = verify_previous_run_residue(guard.parent, guard,
        evidence_root=evidence_root, cgroup_root=cgroup_root, proc_root=proc_root)
    assert verified['residue_revalidation']['residue_absent'] is True, verified

    unit_path = Path(roles['unit_properties'])
    unit = json.loads(unit_path.read_bytes())
    unit['stdout'] = unit['stdout'].replace('LoadState=not-found', 'LoadState=loaded')
    unit_path.write_text(json.dumps(unit))
    record = json.loads(attestation.read_text())
    record['evidence_files'][str(unit_path)] = hashlib.sha256(unit_path.read_bytes()).hexdigest()
    attestation.write_text(json.dumps(record))
    with pytest.raises(ValueError, match='exact unit absent'):
        verify_residue_revalidation_attestation(attestation, run_id=run_id,
            packet_sha256=packet_hash, evidence_root=evidence_root,
            cgroup_root=cgroup_root, proc_root=proc_root)


def test_residue_revalidation_maps_legacy_absolute_paths_under_explicit_local_root(tmp_path):
    from mecanum_nav_rl.runtime_simulation.b23_runner import (
        verify_previous_run_residue, verify_residue_revalidation_attestation)

    evidence_root, run_id, packet_hash, attestation, cgroup_root, proc_root, guard, _roles = \
        _residue_revalidation_fixture(tmp_path)
    record = json.loads(attestation.read_text())
    recorded_root = Path('/home/hazan/mecanum_runtime_evidence')
    relocated_evidence = {}
    relocated_roles = {}
    for old_path, digest in record['evidence_files'].items():
        relative = Path(old_path).relative_to(evidence_root)
        relocated_evidence[str(recorded_root / relative)] = digest
    for role, old_path in record['evidence_roles'].items():
        relative = Path(old_path).relative_to(evidence_root)
        relocated_roles[role] = str(recorded_root / relative)
    record['evidence_files'] = relocated_evidence
    record['evidence_roles'] = relocated_roles
    attestation.write_text(json.dumps(record, sort_keys=True))

    result = verify_residue_revalidation_attestation(attestation, run_id=run_id,
        packet_sha256=packet_hash, evidence_root=evidence_root,
        recorded_evidence_root=recorded_root,
        cgroup_root=cgroup_root, proc_root=proc_root)
    assert result['residue_absent'] is True
    verified = verify_previous_run_residue(guard.parent, guard,
        evidence_root=evidence_root, recorded_evidence_root=recorded_root,
        cgroup_root=cgroup_root, proc_root=proc_root)
    assert verified['residue_revalidation']['residue_absent'] is True

    record['evidence_files'][str(recorded_root / '..' / 'outside.json')] = '0' * 64
    attestation.write_text(json.dumps(record, sort_keys=True))
    with pytest.raises(ValueError, match='outside pinned root'):
        verify_residue_revalidation_attestation(attestation, run_id=run_id,
            packet_sha256=packet_hash, evidence_root=evidence_root,
            recorded_evidence_root=recorded_root,
            cgroup_root=cgroup_root, proc_root=proc_root)


def test_b23_evidence_root_allows_only_canonical_or_fixed_internal_root(tmp_path):
    from mecanum_nav_rl.runtime_simulation.b23_runner import _resolve_b23_evidence_root

    home = tmp_path / 'home'
    home.mkdir()
    canonical = home / 'mecanum_runtime_evidence'
    local = home / 'mecanum_runtime_evidence_local'
    canonical.mkdir()
    local.mkdir()
    assert _resolve_b23_evidence_root(str(canonical), canonical_root=canonical,
        local_root=local, home_root=home) == canonical
    assert _resolve_b23_evidence_root(str(local), canonical_root=canonical,
        local_root=local, home_root=home) == local
    arbitrary = tmp_path / 'other-evidence'
    arbitrary.mkdir()
    with pytest.raises(ValueError, match='not an approved B2.3 root'):
        _resolve_b23_evidence_root(str(arbitrary), canonical_root=canonical,
            local_root=local, home_root=home)


def test_controller_manifest_does_not_hash_later_stdout_assessment():
    import inspect
    tree = ast.parse(inspect.getsource(runner_module.launch_packet))
    assert not any(isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
        and node.func.id == 'print' for node in ast.walk(tree))


def test_residue_revalidation_rejects_present_pinned_process_identity(tmp_path):
    from mecanum_nav_rl.runtime_simulation.b23_runner import verify_residue_revalidation_attestation

    evidence_root, run_id, packet_hash, attestation, cgroup_root, proc_root, _guard, _roles = \
        _residue_revalidation_fixture(tmp_path)
    pid_path = proc_root / '989897'
    pid_path.mkdir()
    fields = ['S'] + ['1'] * 18 + ['123456']
    (pid_path / 'stat').write_text('989897 (helper) ' + ' '.join(fields))
    with pytest.raises(ValueError, match='remains live'):
        verify_residue_revalidation_attestation(attestation, run_id=run_id,
            packet_sha256=packet_hash, evidence_root=evidence_root,
            cgroup_root=cgroup_root, proc_root=proc_root)


def test_policy_safety_tick_retries_immediately_after_deferred_scan_cutoff():
    io = object.__new__(TrainingWorkerIO)
    io.safety = NS(local_training=None)
    io.events = []
    io.deadline_ns = 1_000
    io.now = lambda: 100
    io.ros_now = lambda: 90
    io.emit = lambda name, facts: io.events.append((name, facts))
    io.descriptor = {'run_id':'test-retry-internal', 'session_id':'session-retry',
        'run_root':'/unused'}
    io.policy_source_id = 31
    io.ingress = NS(lifecycle=NS(episode_generation=1, reset_epoch=2, runtime_generation=3))

    class Adapter:
        def __init__(self):
            self.last_tick_ros_ns = 80
            self._last_deferred_scan_cutoff_ns = None
            self.lock = threading.RLock()
            self.calls = 0

        def tick(self):
            self.calls += 1
            if self.calls == 1:
                self._last_deferred_scan_cutoff_ns = 100
                return
            self.last_tick_ros_ns = 101

    adapter = Adapter()
    adapter.node = NS(get_clock=lambda: NS(now=lambda: NS(nanoseconds=io.ros_now())))
    io.safety.local_training = adapter
    current_ros = {'ns':100}
    io.ros_now = lambda: current_ros['ns']
    receipt = NS(source=1, sequence=7, source_instance_id=31,
        final_publisher_instance_id=34, episode_generation=1, reset_epoch=2,
        runtime_generation=3)
    io.final = NS(publisher_instance_id=34,
        publication_for_source_sequence=lambda **kwargs: receipt if adapter.calls >= 2 else None)

    async def until(predicate, *, deadline_ns, phase, **_kwargs):
        assert deadline_ns == 900
        if phase == 'post-cutoff physics time for immediate POLICY Safety tick':
            current_ros['ns'] = 101
            value = predicate()
            assert value == 101
            return value
        assert phase == 'exact POLICY receipt or pinned publisher cutoff evidence'
        value = predicate()
        assert value['receipt'] is receipt
        return value

    io.until = until
    result = asyncio.run(io.tick_policy_after_deferred_scan_cutoff(
        deadline_ns=900, step_index=7, sample_sequence=42))

    assert result is receipt
    assert adapter.calls == 2
    assert adapter.last_tick_ros_ns == 101
    retry = [facts for name, facts in io.events
        if name == 'POLICY_SAFETY_TICK_RETRIED_AFTER_SCAN_CUTOFF']
    assert retry == [{
        'step_index':7, 'boundary_ns':100, 'crossed_ros_ns':101,
        'tick_before_retry_ros_ns':80, 'tick_after_retry_ros_ns':101,
        'retry_performed':True, 'retry_suppressed_by_receipt':False,
        'steady_ns':100,
    }], retry


def test_policy_safety_tick_retries_when_first_defer_is_already_past_boundary():
    io = object.__new__(TrainingWorkerIO)
    io.safety = NS(local_training=None)
    io.events = []
    io.deadline_ns = 1_000
    io.now = lambda: 100
    io.ros_now = lambda: 101
    io.emit = lambda name, facts: io.events.append((name, facts))
    io.descriptor = {'run_id':'test-retry-past', 'session_id':'session-retry',
        'run_root':'/unused'}
    io.policy_source_id = 32
    io.ingress = NS(lifecycle=NS(episode_generation=1, reset_epoch=2, runtime_generation=3))

    class Adapter:
        def __init__(self):
            self.last_tick_ros_ns = 80
            self._last_deferred_scan_cutoff_ns = None
            self.lock = threading.RLock()
            self.calls = 0

        def tick(self):
            self.calls += 1
            if self.calls == 1:
                # The first steady tick crosses the cutoff and defers, even
                # though the runner's pre-tick ROS sample is already later.
                self._last_deferred_scan_cutoff_ns = 100
                return
            self.last_tick_ros_ns = 101

    adapter = Adapter()
    adapter.node = NS(get_clock=lambda: NS(now=lambda: NS(nanoseconds=io.ros_now())))
    io.safety.local_training = adapter
    receipt = NS(source=1, sequence=8, source_instance_id=32,
        final_publisher_instance_id=35, episode_generation=1, reset_epoch=2,
        runtime_generation=3)
    io.final = NS(publisher_instance_id=35,
        publication_for_source_sequence=lambda **kwargs: receipt if adapter.calls >= 2 else None)

    async def until(*_args, **_kwargs):
        predicate = _args[0]
        if _kwargs.get('phase') == 'exact POLICY receipt or pinned publisher cutoff evidence':
            value = predicate()
            assert value['receipt'] is receipt
            return value
        raise AssertionError('an already crossed cutoff must retry immediately')

    io.until = until
    asyncio.run(io.tick_policy_after_deferred_scan_cutoff(
        deadline_ns=900, step_index=8, sample_sequence=43))

    assert adapter.calls == 2
    assert adapter.last_tick_ros_ns == 101
    retry = [facts for name, facts in io.events
        if name == 'POLICY_SAFETY_TICK_RETRIED_AFTER_SCAN_CUTOFF']
    assert retry == [{
        'step_index':8, 'boundary_ns':100, 'crossed_ros_ns':101,
        'tick_before_retry_ros_ns':80, 'tick_after_retry_ros_ns':101,
        'retry_performed':True, 'retry_suppressed_by_receipt':False,
        'steady_ns':100,
    }], retry


def test_policy_safety_tick_retries_after_exact_final_publisher_deferral(tmp_path):
    io = object.__new__(TrainingWorkerIO)
    io.events = []
    io.deadline_ns = 1_000
    io.now = lambda: 100
    io.ros_now = lambda: 100
    io.emit = lambda name, facts: io.events.append((name, facts))
    io.descriptor = {'run_id':'test-publisher-deferral', 'session_id':'session-deferral',
        'run_root':str(tmp_path)}
    io.policy_source_id = 41
    io.final = NS(publisher_instance_id=42,
        publication_for_source_sequence=lambda **_kwargs: receipt if adapter.calls >= 2 else None)
    identity = [5, 6, 7]
    io.ingress = NS(lifecycle=NS(episode_generation=5, reset_epoch=6, runtime_generation=7))
    io._final_events_offset = 0
    io._final_events_partial = b''
    io._final_policy_deferral_events = []

    class Adapter:
        def __init__(self):
            self.last_tick_ros_ns = 90
            self._last_deferred_scan_cutoff_ns = None
            self.lock = threading.RLock()
            self.calls = 0

        def tick(self):
            self.calls += 1
            # Reproduce R08: Safety accepted the candidate and advanced its
            # tick timestamp, but the separate publisher deferred its output.
            self.last_tick_ros_ns = 100 if self.calls == 1 else 101

    adapter = Adapter()
    adapter.node = NS(get_clock=lambda: NS(now=lambda: NS(nanoseconds=io.ros_now())))
    io.safety = NS(local_training=adapter)
    receipt = NS(source=1, sequence=9, source_instance_id=41,
        final_publisher_instance_id=42, episode_generation=5, reset_epoch=6,
        runtime_generation=7)
    current_ros = {'ns':100}
    io.ros_now = lambda: current_ros['ns']
    publisher_event_path = Path(io.descriptor['run_root'])/'final-events.jsonl'
    raw_event = json.dumps({'run_id':io.descriptor['run_id'],
        'event':'FINAL_POLICY_PUBLICATION_DEFERRED_BEFORE_SCAN_CUTOFF',
        'facts':{'source_sequence':9, 'source_instance_id':41, 'identity':identity,
            'session_id':'session-deferral', 'publisher_instance_id':42,
            'boundary_ns':200, 'source_stamp_ns':190}}).encode() + b'\n'

    async def until(predicate, *, deadline_ns, phase, **_kwargs):
        assert deadline_ns == 900
        if phase == 'exact POLICY receipt or pinned publisher cutoff evidence':
            value = predicate()
            if value is not None and 'receipt' in value:
                return value
            publisher_event_path.parent.mkdir(parents=True, exist_ok=True)
            with publisher_event_path.open('ab') as stream:
                stream.write(raw_event)
            value = predicate()
            assert value['deferred']['facts']['source_sequence'] == 9
            return value
        assert phase == 'post-cutoff physics time for immediate POLICY Safety tick'
        current_ros['ns'] = 201
        value = predicate()
        assert value == 201
        return value

    io.until = until
    asyncio.run(io.tick_policy_after_deferred_scan_cutoff(
        deadline_ns=900, step_index=9, sample_sequence=52))

    assert adapter.calls == 2
    retry = [facts for name, facts in io.events
        if name == 'POLICY_SAFETY_TICK_RETRIED_AFTER_SCAN_CUTOFF']
    assert retry == [{
        'step_index':9, 'boundary_ns':200, 'crossed_ros_ns':201,
        'tick_before_retry_ros_ns':100, 'tick_after_retry_ros_ns':101,
        'retry_performed':True, 'retry_suppressed_by_receipt':False,
        'steady_ns':100,
    }], retry


def test_policy_safety_tick_does_not_retry_if_exact_receipt_arrives_at_cutoff():
    io = object.__new__(TrainingWorkerIO)
    io.events = []
    io.deadline_ns = 1_000
    io.now = lambda: 100
    io.ros_now = lambda: clock['ns']
    io.emit = lambda name, facts: io.events.append((name, facts))
    io.descriptor = {'run_id':'test-receipt-race', 'session_id':'session-race',
        'run_root':'/unused'}
    io.policy_source_id = 51
    io.ingress = NS(lifecycle=NS(episode_generation=8, reset_epoch=9, runtime_generation=10))
    clock = {'ns':100}

    class Adapter:
        def __init__(self):
            self.last_tick_ros_ns = 90
            self._last_deferred_scan_cutoff_ns = None
            self.lock = threading.RLock()
            self.calls = 0

        def tick(self):
            self.calls += 1
            self.last_tick_ros_ns = 100

    adapter = Adapter()
    adapter.node = NS(get_clock=lambda: NS(now=lambda: NS(nanoseconds=io.ros_now())))
    io.safety = NS(local_training=adapter)
    receipt = NS(source=1, sequence=4, source_instance_id=51,
        final_publisher_instance_id=52, episode_generation=8, reset_epoch=9,
        runtime_generation=10)
    io.final = NS(publisher_instance_id=52,
        publication_for_source_sequence=lambda **_kwargs: receipt if clock['ns'] > 200 else None)

    async def until(predicate, *, deadline_ns, phase, **_kwargs):
        assert deadline_ns == 900
        if phase == 'exact POLICY receipt or pinned publisher cutoff evidence':
            value = predicate()
            assert value['deferred']['facts']['source_sequence'] == 4
            return value
        assert phase == 'post-cutoff physics time for immediate POLICY Safety tick'
        clock['ns'] = 201
        value = predicate()
        assert value == 201
        return value

    io.until = until
    # The first tick succeeded at the Safety layer. Model the publisher's
    # exact deferral record already in its live file before the runner waits.
    io._final_events_offset = 0
    io._final_events_partial = b''
    io._final_policy_deferral_events = [{
        'run_id':'test-receipt-race',
        'event':'FINAL_POLICY_PUBLICATION_DEFERRED_BEFORE_SCAN_CUTOFF',
        'facts':{'source_sequence':4, 'source_instance_id':51,
            'identity':[8,9,10], 'session_id':'session-race',
            'publisher_instance_id':52, 'boundary_ns':200}}]
    io._refresh_final_policy_deferral_events = lambda: None

    asyncio.run(io.tick_policy_after_deferred_scan_cutoff(
        deadline_ns=900, step_index=4, sample_sequence=61))
    assert adapter.calls == 1
    retry = [facts for name, facts in io.events
        if name == 'POLICY_SAFETY_TICK_RETRIED_AFTER_SCAN_CUTOFF']
    assert retry == [{
        'step_index':4, 'boundary_ns':200, 'crossed_ros_ns':201,
        'tick_before_retry_ros_ns':100, 'tick_after_retry_ros_ns':100,
        'retry_performed':False, 'retry_suppressed_by_receipt':True,
        'steady_ns':100,
    }], retry


def test_policy_cutoff_record_is_consumed_while_waiting_for_later_receipt(tmp_path):
    from mecanum_nav_rl_interfaces.msg import FinalIssuedCommandReceipt

    io = object.__new__(TrainingWorkerIO)
    io.events = []
    io.now = time.monotonic_ns
    started_ns = io.now()
    io.deadline_ns = started_ns + 150_000_000
    io.ros_now = lambda: 201
    io.emit = lambda name, facts: io.events.append((name, facts))
    io.check = lambda **_kwargs: None
    io.descriptor = {'run_id':'test-cutoff-consumption', 'session_id':'session-cutoff',
        'run_root':str(tmp_path)}
    io.policy_source_id = 71
    io.ingress = NS(lifecycle=NS(episode_generation=3, reset_epoch=4, runtime_generation=5))
    io._final_events_offset = 0
    io._final_events_partial = b''
    io._final_policy_deferral_events = []

    class Adapter:
        def __init__(self):
            self.last_tick_ros_ns = 100
            self._last_deferred_scan_cutoff_ns = None
            self.lock = threading.RLock()
            self.calls = 0

        def tick(self):
            self.calls += 1
            self.last_tick_ros_ns = 101 if self.calls == 1 else 202

    adapter = Adapter()
    adapter.node = NS(get_clock=lambda: NS(now=lambda: NS(nanoseconds=io.ros_now())))
    io.safety = NS(local_training=adapter)
    receipt = NS(source=FinalIssuedCommandReceipt.SOURCE_POLICY, sequence=6,
        source_instance_id=71, final_publisher_instance_id=72,
        episode_generation=3, reset_epoch=4, runtime_generation=5)
    available = {'receipt':None}
    io.final = NS(publisher_instance_id=72,
        publication_for_source_sequence=lambda **_kwargs: available['receipt'])
    io.pause_calls = 0

    async def pause(duration):
        assert 0 < duration <= 0.002
        io.pause_calls += 1
        await asyncio.sleep(duration)
        available['receipt'] = receipt

    io.pause = pause
    publisher_event_path = tmp_path / 'final-events.jsonl'
    publisher_event_path.write_text(json.dumps({
        'run_id':io.descriptor['run_id'],
        'event':'FINAL_POLICY_PUBLICATION_DEFERRED_AT_SCAN_CUTOFF',
        'facts':{'source_sequence':6, 'source_instance_id':71,
            'identity':[3,4,5], 'session_id':'session-cutoff',
            'publisher_instance_id':72, 'boundary_ns':200,
            'source_stamp_ns':190},
    }) + '\n')

    asyncio.run(io.tick_policy_after_deferred_scan_cutoff(
        deadline_ns=io.deadline_ns, step_index=6, sample_sequence=80))

    retries = [facts for name, facts in io.events
        if name == 'POLICY_SAFETY_TICK_RETRIED_AFTER_SCAN_CUTOFF']
    assert available['receipt'] is receipt, {
        'retry_count':len(retries), 'pause_calls':io.pause_calls,
        'adapter_calls':adapter.calls, 'events':io.events}
    assert io.pause_calls == 1, {'pause_calls':io.pause_calls, 'events':io.events}
    assert adapter.calls == 2, {'adapter_calls':adapter.calls, 'events':io.events}
    assert [row['boundary_ns'] for row in retries] == [200], retries


@pytest.mark.parametrize(('phase_ns','expected_remaining_ns','ready'), [
    (0, 0, False),
    (10_000_000, 90_000_000, True),
    (30_000_000, 70_000_000, True),
    (40_000_000, 60_000_000, False),
    (80_000_000, 20_000_000, False),
])
def test_policy_bind_uses_earlier_window_for_measured_ack_path(
        phase_ns, expected_remaining_ns, ready):
    remaining = policy_bind_launch_window_remaining_ns(2_400_000_000 + phase_ns, 100_000_000)
    assert remaining == expected_remaining_ns
    assert policy_bind_launch_window_ready(remaining) is ready


@pytest.mark.parametrize(('remaining_ns','ready'), [
    (49_000_000, False), (50_000_000, True), (60_000_000, True),
    (70_000_000, True), (71_000_000, False),
])
def test_r02c_uses_earlier_policy_bind_window(remaining_ns, ready):
    assert policy_bind_launch_window_ready(
        remaining_ns, window_ns=(50_000_000, 70_000_000)) is ready


@pytest.mark.parametrize(('remaining_ns','ready'), [
    (9_000_000, False), (10_000_000, True), (25_000_000, True),
    (40_000_000, True), (41_000_000, False),
])
def test_r08_late_scan_bind_window_keeps_post_cutoff_retry_inside_watchdog(
        remaining_ns, ready):
    assert policy_bind_launch_window_ready(
        remaining_ns, window_ns=(10_000_000, 40_000_000)) is ready


@pytest.mark.parametrize(('remaining_ns','ready'), [
    (24_999_999, False), (25_000_000, True), (30_000_000, True),
    (35_000_000, True), (35_000_001, False),
])
def test_r08_selected_receipt_phase_preserves_measured_post_bind_margin(
        remaining_ns, ready):
    from mecanum_nav_rl.runtime_simulation.b23_runner import R08_POLICY_BIND_WINDOW_NS

    assert R08_POLICY_BIND_WINDOW_NS == (25_000_000, 35_000_000)
    assert policy_bind_launch_window_ready(
        remaining_ns, window_ns=R08_POLICY_BIND_WINDOW_NS) is ready
    if ready:
        # The exact selected receipt is fenced before bind. Admission and
        # application join proceed in parallel; measured post-bind readiness
        # is at most 90 ms, followed by one 10 ms physics publication step.
        bind_phase_ns = 100_000_000 - remaining_ns
        for pipeline_ns in (80_000_000, 90_000_000):
            policy_phase_ns = (bind_phase_ns + pipeline_ns) % 100_000_000
            publisher_phase_ns = policy_phase_ns + 10_000_000
            assert publisher_phase_ns < 100_000_000
            assert 100_000_000 - publisher_phase_ns > 10_000_000


@pytest.mark.parametrize(('native_age_ns','eligible'), [
    (0, True), (19_999_999, True), (20_000_000, True),
    (20_000_001, False), (35_638_689, False), (100_000_000, False),
    (-1, False), (True, False),
])
def test_r08_reselects_exact_zero_when_bind_leaves_under_80ms_watchdog_headroom(
        native_age_ns, eligible):
    from mecanum_nav_rl.runtime_simulation.b23_runner import (
        R08_MIN_BIND_WATCHDOG_HEADROOM_NS,
        r08_zero_application_has_watchdog_headroom,
    )

    assert R08_MIN_BIND_WATCHDOG_HEADROOM_NS == 80_000_000
    assert r08_zero_application_has_watchdog_headroom(native_age_ns) is eligible


@pytest.mark.parametrize(('ros_ns','period_ns'), [(-1, 100), (0, 0), (True, 100)])
def test_policy_bind_scan_window_rejects_invalid_clock_inputs(ros_ns, period_ns):
    with pytest.raises(ValueError):
        policy_bind_launch_window_remaining_ns(ros_ns, period_ns)


@pytest.mark.parametrize(('trigger_success','reanchor'), [
    (True, True), (False, True), (True, False),
])
def test_reset_l1_bind_dispatches_on_actual_event_before_trigger_ack(trigger_success, reanchor):
    """Reset binding starts on L1; stale W0 watchdog is tolerated only until exact status recovery."""
    from std_srvs.srv import Trigger
    from mecanum_nav_rl_interfaces.msg import SafetyLifecycleState, SimulationContactState

    io, clock = worker()
    io.deadline_ns = clock.ns + 1_000_000_000
    io.calls = []
    old = SafetyLifecycleState()
    old.sequence = 4
    io.ingress.lifecycle = old
    io.descriptor = {'session_id':'session', 'config_hash':'a' * 64,
        'backend_instance_id':77}
    io.ingress.backend_state = NS(status_sequence=20, fault_flags=0,
        session_id='session', config_hash='a' * 64, backend_instance_id=77,
        episode_generation=1, reset_epoch=2, runtime_generation=4,
        physics_iteration=4, local_zero_override=True, actuator_inhibited=True)
    next_state = SafetyLifecycleState()
    next_state.sequence = 5
    next_state.episode_generation = 2
    next_state.reset_epoch = 3
    next_state.runtime_generation = 4
    next_state.primary_state = next_state.PRIMARY_ACTIVE
    next_state.barrier_state = next_state.BARRIER_NON_READY
    next_state.motion_permitted = False
    next_state.header.frame_id = 'map'
    next_state.barrier_stamp.sec = 1
    next_state.barrier_stamp.nanosec = 100

    events = []
    io.events = events
    io.trigger_type = Trigger
    trigger_future = None
    pause_count = 0

    class TriggerClient:
        def service_is_ready(self):
            return True

        def call_async(self, _request):
            nonlocal trigger_future
            trigger_future = asyncio.get_running_loop().create_future()
            events.append(('trigger_submitted', clock.now()))
            return trigger_future

    io.reset_client = TriggerClient()
    io.final = NS(publisher_instance_id=61)
    io.policy_source_id = 62
    io.safe_stop_source_id = 63
    io.safety = NS(local_training=NS(safe_stop_sequence=17))

    class Control:
        async def transact(self, operation, *, deadline_ns, **fields):
            assert operation == 6  # OP_BIND_RESET_CONTEXT in the pinned interface.
            assert fields['lifecycle_sequence'] == 5
            assert fields['episode_generation'] == 2
            assert fields['reset_epoch'] == 3
            assert fields['runtime_generation'] == 4
            assert deadline_ns > clock.now()
            events.append(('bind_started', clock.now()))
            await asyncio.sleep(0)
            events.append(('bind_ack', clock.now()))
            io.ingress.backend_state = NS(status_sequence=21,
                fault_flags=(0 if reanchor else SimulationContactState.FAULT_COMMAND_STALE),
                session_id='session', config_hash='a' * 64, backend_instance_id=77,
                episode_generation=2, reset_epoch=3, runtime_generation=4,
                physics_iteration=7, local_zero_override=True, actuator_inhibited=True)
            return NS(request=NS(request_sequence=18), response_bytes=b'bind-ack',
                response=NS(applied_physics_iteration=7, applied_binding_revision=2))

    io.control = Control()

    async def pause(seconds):
        nonlocal pause_count
        await clock.pause(seconds)
        pause_count += 1
        if pause_count == 2:
            io.ingress.lifecycle = next_state
            io.ingress.backend_state = NS(status_sequence=20, fault_flags=
                SimulationContactState.FAULT_COMMAND_STALE,
                session_id='session', config_hash='a' * 64, backend_instance_id=77,
                episode_generation=1, reset_epoch=2, runtime_generation=4,
                physics_iteration=5, local_zero_override=True, actuator_inhibited=True)
            events.append(('lifecycle_event', clock.now()))
        if pause_count == 7:
            events.append(('trigger_response', clock.now()))
            trigger_future.set_result(Trigger.Response(success=trigger_success, message='recorded'))

    io.pause = pause
    original_emit = io.emit
    io.emit = lambda name, fields: events.append((name, dict(fields)))

    async def exercise():
        if trigger_success:
            if reanchor:
                state, ack = await io.reset_lifecycle_and_bind(deadline_ns=io.deadline_ns)
                assert state.sequence == 5
                assert ack.request.request_sequence == 18
            else:
                with pytest.raises(TimeoutError, match='native reset bind zero-watchdog re-anchor'):
                    await io.reset_lifecycle_and_bind(deadline_ns=io.deadline_ns)
        else:
            with pytest.raises(RuntimeError, match='late/negative actual ACK'):
                await io.reset_lifecycle_and_bind(deadline_ns=io.deadline_ns)

    try:
        asyncio.run(asyncio.wait_for(exercise(), timeout=1.0))
    finally:
        io.emit = original_emit

    names = [item[0] for item in events]
    assert names.index('trigger_submitted') < names.index('lifecycle_event')
    assert names.index('lifecycle_event') < names.index('bind_started')
    assert names.index('bind_started') < names.index('trigger_response')
    if trigger_success:
        assert names.index('trigger_response') < names.index('bind_ack') or names.index('bind_ack') < names.index('trigger_response')
        if reanchor:
            assert 'RESET_L1_EVENT_BIND_CONCURRENT_ACKS' in names
            assert 'RESET_L1_ZERO_WATCHDOG_REANCHORED' in names
            assert events[names.index('RESET_L1_ZERO_WATCHDOG_REANCHORED')][1]['fault_flags'] == 0
        else:
            assert 'RESET_L1_EVENT_BIND_CONCURRENT_ACKS' in names
            assert 'RESET_L1_ZERO_WATCHDOG_REANCHORED' not in names
    else:
        assert 'RESET_L1_EVENT_BIND_CONCURRENT_ACKS' not in names


@pytest.mark.parametrize(('case','error','extra'), [
    ('R06a', ValueError('measured XY reset error exceeds 0.01 m'),
        [('B23_R06A_SET_POSE_TARGET_MUTATED', {'actual_target':{'x_m':.25}})]),
    ('R06b', ValueError('standstill measurement has a missing physics iteration'),
        [('B23_R06B_PHYSICS_ITERATION_OMITTED', {'iteration':103,'stamp_ns':1_030_000_000})]),
    ('R06c', TimeoutError('observation0 did not confirm within reset deadline'),
        [('B23_R06C_FAULT_ARMED', {'zero_anchor_sequence':25})]),
])
def test_r06_fault_verifier_requires_real_reason_and_preserves_inhibit(tmp_path, case, error, extra):
    from mecanum_nav_rl_interfaces.msg import LocalTrainingSafetyInput
    from mecanum_nav_rl.runtime_simulation.b23_runner import verify_r06_reset_fault

    root = tmp_path / case
    root.mkdir()
    events = list(extra)
    if case == 'R06c':
        events.append(('B1_RESET_STARTED', {'cutoff_pending':True}))
    io = NS(events=events, descriptor={'run_root':str(root)},
        ingress=NS(admission_state=LocalTrainingSafetyInput.ADMISSION_INHIBITED,
            last_published_admission_state=LocalTrainingSafetyInput.ADMISSION_INHIBITED,
            backend_state=NS(local_zero_override=True)),
        safety=NS(local_training=NS(policy_hold=True)),
        _r06c_held_receipts=[{'final_publish_sequence':26,'wire_sha256':'a'*64}],
        _r06c_reset_deadline_ns=15_000_000_000)
    outcome = verify_r06_reset_fault(io, case=case, error=error,
        anchor_sequence=25 if case == 'R06c' else None)
    assert outcome['expected_rejection'] is True, outcome
    assert outcome['no_observation0_commit'] is True, outcome
    assert outcome['no_policy_issuance'] is True, outcome
    assert outcome['policy_inhibited'] is True, outcome


def _write_r08_motion_fixture(root, *, velocities=None, gap_at=None):
    import hashlib
    import json
    from rclpy.serialization import serialize_message
    from nav_msgs.msg import Odometry
    from mecanum_nav_rl_interfaces.msg import FinalIssuedCommandReceipt, SimulationContactState

    default_velocities = {
        0:(0.03,0.0,0.0), 1:(-0.03,0.0,0.0), 2:(0.0,0.03,0.0),
        3:(0.0,0.0,0.06), 4:(0.03,0.03,0.0), 5:(0.03,-0.03,0.06),
    }
    if velocities:
        default_velocities.update(velocities)
    velocities = default_velocities
    identities = [(n+1,n+1,n+2) for n in range(30)]
    adapter_rows = []
    for episode, identity in enumerate(identities):
        steps = 34 if episode < 10 else 33
        for step in range(1, steps+1):
            adapter_rows.append({'event':'policy_adapter_issued','facts':{
                'identity':list(identity),'sequence':step,'step_index':step,
                'transition_id':f't-{episode}-{step}','steady_ns':episode*10**9+step}})

    published_rows, applied_rows, physics_rows = [], [], []
    iteration = 1
    for episode in range(6):
        identity = identities[episode]
        transition_id = f't-{episode}-6'
        publisher_id, publish_sequence = 1000+episode, 2000+episode
        receipt = FinalIssuedCommandReceipt()
        receipt.source = receipt.SOURCE_POLICY
        receipt.episode_generation, receipt.reset_epoch, receipt.runtime_generation = identity
        receipt.step_index, receipt.sequence = 6, 6
        receipt.transition_id = transition_id
        receipt.final_publisher_instance_id = publisher_id
        receipt.final_publish_sequence = publish_sequence
        vx, vy, wz = velocities[episode]
        receipt.final_command.linear.x = float(vx)
        receipt.final_command.linear.y = float(vy)
        receipt.final_command.angular.z = float(wz)
        receipt_cdr = serialize_message(receipt).hex()
        published_rows.append({'event':'policy_final_published','facts':{
            'identity':list(identity),'receipt_cdr_hex':receipt_cdr,
            'transition_id':transition_id,'source_sequence':6,
            'publisher_instance_id':publisher_id,'publish_sequence':publish_sequence}})

        first_stamp = 1_000_000_000 + episode*200_000_000
        first_iteration = iteration
        status_at_apply = SimulationContactState()
        status_at_apply.header.frame_id = 'b2_training_arena'
        status_at_apply.header.stamp.sec, status_at_apply.header.stamp.nanosec = divmod(first_stamp, 1_000_000_000)
        status_at_apply.session_id, status_at_apply.config_hash = 'session', 'config'
        status_at_apply.backend_instance_id = 3000
        status_at_apply.episode_generation, status_at_apply.reset_epoch, status_at_apply.runtime_generation = identity
        status_at_apply.physics_iteration = first_iteration
        status_at_apply.applied_receipt_valid = True
        status_at_apply.applied_final_publisher_instance_id = publisher_id
        status_at_apply.applied_final_publish_sequence = publish_sequence
        status_at_apply.applied_physics_iteration = first_iteration
        status_at_apply.applied_sim_stamp.sec, status_at_apply.applied_sim_stamp.nanosec = divmod(first_stamp, 1_000_000_000)
        applied_rows.append({'event':'policy_backend_applied','facts':{
            'identity':list(identity),'status_cdr_hex':serialize_message(status_at_apply).hex(),
            'transition_id':transition_id,'publisher_instance_id':publisher_id,
            'publish_sequence':publish_sequence,'iteration':first_iteration,'stamp_ns':first_stamp}})

        for sample_index in range(11):
            stamp = first_stamp + sample_index*10_000_000
            if gap_at == (episode,sample_index):
                stamp += 10_000_000
            current_iteration = iteration
            status = SimulationContactState()
            status.header.frame_id = 'b2_training_arena'
            status.header.stamp.sec, status.header.stamp.nanosec = divmod(stamp, 1_000_000_000)
            status.session_id, status.config_hash = 'session', 'config'
            status.backend_instance_id = 3000
            status.episode_generation, status.reset_epoch, status.runtime_generation = identity
            status.schema_version = status.SCHEMA_VERSION
            status.status_sequence = current_iteration
            status.physics_iteration = current_iteration
            status.applied_receipt_valid = True
            status.applied_final_publisher_instance_id = publisher_id
            status.applied_final_publish_sequence = publish_sequence
            status.applied_physics_iteration = first_iteration
            status.applied_sim_stamp.sec, status.applied_sim_stamp.nanosec = divmod(first_stamp, 1_000_000_000)
            oracle = Odometry()
            oracle.header.frame_id, oracle.child_frame_id = 'world', 'base_link'
            oracle.header.stamp.sec, oracle.header.stamp.nanosec = divmod(stamp, 1_000_000_000)
            oracle.twist.twist.linear.x, oracle.twist.twist.linear.y, oracle.twist.twist.angular.z = (
                float(value) for value in velocities[episode])
            status_cdr = serialize_message(status)
            oracle_cdr = serialize_message(oracle)
            physics_rows.append({'event':'PHYSICS_PAIR','run_id':'R08-TEST',
                'invocation_id':'inv-test','role':'worker','facts':{
                    'iteration':current_iteration,'stamp_ns':stamp,
                    'physics_iteration':status.physics_iteration,
                    'backend_schema_version':status.schema_version,
                    'status_sequence':status.status_sequence,
                    'backend_frame_id':status.header.frame_id,
                    'backend_stamp_ns':stamp,'oracle_stamp_ns':stamp,
                    'oracle_frame_id':oracle.header.frame_id,
                    'oracle_child_frame_id':oracle.child_frame_id,
                    'body_twist':[oracle.twist.twist.linear.x,
                        oracle.twist.twist.linear.y,oracle.twist.twist.angular.z],
                    'oracle_sha256':hashlib.sha256(oracle_cdr).hexdigest(),
                    'backend_sha256':hashlib.sha256(status_cdr).hexdigest(),
                    'identity':list(identity),'session_id':'session','config_hash':'config',
                    'backend_instance_id':3000,
                    'applied_final_publisher_instance_id':publisher_id,
                    'applied_final_publish_sequence':publish_sequence,
                    'applied_receipt_valid':True,'actuator_inhibited':False,
                    'local_zero_override':False,'paused':False,'contact_active':False,
                    'fault_flags':0,'applied_physics_iteration':first_iteration,
                    'applied_sim_stamp_ns':first_stamp}})
            iteration += 1

    for filename, rows in (
        ('policy_adapter_issued.jsonl',adapter_rows),
        ('policy_final_published.jsonl',published_rows),
        ('policy_backend_applied.jsonl',applied_rows),
        ('worker-events.jsonl',physics_rows),
    ):
        role = 'final' if filename == 'policy_final_published.jsonl' else 'worker'
        (root/filename).write_text(''.join(json.dumps({**row,'role':role,
            'run_id':'R08-TEST','invocation_id':'inv-test'})+'\n' for row in rows))


def test_r08_motion_coverage_uses_consecutive_bound_physics_receipts(tmp_path):
    from mecanum_nav_rl.runtime_simulation.b23_runner import _r08_motion_coverage

    _write_r08_motion_fixture(tmp_path)
    result = _r08_motion_coverage(tmp_path, run_id='R08-TEST', invocation_id='inv-test',
        session_id='session', config_hash='config', backend_instance_id=3000)
    assert set(result['motion_windows']) == {
        'forward','reverse','lateral','rotation','diagonal','mixed'}
    assert all(window['sample_count'] == 11
        and window['last_stamp_ns']-window['first_stamp_ns'] == 100_000_000
        for window in result['motion_windows'].values()), result


@pytest.mark.parametrize(('velocities','gap_at'), [
    ({0:(0.01,0,0)},None),
    (None,(0,5)),
])
def test_r08_motion_coverage_rejects_below_threshold_or_physics_gap(
        tmp_path, velocities, gap_at):
    from mecanum_nav_rl.runtime_simulation.b23_runner import _r08_motion_coverage

    _write_r08_motion_fixture(tmp_path, velocities=velocities, gap_at=gap_at)
    with pytest.raises(RuntimeError, match='R08 motion coverage missing'):
        _r08_motion_coverage(tmp_path, run_id='R08-TEST', invocation_id='inv-test',
            session_id='session', config_hash='config', backend_instance_id=3000)


def test_worker_batches_preserve_rclpy_ready_iterator_across_budget_boundaries():
    """Đổi timeout làm rclpy bỏ iterator, có thể bỏ đói status sau oracle."""
    from rclpy.executors import Executor, TimeoutException
    calls = []
    class Handler:
        def __init__(self, topic): self.topic = topic
        def __call__(self): calls.append(self.topic)
        def exception(self): return None
        def result(self): return None
    class ReadyExecutor:
        wait_for_ready_callbacks = Executor.wait_for_ready_callbacks
        _cb_iter = None
        _last_args = None
        _last_kwargs = None
        def _wait_for_ready_callbacks(self, **kwargs):
            for topic in ('clock', 'oracle', 'status'):
                yield Handler(topic), None, None
            raise TimeoutException()
    executor = ReadyExecutor()
    for _ in range(2):
        spin_ready_callback_batch(executor, now_ns=lambda: 0,
            max_callbacks=2, wait_timeout_s=0.002)
    assert calls == ['clock', 'oracle', 'status']


def test_policy_retry_waits_for_safety_clock_not_only_worker_clock():
    io = object.__new__(TrainingWorkerIO)
    io.events = []
    io.deadline_ns = 1000
    io.now = lambda: 100
    io.ros_now = lambda: 101
    io.emit = lambda name, facts: io.events.append((name, facts))
    io.descriptor = {'run_id': 'dual-clock', 'session_id': 'session', 'run_root': '/unused'}
    io.policy_source_id = 31
    io.ingress = NS(lifecycle=NS(episode_generation=1, reset_epoch=2, runtime_generation=3))
    safety_ros = {'ns': 100}
    class Adapter:
        def __init__(self):
            self.last_tick_ros_ns = 80
            self._last_deferred_scan_cutoff_ns = None
            self.lock = threading.RLock()
            self.calls = 0
            self.node = NS(get_clock=lambda: NS(now=lambda: NS(nanoseconds=safety_ros['ns'])))
        def tick(self):
            self.calls += 1
            if self.calls == 1:
                self._last_deferred_scan_cutoff_ns = 100
                return
            assert safety_ros['ns'] > 100, 'Safety clock is still on the cutoff'
            self.last_tick_ros_ns = safety_ros['ns']
    adapter = Adapter()
    io.safety = NS(local_training=adapter)
    receipt = NS(source=1, sequence=7, source_instance_id=31,
        final_publisher_instance_id=34, episode_generation=1, reset_epoch=2,
        runtime_generation=3)
    io.final = NS(publisher_instance_id=34,
        publication_for_source_sequence=lambda **kwargs: receipt if adapter.calls >= 2 else None)
    async def until(predicate, *, deadline_ns, phase, **kwargs):
        if phase == 'post-cutoff physics time for immediate POLICY Safety tick':
            assert predicate() is None
            safety_ros['ns'] = 101
            value = predicate()
            assert value is not None
            return value
        assert phase == 'exact POLICY receipt or pinned publisher cutoff evidence'
        return predicate()
    io.until = until
    result = asyncio.run(io.tick_policy_after_deferred_scan_cutoff(
        deadline_ns=900, step_index=7, sample_sequence=42))
    assert result is receipt
    assert adapter.calls == 2


def test_live_policy_cutoff_retry_checks_clocks_identity_and_receipt():
    from builtin_interfaces.msg import Time
    from mecanum_nav_rl_interfaces.msg import FinalIssuedCommandReceipt
    io = object.__new__(TrainingWorkerIO)
    clock = {'worker': 201, 'safety': 200}
    calls = []
    adapter = NS(lock=threading.RLock(), stream_enabled=True, policy_hold=False,
        node=NS(get_clock=lambda: NS(now=lambda: NS(nanoseconds=clock['safety']))),
        tick=lambda: calls.append('tick'))
    io.safety = NS(local_training=adapter)
    io.ros_now = lambda: clock['worker']
    io.now = lambda: 500
    io.policy_source_id = 31
    io.ingress = NS(lifecycle=NS(episode_generation=1, reset_epoch=2, runtime_generation=3))
    adapter.command = NS(source=1, sequence=7, source_instance_id=31,
        episode_generation=1, reset_epoch=2, runtime_generation=3)
    io.emit = lambda name, facts: calls.append((name, facts))
    io._final_policy_deferral_for = lambda **kwargs: {'facts': {'boundary_ns': 200}}
    receipt = FinalIssuedCommandReceipt()
    receipt.header.stamp = Time(nanosec=199)
    receipt.source = receipt.SOURCE_POLICY
    receipt.sequence = 7
    receipt.source_instance_id = 31
    receipt.episode_generation, receipt.reset_epoch, receipt.runtime_generation = 1, 2, 3
    io.final = NS(publication_for_source_sequence=lambda **kwargs: receipt)
    assert io.retry_live_policy_cutoff_if_due(step_index=7, identity=(1,2,3), last_boundary_ns=100) == 100
    assert not calls
    clock['safety'] = 201
    assert io.retry_live_policy_cutoff_if_due(step_index=7, identity=(1,2,3), last_boundary_ns=100) == 200
    assert calls[0] == 'tick'
    calls.clear()
    receipt.header.stamp = Time(nanosec=201)
    assert io.retry_live_policy_cutoff_if_due(step_index=7, identity=(1,2,3), last_boundary_ns=100) == 200
    assert not calls
    receipt.header.stamp = Time(nanosec=199)
    adapter.policy_hold = True
    assert io.retry_live_policy_cutoff_if_due(step_index=7, identity=(1,2,3), last_boundary_ns=100) == 200
    assert not calls


def test_live_cutoff_retry_uses_exact_publisher_record_before_receipt_callback(tmp_path):
    from builtin_interfaces.msg import Time
    from mecanum_nav_rl_interfaces.msg import FinalIssuedCommandReceipt
    io = object.__new__(TrainingWorkerIO)
    io.descriptor = {'run_id':'run', 'invocation_id':'inv', 'session_id':'session',
        'run_root':str(tmp_path)}
    io._final_events_offset, io._final_events_partial = 0, b''
    io._final_policy_deferral_events = []
    io._final_policy_publication_events = []
    io.policy_source_id = 31
    io.ros_now, io.now = lambda: 201, lambda: 500
    io.ingress = NS(lifecycle=NS(episode_generation=1, reset_epoch=2, runtime_generation=3))
    calls = []
    io.emit = lambda *_args: None
    adapter = NS(lock=threading.RLock(), stream_enabled=True, policy_hold=False,
        node=NS(get_clock=lambda: NS(now=lambda: NS(nanoseconds=201))),
        command=NS(source=FinalIssuedCommandReceipt.SOURCE_POLICY, sequence=7,
            source_instance_id=31, episode_generation=1, reset_epoch=2, runtime_generation=3),
        tick=lambda: calls.append('tick'))
    io.safety = NS(local_training=adapter)
    io.final = NS(publisher_instance_id=34, publication_for_source_sequence=lambda **_: None)
    common = {'run_id':'run', 'invocation_id':'inv'}
    deferral = {**common, 'event':'FINAL_POLICY_PUBLICATION_DEFERRED_AT_SCAN_CUTOFF',
        'collected_ns':1000, 'facts':{'boundary_ns':200, 'identity':[1,2,3],
        'publisher_instance_id':34, 'session_id':'session', 'source_instance_id':31,
        'source_sequence':7}}
    publication = {**common, 'event':'policy_final_published', 'collected_ns':1001,
        'facts':{'identity':[1,2,3], 'publisher_instance_id':34,
        'source_instance_id':31, 'source_sequence':7, 'step_index':7}}
    path = tmp_path/'final-events.jsonl'
    path.write_text(json.dumps(deferral)+'\n'+json.dumps(publication)+'\n')
    assert io.retry_live_policy_cutoff_if_due(step_index=7, identity=(1,2,3), last_boundary_ns=100) == 200
    assert not calls
    for changed in (
            {**publication, 'run_id':'other'},
            {**publication, 'invocation_id':'other'},
            {**publication, 'collected_ns':999},
            {**publication, 'facts':{**publication['facts'], 'source_sequence':8}},
            {**publication, 'facts':{**publication['facts'], 'identity':[1,2,4]}},
            {**publication, 'facts':{**publication['facts'], 'publisher_instance_id':35}}):
        io._final_policy_publication_events = [changed]
        assert not io._policy_publication_after_deferral(deferral, step_index=7, identity=(1,2,3))


def test_live_cutoff_retry_handles_safety_defer_without_publisher_event():
    from mecanum_nav_rl_interfaces.msg import FinalIssuedCommandReceipt
    io = object.__new__(TrainingWorkerIO)
    ticks = []
    io.events = [('SAFETY_OUTPUT_DEFERRED_AT_SCAN_CUTOFF',
        {'ros_ns':200, 'steady_ns':1000})]
    io._final_policy_publication_events = []
    io._final_policy_deferral_for = lambda **_: None
    io.ros_now, io.now = lambda:201, lambda:1100
    io.policy_source_id = 31
    io.descriptor = {'run_id':'run', 'invocation_id':'inv'}
    io.ingress = NS(lifecycle=NS(episode_generation=1, reset_epoch=2, runtime_generation=3))
    io.final = NS(publisher_instance_id=34, publication_for_source_sequence=lambda **_:None)
    io.emit = lambda *_args:None
    adapter = NS(lock=threading.RLock(), stream_enabled=True, policy_hold=False,
        _last_deferred_scan_cutoff_ns=200, scan_period_ns=100,
        node=NS(get_clock=lambda:NS(now=lambda:NS(nanoseconds=201))),
        command=NS(source=FinalIssuedCommandReceipt.SOURCE_POLICY, sequence=7,
            source_instance_id=31, episode_generation=1, reset_epoch=2, runtime_generation=3),
        tick=lambda:ticks.append('tick'))
    io.safety = NS(local_training=adapter)
    assert io.retry_live_policy_cutoff_if_due(step_index=7, identity=(1,2,3),
        last_boundary_ns=100) == 200
    assert ticks == ['tick']
    ticks.clear()
    adapter.command.sequence = 8
    assert io.retry_live_policy_cutoff_if_due(step_index=7, identity=(1,2,3),
        last_boundary_ns=100) == 200
    assert ticks == []
    adapter.command.sequence = 7
    io._final_policy_publication_events = [{'run_id':'run', 'invocation_id':'inv',
        'collected_ns':1001, 'facts':{'identity':[1,2,3], 'publisher_instance_id':34,
        'source_instance_id':31, 'source_sequence':7, 'step_index':7}}]
    assert io.retry_live_policy_cutoff_if_due(step_index=7, identity=(1,2,3),
        last_boundary_ns=100) == 200
    assert ticks == []


def test_live_cutoff_retry_does_not_duplicate_new_safety_output():
    import copy
    from builtin_interfaces.msg import Time
    from mecanum_nav_rl_interfaces.msg import CommandEnvelope
    io = object.__new__(TrainingWorkerIO)
    ticks = []
    io.events = []
    io._final_policy_publication_events = []
    io._final_policy_deferral_for = lambda **_: {'facts':{'boundary_ns':200}}
    io.ros_now, io.now = lambda:201, lambda:1100
    io.policy_source_id = 31
    io.descriptor = {'run_id':'run', 'invocation_id':'inv'}
    io.ingress = NS(lifecycle=NS(episode_generation=1, reset_epoch=2, runtime_generation=3))
    io.final = NS(publisher_instance_id=34, publication_for_source_sequence=lambda **_:None)
    io.emit = lambda *_args:None
    command = CommandEnvelope()
    command.source, command.source_instance_id, command.sequence = command.SOURCE_POLICY, 31, 7
    command.episode_generation, command.reset_epoch, command.runtime_generation = 1, 2, 3
    command.header.stamp = Time(nanosec=201)
    adapter = NS(lock=threading.RLock(), stream_enabled=True, policy_hold=False,
        node=NS(get_clock=lambda:NS(now=lambda:NS(nanoseconds=201))),
        command=command, last_output=command, tick=lambda:ticks.append('tick'))
    io.safety = NS(local_training=adapter)
    assert io.retry_live_policy_cutoff_if_due(step_index=7, identity=(1,2,3),
        last_boundary_ns=100) == 200
    assert ticks == []
    command.header.stamp = Time(nanosec=199)
    assert io.retry_live_policy_cutoff_if_due(step_index=7, identity=(1,2,3),
        last_boundary_ns=100) == 200
    assert ticks == ['tick']
    command.header.stamp = Time(nanosec=201)
    other_output = copy.deepcopy(command)
    other_output.sequence = 8
    adapter.last_output = other_output
    assert io.retry_live_policy_cutoff_if_due(step_index=7, identity=(1,2,3),
        last_boundary_ns=100) == 200
    assert ticks == ['tick', 'tick']


def test_live_cutoff_retry_never_reopens_policy_after_safe_stop():
    from mecanum_nav_rl_interfaces.msg import CommandEnvelope
    io = object.__new__(TrainingWorkerIO)
    ticks = []
    io.events = []
    io._final_policy_publication_events = []
    io._final_policy_deferral_for = lambda **_: {'facts': {'boundary_ns': 200}}
    io.ros_now, io.now = lambda: 201, lambda: 1100
    io.policy_source_id = 31
    io.descriptor = {'run_id': 'run', 'invocation_id': 'inv'}
    io.ingress = NS(lifecycle=NS(episode_generation=1, reset_epoch=2, runtime_generation=3))
    io.final = NS(publisher_instance_id=34, publication_for_source_sequence=lambda **_: None)
    io.emit = lambda *_args: None
    command = CommandEnvelope()
    command.source, command.source_instance_id, command.sequence = command.SOURCE_POLICY, 31, 7
    command.episode_generation, command.reset_epoch, command.runtime_generation = 1, 2, 3
    stop = CommandEnvelope()
    stop.source, stop.source_instance_id, stop.sequence = stop.SOURCE_SAFE_STOP, 32, 9
    stop.episode_generation, stop.reset_epoch, stop.runtime_generation = 1, 2, 3
    adapter = NS(lock=threading.RLock(), stream_enabled=True, policy_hold=False,
        node=NS(get_clock=lambda: NS(now=lambda: NS(nanoseconds=201))),
        command=command, last_output=stop, tick=lambda: ticks.append('tick'))
    io.safety = NS(local_training=adapter)

    assert io.retry_live_policy_cutoff_if_due(
        step_index=7, identity=(1, 2, 3), last_boundary_ns=100) == 200
    assert ticks == []


def test_live_cutoff_retry_uses_one_quiesced_production_tick_without_reopening_stream():
    from builtin_interfaces.msg import Time
    from mecanum_nav_rl_interfaces.msg import CommandEnvelope
    io = object.__new__(TrainingWorkerIO)
    io.events = []
    io._final_policy_publication_events = []
    io._final_policy_deferral_for = lambda **_: {'facts':{'boundary_ns':200}}
    io.ros_now, io.now = lambda:201, lambda:1100
    io.policy_source_id = 31
    io.descriptor = {'run_id':'run','invocation_id':'inv'}
    io.ingress = NS(lifecycle=NS(episode_generation=1,reset_epoch=2,runtime_generation=3))
    io.final = NS(publisher_instance_id=34, publication_for_source_sequence=lambda **_:None)
    emitted=[]
    io.emit = lambda *args:emitted.append(args)
    command = CommandEnvelope()
    command.source, command.source_instance_id, command.sequence = command.SOURCE_POLICY,31,7
    command.episode_generation, command.reset_epoch, command.runtime_generation = 1,2,3
    command.header.stamp = Time(nanosec=199)
    adapter = NS(lock=threading.RLock(),stream_enabled=False,policy_hold=True,
        node=NS(get_clock=lambda:NS(now=lambda:NS(nanoseconds=201))),command=command,
        last_output=command,tick=lambda:seen.append((adapter.stream_enabled,adapter.policy_hold)))
    seen=[];io.safety=NS(local_training=adapter)
    assert io.retry_live_policy_cutoff_if_due(step_index=7,identity=(1,2,3),
        last_boundary_ns=100,resume_quiesced_selector=True)==200
    assert seen==[(True,False)]
    assert adapter.stream_enabled is False and adapter.policy_hold is True
    facts=next(facts for name,facts in emitted if name=='LIVE_POLICY_SAFETY_TICK_AFTER_CUTOFF')
    assert facts['tick_returned_output'] is False
    assert facts['prior_output_source']==command.SOURCE_POLICY
    assert facts['selected_output_source']==command.SOURCE_POLICY
    assert facts['stream_enabled_after'] is False and facts['policy_hold_after'] is True


@pytest.mark.parametrize('hooks', [(), ('drop_native_policy_receipt_once',)])
def test_policy_step_reanchors_exact_zero_immediately_before_b1_bind(hooks):
    from builtin_interfaces.msg import Time
    value, clock = worker()
    events = []
    value.fault_hooks = hooks
    async def freeze_step_streams(*, deadline_ns):
        events.append('freeze')
        return {'witness': 'initial'}
    async def align_policy_window(*, deadline_ns, zero_witness, launch_window_ns,
                                  receipt_window_ns=None, force_alignment=False,
                                  max_native_age_ns=100_000_000,
                                  force_safe_stop_tick_window_ns=None):
        events.append(('align', force_alignment, max_native_age_ns, receipt_window_ns))
        return {'witness': 'exact-native-applied-zero'}
    async def refresh_zero(*, deadline_ns, zero_witness=None):
        events.append('refresh')
        assert zero_witness is None
        return {'witness': 'fresh-native-applied-zero'}
    value.freeze_step_streams = freeze_step_streams
    value.align_policy_step_launch_window = align_policy_window
    value.refresh_zero_before_pending_bind = refresh_zero
    value.safety = NS(local_training=NS(scan_period_ns=100_000_000,
        set_stream_enabled=lambda enabled: events.append(('stream', enabled))))
    value.ingress.lifecycle = NS(barrier_stamp=Time())
    value.ros_now = lambda: 1_020_000_000
    class BindReached(Exception):
        pass
    class B1:
        def begin_step(self):
            events.append('begin')
            raise BindReached
    with pytest.raises(BindReached):
        asyncio.run(value.policy_step(B1(), (0.4, 0.0, 0.0)))
    expected_native_age_ns = 20_000_000 if hooks else 100_000_000
    assert events == ['freeze', ('align', True, expected_native_age_ns, (50_000_000, 99_000_000)),
                      'refresh', ('stream', False), 'begin']


@pytest.mark.parametrize('receipt_cached', [True, False])
@pytest.mark.parametrize('case', ['R01a', 'R08', 'R09a'])
def test_policy_step_uses_early_pinned_campaign_alignment(tmp_path, receipt_cached, case):
    from builtin_interfaces.msg import Time
    from mecanum_nav_rl.core.issued_command_cutoff import ReceiptSource
    from mecanum_nav_rl_interfaces.msg import CommandEnvelope, FinalIssuedCommandReceipt
    from mecanum_nav_rl_interfaces.srv import LocalTrainingBackendControl as ControlSrv
    from mecanum_nav_rl.runtime_simulation.local_training_ingress import lifecycle_identity

    value, _clock = worker()
    packet_path = tmp_path/'packet.json'
    run_id = f'B23_{case}_EARLY_BIND_TEST_1'
    packet_path.write_text(json.dumps({'run_id':run_id,'case':case}))
    value.descriptor = {'run_id':run_id, 'packet_path':str(packet_path)}
    value.fault_hooks = ()
    value.freeze_step_streams = lambda **_kwargs: asyncio.sleep(0,
        result={'witness':'prior exact zero'})
    value.ingress.lifecycle = NS(barrier_stamp=Time())
    value.ingress.lock = threading.RLock()
    value.ingress.lifecycle.episode_generation = 1
    value.ingress.lifecycle.reset_epoch = 2
    value.ingress.lifecycle.runtime_generation = 3
    identity = lifecycle_identity(value.ingress.lifecycle)
    output = NS(source=CommandEnvelope.SOURCE_SAFE_STOP,
        SOURCE_SAFE_STOP=CommandEnvelope.SOURCE_SAFE_STOP,
        source_instance_id=77, sequence=7, episode_generation=1,
        reset_epoch=2, runtime_generation=3,
        # Final publisher applies its own publication stamp; source-output
        # stamp is intentionally 10 ms earlier than the native ingress stamp.
        header=NS(stamp=Time(sec=1,nanosec=0)),
        twist=NS(linear=NS(x=0.,y=0.,z=0.),angular=NS(x=0.,y=0.,z=0.)))
    stream_enabled = {'value':True}
    def set_stream_enabled(enabled):
        stream_enabled['value'] = enabled
        value.safety.local_training.stream_enabled = enabled
        events.append(('STREAM_ENABLED', {'enabled':enabled}))
    policy_hold = {'value':False}
    def set_policy_hold(enabled):
        policy_hold['value'] = enabled
        value.safety.local_training.policy_hold = enabled
        events.append(('POLICY_HOLD', {'enabled':enabled}))
    value.safety = NS(local_training=NS(scan_period_ns=100_000_000,
        last_output=output, set_stream_enabled=set_stream_enabled,
        set_policy_hold=set_policy_hold, stream_enabled=True, policy_hold=False,
        lock=threading.RLock()))
    selected_application_count = 0
    applied_receipt = NS(final_publish_sequence=28)
    def reuse_latest_zero(*,zero_witness,stop_stream=True,event_name=None):
        events.append((event_name, {'stop_stream':stop_stream}))
        return {'receipt':applied_receipt,'native_receive_ns':950,'received_ns':980}
    value.reuse_exact_zero_before_pending_bind = reuse_latest_zero
    async def await_selected_application(receipt, *, deadline_ns, close_stream=True,
            prebind_in_flight=False):
        nonlocal selected_application_count
        selected_application_count += 1
        assert close_stream is False
        assert prebind_in_flight is True
        events.append(('SELECTED_SAFE_STOP_APPLICATION_WAIT', {
            'source_sequence':receipt.source_sequence,'deadline_ns':deadline_ns}))
        await asyncio.sleep(0)
        events.append(('SELECTED_SAFE_STOP_APPLICATION_JOINED', {
            'source_sequence':receipt.source_sequence}))
        assert stream_enabled['value'] is False
        native_age_ns = 65_000_000
        return {'receipt':receipt,'state':NS(applied_physics_iteration=31),
            'native_receive_ns':950,'native_age_ns':native_age_ns,
            'received_ns':980}
    value.await_exact_r08_zero_application = await_selected_application
    publication = NS(source=FinalIssuedCommandReceipt.SOURCE_SAFE_STOP,
        source_instance_id=77, sequence=7, final_publisher_instance_id=88,
        final_publish_sequence=30, episode_generation=1, reset_epoch=2,
        runtime_generation=3,
        header=NS(stamp=Time(sec=1,nanosec=10_000_000)),
        final_command=NS(linear=NS(x=0.,y=0.),angular=NS(z=0.)))
    receipt = NS(source=ReceiptSource.SAFE_STOP,
        source_instance_id=77, final_publisher_instance_id=88, source_sequence=7,
        final_publish_sequence=30, lifecycle=identity, final_command=(0.,0.,0.),
        publish_stamp_ns=1_010_000_000)
    value.final = NS(publisher_instance_id=88,
        publication_for_source_sequence=lambda *,source,sequence: publication)
    value.ingress.receipt_for_publication_sequence = lambda _sequence: receipt
    value.read_native_input_watermark = lambda: 1
    value._native_safe_stop_ingress = {
        ('88','30','7','1010000000'):{'kind':'B23_SAFE_STOP_RECEIPT_INGRESS','fields':{
            'publisher':'88','key':'30','source_sequence':'7',
                'stamp_ns':'1010000000','receive_ns':'990'}}}
    value.now=lambda:1_000
    native = {'fields':{'receive_ns':'990','stamp_ns':'1010000000'}}
    value.native_safe_stop_ingress_for_receipt = lambda _receipt: native
    ros_values=iter((1_020_000_000,1_030_000_000,1_030_000_000))
    value.ros_now = lambda:next(ros_values,1_030_000_000)
    observed = {}
    events=[]
    value.emit=lambda name,facts:events.append((name,facts))

    async def return_if_ready(predicate, *, deadline_ns, phase, poll_interval_s=0.002):
        if phase == 'aligned SAFE_STOP ROS receipt':
            await asyncio.sleep(0.01)
            events.append(('ROS_RECEIPT_CALLBACK_DELIVERED', {}))
        if phase == 'post-bind admission prepared during exact zero application':
            value.ingress.last_published_sample_sequence = 11
            value.ingress.frozen_policy_admission_sequence = 11
        result=predicate()
        assert result is not None, phase
        return result
    value.until=return_if_ready
    value.ingress.last_published_sample_sequence = 10
    value.ingress.last_published_admission_state = 0
    value.document = {'training':{'local_training':{
        'max_vx_mps':0.5,'max_vy_mps':0.4,'max_wz_radps':1.0}}}
    value.policy_source_id = 1234
    value.policy_publisher = NS(publish=lambda envelope:events.append(
        ('POLICY_PUBLISHER_SENT', {'sequence':envelope.sequence,
            'stamp_ns':envelope.header.stamp.sec*1_000_000_000
                + envelope.header.stamp.nanosec})))
    def arm_pending(ack, publish_admission, freeze_after_first):
        assert publish_admission is True
        assert freeze_after_first is True
        value.ingress.pending_ack = ack
        value.ingress.last_published_admission_state = 2
        events.append(('ADMISSION_ARMED', {'publish_admission':publish_admission}))
    value.ingress.arm_pending = arm_pending
    value.ingress.pause_admission_publication = lambda: events.append(
        ('ADMISSION_PAUSED', {}))

    class Control:
        Request=ControlSrv.Request
        async def transact(self, operation, **fields):
            observed['control_operation']=operation
            observed['control_fields']=fields
            events.append(('CONTROL_BIND_STARTED',fields))
            await asyncio.sleep(0.01)
            events.append(('CONTROL_BIND_ACK_RETURNED', {'operation':operation}))
            return NS(request=NS(operation=operation,
                    pending_step_index=fields['pending_step_index'],
                    pending_transition_id=fields['pending_transition_id'],
                    action_barrier_stamp=fields['action_barrier_stamp']),
                response=NS(pending_admission_token=b'pending-token',
                    applied_sim_stamp=Time(sec=1,nanosec=0)),
                observed_steady_ns=980)
    value.control=Control()

    class AlignmentReached(Exception):
        pass

    async def align(*, deadline_ns, zero_witness, launch_window_ns,
            receipt_window_ns, force_alignment, max_native_age_ns,
            force_safe_stop_tick_window_ns, after_native_ingress):
        observed.update(launch=launch_window_ns, receipt=receipt_window_ns,
            force=force_alignment, max_age=max_native_age_ns,
            forced_tick=force_safe_stop_tick_window_ns,
            early_bind_hook=callable(after_native_ingress))
        selected=NS(source=ReceiptSource.SAFE_STOP,
            final_publisher_instance_id=88,
            source_instance_id=77,source_sequence=7,lifecycle=identity,
            session_id='session',ingress_config_hash='a'*64,frame_id='base_link',
            admission_valid=True,step_index=0,transition_id='',
            final_command=NS(linear=NS(x=0.,y=0.),angular=NS(z=0.)),
            final_publish_sequence=30,publish_stamp_ns=1_010_000_000)
        # Reproduce the R08_ADEF785 phase failure: a periodic SAFE_STOP advanced
        # after alignment selected seq 7 but before the worker fenced output.
        # The selected phase must be rejected and realigned; silently binding
        # the newer seq 8 spends the watchdog/cutoff margin.
        output.sequence=8
        aligned = {'receipt':selected if receipt_cached else None,
            'native_receive_ns':600,'native_direct_output':not receipt_cached,
            'source_sequence':7,'final_publish_sequence':30,
            'publish_stamp_ns':1_010_000_000,
            'native_ingress':native}
        first=await after_native_ingress(aligned)
        observed['stale_alignment_retried']=first.get('retry_alignment') is True
        assert observed['stale_alignment_retried'] is True
        output.sequence=7
        await after_native_ingress(aligned)
        await asyncio.sleep(0)
        raise AlignmentReached

    value.align_policy_step_launch_window = align

    class B1:
        def begin_step(self):
            events.append(('B1_BEGIN',{}))
            return NS(step_index=1,transition_id='transition-1')
        def record_issuance(self, envelope, *, action_barrier_ns):
            assert value.ingress.pending_ack is not None
            assert value.ingress.pending_ack.request.pending_transition_id == 'transition-1'
            assert (value.ingress.pending_ack.request.action_barrier_stamp.sec * 1_000_000_000
                + value.ingress.pending_ack.request.action_barrier_stamp.nanosec) == action_barrier_ns
            events.append(('B1_ISSUANCE', {'sequence':envelope.sequence,
                'action_barrier_ns':action_barrier_ns}))

    with pytest.raises(AlignmentReached):
        asyncio.run(value.policy_step(B1(), (0.4, 0.0, 0.0)))
    assert {k:observed[k] for k in ('launch','receipt','force','max_age',
            'forced_tick','early_bind_hook')} == {'launch':(25_000_000, 35_000_000),
        'receipt':(25_000_000, 35_000_000), 'force':True,
        'max_age':100_000_000, 'forced_tick':(25_000_000, 35_000_000),
        'early_bind_hook':True}
    names=[name for name,_ in events]
    assert names.index('SELECTED_SAFE_STOP_APPLICATION_WAIT') \
        < names.index('SELECTED_SAFE_STOP_APPLICATION_JOINED')
    assert selected_application_count == 1
    assert observed['stale_alignment_retried'] is True
    assert names.index('POLICY_HOLD') < names.index('STREAM_ENABLED') \
        < names.index('CONTROL_BIND_STARTED') \
        < names.index('SELECTED_SAFE_STOP_APPLICATION_WAIT')
    assert names.index('CONTROL_BIND_STARTED') \
        < names.index('PENDING_BIND_STARTED_BEFORE_EXACT_ZERO_APPLICATION')
    if not receipt_cached:
        assert names.index('CONTROL_BIND_STARTED') \
            < names.index('ROS_RECEIPT_CALLBACK_DELIVERED')
    assert names.index('ADMISSION_ARMED') \
        < names.index('SELECTED_SAFE_STOP_APPLICATION_JOINED')
    assert names.index('POLICY_PUBLISHER_SENT') \
        < names.index('SELECTED_SAFE_STOP_APPLICATION_WAIT')
    assert names.index('CONTROL_BIND_STARTED') \
        < names.index('POLICY_PUBLISHER_SENT') \
        < names.index('CONTROL_BIND_ACK_RETURNED')
    assert names.index('CONTROL_BIND_ACK_RETURNED') \
        < names.index('ADMISSION_ARMED') < names.index('B1_ISSUANCE')
    assert names.count('POLICY_PUBLISHER_SENT') == 1
    assert names.count('B1_ISSUANCE') == 1
    assert names.index('POLICY_PUBLISHER_SENT') < names.index('B1_ISSUANCE')
    assert names.index('B1_ISSUANCE') \
        < names.index('POLICY_CANDIDATE_PUBLISHED_BEFORE_ADMISSION_READY')
    candidate_facts=next(f for n,f in events
        if n=='POLICY_CANDIDATE_PUBLISHED_DURING_PENDING_BIND')
    assert candidate_facts['selector_held'] is True
    assert candidate_facts['final_stream_enabled'] is False
    assert names.index('POLICY_CANDIDATE_PUBLISHED_DURING_PENDING_BIND') \
        < names.index('CONTROL_BIND_ACK_RETURNED')
    assert next(f for n,f in events if n=='STREAM_ENABLED')['enabled'] is False
    assert observed['control_operation']==Control.Request.OP_BIND_PENDING_STEP
    assert observed['control_fields']['pending_step_index']==1
    assert next(f for n,f in events if n=='PENDING_BIND_STARTED_BEFORE_EXACT_ZERO_APPLICATION')[
        'prior_exact_applied_zero_publish_sequence'] is None
    assert next(f for n,f in events if n=='PENDING_ADMISSION_READY_WITH_EXACT_ZERO_APPLICATION')[
        'final_publish_sequence'] == 30
    import inspect
    from mecanum_nav_rl.runtime_simulation.b23_runner import TrainingWorkerIO
    source=inspect.getsource(TrainingWorkerIO.policy_step)
    assert source.index('adapter.set_stream_enabled(False)') \
        < source.index('Control.Request.OP_BIND_PENDING_STEP') \
        < source.index('self.await_exact_r08_zero_application(')
    bind_submit=source.index('bind_task = asyncio.create_task(self.control.transact(')
    bind_yield=source.index('await asyncio.sleep(0)',bind_submit)
    bind_state=source.index('early_bind.update(',bind_submit)
    bind_event=source.index("self.emit('PENDING_BIND_STARTED_BEFORE_EXACT_ZERO_APPLICATION'",bind_submit)
    assert bind_submit < bind_yield < bind_state < bind_event
    pipeline_start=source.index('self.emit(\'POST_ACK_ADMISSION_FROZEN\'')
    pipeline_call=source.index('await publish_policy_candidate(refresh_stamp=True)',pipeline_start)
    safety_admission_wait=source.index("phase='post-ACK admission delivered to Safety'",pipeline_start)
    assert pipeline_start < pipeline_call < safety_admission_wait
    assert 'and not hold_after_adapter_issuance' in source[
        source.index('if ((not active_hooks',pipeline_start):pipeline_call]
    assert source.index("phase='post-ACK admission delivered to Safety'") \
        < source.index('POLICY_INPUT_DELIVERY_TIMING') \
        < source.index('SAFE_STOP publication is already fenced before OP_BIND')
    assert 'R08_ZERO_STREAM_QUIESCED_AFTER_ADMISSION_ACCEPTED' not in source


def test_r08_current_safe_stop_freshness_uses_latest_exact_application():
    from mecanum_nav_rl.runtime_simulation.b23_runner import r08_application_freshness

    selected_native_ns = 10_000_000
    selected_applied_ns = 18_000_000
    after_bind_ack_ns = 111_000_000
    selected_at_application = r08_application_freshness(
        selected_applied_ns, selected_native_ns, selected_applied_ns,
        max_age_ns=100_000_000)
    selected_at_ack = r08_application_freshness(
        after_bind_ack_ns, selected_native_ns, selected_applied_ns,
        max_age_ns=100_000_000)

    latest_native_ns = 40_000_000
    latest_applied_ns = 48_000_000
    latest_at_ack = r08_application_freshness(
        after_bind_ack_ns, latest_native_ns, latest_applied_ns,
        max_age_ns=100_000_000)

    assert selected_at_application['valid']
    assert not selected_at_ack['valid'], 'the selected receipt has expired by the ACK'
    assert latest_at_ack == {
        'valid':True,
        'native_age_ns':71_000_000,
        'application_age_ns':63_000_000,
        'application_latency_ns':8_000_000,
    }, 'a later exact SAFE_STOP application refreshes the same healthy identity'
    assert not r08_application_freshness(
        after_bind_ack_ns, latest_native_ns, latest_applied_ns + 101_000_000,
        max_age_ns=100_000_000)['valid']


def test_r08_closed_output_reuses_only_matching_applied_zero_native_witness():
    from types import SimpleNamespace
    from mecanum_nav_rl.runtime_simulation.b23_runner import (
        r08_closed_output_matches_zero_witness,
    )

    lifecycle = (3, 4, 5)
    zero = SimpleNamespace(linear=SimpleNamespace(x=0., y=0., z=0.),
        angular=SimpleNamespace(x=0., y=0., z=0.))
    receipt = SimpleNamespace(source=SimpleNamespace(name='SAFE_STOP'),
        source_sequence=92, source_instance_id=17, final_publisher_instance_id=19,
        final_publish_sequence=111, lifecycle=lifecycle, final_command=(0., 0., 0.))
    publication = SimpleNamespace(source=4, sequence=92, source_instance_id=17,
        final_publisher_instance_id=19, final_publish_sequence=111, final_command=zero)
    output = SimpleNamespace(source=4, SOURCE_SAFE_STOP=4, sequence=92,
        source_instance_id=17, twist=zero)
    witness = {'receipt':receipt, 'publication':publication,
        'native_receive_ns':100, 'received_ns':110}

    assert r08_closed_output_matches_zero_witness(output,
        expected_lifecycle=lifecycle, final_publisher_instance_id=19,
        witness=witness) is True
    assert r08_closed_output_matches_zero_witness(output,
        expected_lifecycle=(3, 4, 6), final_publisher_instance_id=19,
        witness=witness) is False
    output.sequence = 93
    assert r08_closed_output_matches_zero_witness(output,
        expected_lifecycle=lifecycle, final_publisher_instance_id=19,
        witness=witness) is False


def test_policy_delivery_failure_snapshot_reports_input_binding_without_token_bytes():
    io = object.__new__(TrainingWorkerIO)
    captured = []
    io.now = lambda: 123
    io.ros_now = lambda: 456
    io.emit = lambda name, facts: captured.append((name, facts))
    token = bytes([7]) * 16
    io.safety = NS(local_training=NS(lock=threading.RLock(),
        command=NS(sequence=9, source_instance_id=42),
        noisy=NS(sample_sequence=12, admission_state=2, admission_token=token),
        stream_enabled=False, policy_hold=True,
        node=NS(get_clock=lambda: NS(now=lambda: NS(nanoseconds=455)))))
    io.ingress = NS(last_published_sample_sequence=12, last_published_admission_state=2)
    io.emit_policy_delivery_failure(phase='candidate', step_index=9,
        target_sample_sequence=12, expected_token=token, error=RuntimeError('native fault flags=4'))
    name, facts = captured[0]
    assert name == 'POLICY_INPUT_DELIVERY_FAILED'
    assert (facts['phase'], facts['step_index'], facts['command_sequence'],
            facts['noisy_sample_sequence'], facts['expected_token_matches']) == ('candidate',9,9,12,True)
    assert facts['safety_ros_ns'] == 455 and facts['worker_ros_ns'] == 456
    assert repr(token) not in repr(facts)


def test_freeze_step_selects_hold_atomically_before_timer_can_emit_zero(monkeypatch):
    from mecanum_nav_rl_interfaces.msg import CommandEnvelope
    import mecanum_nav_rl.runtime_simulation.b23_runner as runner
    value, clock = worker()
    calls = []
    policy = CommandEnvelope()
    policy.source = CommandEnvelope.SOURCE_POLICY
    stop = CommandEnvelope()
    stop.source = CommandEnvelope.SOURCE_SAFE_STOP
    class Adapter:
        def __init__(self):
            self.lock = threading.RLock()
            self.last_output = policy
            self.safe_stop_sequence = 0
            self.policy_hold = False
        def set_policy_hold(self, hold):
            if not hold and self.policy_hold and not self.lock._is_owned():
                self.last_output = stop
                calls.append('timer-emitted-zero')
            self.policy_hold = hold
            calls.append(('hold', hold))
        def set_stream_enabled(self, enabled):
            calls.append(('stream', enabled))
        def tick(self):
            calls.append('tick')
    adapter = Adapter()
    value.safety = NS(local_training=adapter)
    value.ingress.pending_ack = None
    class DrainReached(Exception):
        pass
    async def drain(io, current, **kwargs):
        assert current.last_output is policy
        assert current.policy_hold is False
        assert ('stream', False) not in calls
        assert kwargs.get('output_frozen') is False
        assert kwargs.get('quiesce_policy_stream', False) is False
        assert kwargs.get('receipt_barrier_for_live_policy', False) is True
        raise DrainReached
    monkeypatch.setattr(runner, 'drain_final_publication_before_close', drain)
    with pytest.raises(DrainReached):
        asyncio.run(value.freeze_step_streams(deadline_ns=clock.ns + 1_000_000_000))
    assert 'timer-emitted-zero' not in calls


def test_freeze_step_keeps_policy_live_until_output_drain(monkeypatch):
    from mecanum_nav_rl_interfaces.msg import CommandEnvelope
    import mecanum_nav_rl.runtime_simulation.b23_runner as runner
    value, clock = worker()
    policy = CommandEnvelope()
    policy.source, policy.sequence = policy.SOURCE_POLICY, 7
    policy.episode_generation, policy.reset_epoch, policy.runtime_generation = 1, 2, 3
    calls = []
    adapter = NS(lock=threading.RLock(), last_output=policy, safe_stop_sequence=0,
        stream_enabled=True, set_policy_hold=lambda _: None)
    def set_stream_enabled(enabled):
        adapter.stream_enabled = enabled
        calls.append(('stream', enabled))
    def tick():
        if adapter.stream_enabled:
            calls.append(('tick',))
    adapter.set_stream_enabled = set_stream_enabled
    adapter.tick = tick
    value.safety = NS(local_training=adapter)
    value.ingress.pending_ack = None
    def retry(**kwargs):
        assert adapter.stream_enabled is False
        calls.append(kwargs)
        return 200
    value.retry_live_policy_cutoff_if_due = retry
    class DrainReached(Exception):
        pass
    async def drain(_io, _adapter, **kwargs):
        assert kwargs.get('output_frozen') is False
        assert callable(kwargs.get('retry_policy_cutoff'))
        _adapter.set_stream_enabled(False)
        kwargs['retry_policy_cutoff']()
        assert adapter.stream_enabled is False
        raise DrainReached
    monkeypatch.setattr(runner, 'drain_final_publication_before_close', drain)
    with pytest.raises(DrainReached):
        asyncio.run(value.freeze_step_streams(deadline_ns=clock.ns + 1_000_000_000))
    assert calls == [('stream', False), {'step_index':7, 'identity':(1,2,3),
        'last_boundary_ns':0, 'resume_quiesced_selector':True}]


def test_reset_validation_trace_is_bounded_and_preserves_pair_identity():
    io = object.__new__(TrainingWorkerIO)
    events = []
    io.emit = lambda event, facts: events.append((event, facts))
    io._reset_wake_trace_state = {'lock': threading.Lock(), 'validator_remaining': 1}
    io._trace_reset_validation(NS(iteration=7, stamp_ns=90), 100, 120, False)
    io._trace_reset_validation(NS(iteration=8, stamp_ns=100), 130, 140, True)
    assert events[0] == ('RESET_MEASUREMENT_VALIDATION', {
        'iteration': 7, 'stamp_ns': 90, 'started_ns': 100, 'completed_ns': 120, 'success': False})
    assert events[1][0] == 'RESET_VALIDATION_FAILED_SOURCE_MATCH'
    assert io._reset_wake_trace_state['validator_remaining'] == 0


def test_oracle_producer_trace_tracks_condition_wait_publish_and_pair_identity():
    records = []
    class Sink:
        def record(self, event, facts, *, collected_ns=None): records.append((event, facts))
        def sync(self): pass
        def close(self): pass
    sink = QueuedRunEvidence(Sink(), capacity=8)
    worker = object.__new__(TrainingWorkerIO)
    worker._event_sink_owner = sink
    worker.safety_publisher = NS(publish=lambda _msg: time.sleep(.003))
    ready = threading.Event(); finished = threading.Event(); captured = []
    def producer():
        sink.begin_producer_timing()
        ready.set()
        sink.record('PHYSICS_PAIR', {'iteration': 56, 'stamp_ns': 560})
        worker._publish_safety_input(NS(sample_sequence=9))
        captured.append(sink.end_producer_timing())
        finished.set()
    with sink._condition:
        thread = threading.Thread(target=producer)
        thread.start()
        assert ready.wait(1.)
        assert not finished.wait(.02)
    thread.join(1.)
    assert not thread.is_alive()
    sink.close(deadline_ns=time.monotonic_ns()+2_000_000_000)
    trace = captured[0]
    assert (trace['iteration'], trace['stamp_ns']) == (56, 560)
    queue = next(r for r in trace['records'] if r['kind']=='queue')
    pub = next(r for r in trace['records'] if r['kind']=='safety_publish')
    assert queue['condition_acquired_ns'] - queue['copy_done_ns'] >= 10_000_000
    assert queue['started_ns'] <= queue['copy_done_ns'] <= queue['condition_acquired_ns'] <= queue['completed_ns']
    assert pub['sample_sequence']==9 and pub['completed_ns']-pub['started_ns'] >= 2_000_000
    assert records == [('PHYSICS_PAIR', {'iteration': 56, 'stamp_ns': 560})]


def test_oracle_trace_evidence_overflow_remains_fail_closed():
    entered, release = threading.Event(), threading.Event()
    class Sink:
        def record(self, event, facts, *, collected_ns=None):
            entered.set(); assert release.wait(2.)
        def sync(self): pass
        def close(self): pass
    sink = QueuedRunEvidence(Sink(), capacity=1)
    sink.record('first', {})
    assert entered.wait(1.)
    sink.record('second', {})
    sink.begin_producer_timing()
    try:
        with pytest.raises(RuntimeError, match='capacity exceeded'):
            sink.record('third', {})
        trace = sink.end_producer_timing()
        assert trace['records'][0]['event']=='third'
        assert sink.error is not None
    finally:
        release.set()
        with pytest.raises(RuntimeError, match='queued worker evidence writer failed'):
            sink.close(deadline_ns=time.monotonic_ns()+2_000_000_000)


def test_oracle_trace_samples_emit_lock_holder_without_recursive_logging():
    blocked, release, done = threading.Event(), threading.Event(), threading.Event()
    rows = []
    class Sink:
        def record(self, event, facts, *, collected_ns=None): rows.append(event)
        def sync(self): pass
        def close(self): pass
    sink = QueuedRunEvidence(Sink(), capacity=16)
    worker = object.__new__(TrainingWorkerIO)
    worker._event_sink = sink.record; worker._event_sink_owner = sink
    worker._emit_lock = threading.RLock(); worker.events = []
    worker._reset_emit_trace_state = {'lock':threading.Lock(), 'remaining':0}
    original = worker._event_sink
    def holding(event, facts):
        if event=='HOLDER': blocked.set(); assert release.wait(2.)
        original(event, facts)
    worker._event_sink=holding
    holder=threading.Thread(name='held-producer',target=lambda:worker._emit('HOLDER', {}))
    holder.start(); assert blocked.wait(1.)
    result=[]
    def observer():
        sink.begin_producer_timing()
        worker._emit('PHYSICS_PAIR', {'iteration':56, 'stamp_ns':560})
        result.append(sink.end_producer_timing()); done.set()
    waiter=threading.Thread(target=observer); waiter.start()
    try: assert not done.wait(.02)
    finally: release.set()
    holder.join(1.); waiter.join(1.)
    assert not holder.is_alive() and not waiter.is_alive()
    sink.close(deadline_ns=time.monotonic_ns()+2_000_000_000)
    trace=result[0]; lock=next(r for r in trace['records'] if r['kind']=='emit_lock')
    assert lock['holder_observed_before_wait']['event']=='HOLDER'
    assert lock['holder_observed_before_wait']['thread_name']=='held-producer'
    assert lock['acquired_ns']-lock['wait_started_ns']>=10_000_000
    assert (trace['iteration'],trace['stamp_ns'])==(56,560)
    assert [event for event in rows if event in {'HOLDER','PHYSICS_PAIR'}] == ['HOLDER','PHYSICS_PAIR']


def test_oracle_timing_failure_never_masks_publish_failure_and_nested_trace_restores():
    class Sink:
        def record(self, event, facts, *, collected_ns=None): pass
        def sync(self): pass
        def close(self): pass
    sink = QueuedRunEvidence(Sink())
    worker = object.__new__(TrainingWorkerIO)
    worker._event_sink_owner = sink
    worker.safety_publisher = NS(publish=lambda _msg: (_ for _ in ()).throw(ValueError('publish failed')))
    sink.begin_producer_timing()
    outer = sink._timing_local.current
    previous = sink.begin_producer_timing()
    assert previous is outer
    sink.append_producer_timing = lambda _item: (_ for _ in ()).throw(RuntimeError('trace failed'))
    with pytest.raises(ValueError, match='publish failed'):
        worker._publish_safety_input(NS())
    sink.end_producer_timing(previous)
    assert sink._timing_local.current is outer
    sink.end_producer_timing()
    sink.close(deadline_ns=time.monotonic_ns()+2_000_000_000)


def test_oracle_producer_trace_caps_work_and_retains_late_pair_identity():
    class Sink:
        def record(self, event, facts, *, collected_ns=None): pass
        def sync(self): pass
        def close(self): pass
    sink = QueuedRunEvidence(Sink(), capacity=128)
    sink.begin_producer_timing()
    for _ in range(32): sink.record('DIAGNOSTIC', {})
    sink.record('PHYSICS_PAIR', {'iteration': 57, 'stamp_ns': 570})
    trace = sink.end_producer_timing()
    assert len(trace['records']) == 32 and trace['omitted'] == 1
    assert (trace['iteration'], trace['stamp_ns']) == (57, 570)
    sink._timing_local.current = {'records': None}
    sink.record('MALFORMED_TRACE_MUST_NOT_FAIL', {})
    sink._timing_local.current = None
    sink.close(deadline_ns=time.monotonic_ns()+2_000_000_000)


def test_oracle_schedstat_probe_is_bounded_and_preserves_wire_and_delivery():
    import hashlib
    from nav_msgs.msg import Odometry
    from rclpy.serialization import serialize_message
    worker = object.__new__(TrainingWorkerIO)
    worker.now=time.monotonic_ns; worker.ros_now=lambda:2_210_000_000
    events=[]; delivered=[]
    worker.events=[]; worker._event_sink_owner=None
    worker._oracle_lock_probe=threading.local(); worker._emit_lock=threading.RLock()
    worker._event_sink=lambda event,facts:events.append((event,facts))
    worker.emit=worker._emit
    worker._last_dds_publication_sequences={}; worker._r07c_restart_started_ns=None
    worker.fault_hooks=set(); worker.descriptor={}; worker.ingress=None
    worker._pending_future_receipts=[]; worker._pending_future_receipts_lock=threading.Lock()
    worker._pending_future_ground_truth=[]; worker._pending_future_ground_truth_lock=threading.Lock()
    worker._ground_truth_max_age_ns=200_000_000
    worker._reset_oracle_trace_state={'lock':threading.Lock(), 'remaining':0,
        'producer_detail':False, 'schedstat_remaining':4}
    counter=iter((10,20,30,40,50,60,70,80))
    worker._oracle_schedstat_reader=lambda:(next(counter),100,1)
    msg=Odometry(); msg.header.stamp.sec=2; msg.header.stamp.nanosec=210_000_000
    wire=serialize_message(msg); digest=hashlib.sha256(wire).hexdigest()
    receive=worker.observed_callback(Odometry,'/mecanum/internal/ground_truth/odom',
        lambda value, received_steady_ns=None: delivered.append((value,received_steady_ns)))
    for seq in range(1,6):
        now=time.time_ns()
        receive(wire,{'publication_sequence_number':seq, 'source_timestamp':now-151_000_000,
            'received_timestamp':now-150_000_000})
    probes=[f for e,f in events if e=='RESET_ORACLE_SCHEDSTAT']
    wires=[f for e,f in events if e=='INGRESS_WIRE_RECEIVED']
    assert len(delivered)==len(wires)==5 and len(probes)==4
    assert [p['publication_sequence_number'] for p in probes]==[1,2,3,4]
    import sys
    assert all(p['python_version']==sys.version for p in probes)
    assert all(p['wire_sha256']==digest and p['dds_to_callback_system_ns']>=100_000_000
        and p['source_stamp_ns']==2_210_000_000 for p in probes)
    assert all(p['before']['status']==p['after']['status']=='ok' for p in probes)
    assert all(any(a['event']=='INGRESS_WIRE_RECEIVED' for a in p['emit_lock_attempts']) for p in probes)
    assert getattr(worker._oracle_lock_probe,'current',None) is None
    assert all(f['wire_sha256']==digest for f in wires)
    assert all(value.header.stamp.nanosec==210_000_000 and stamp>0 for value,stamp in delivered)
    assert worker._reset_oracle_trace_state['schedstat_remaining']==0


def test_oracle_schedstat_unavailable_never_masks_original_callback_error():
    from nav_msgs.msg import Odometry
    from rclpy.serialization import serialize_message
    worker=object.__new__(TrainingWorkerIO)
    worker.now=time.monotonic_ns; worker.ros_now=lambda:2_210_000_000
    events=[]; worker.emit=lambda event,facts:events.append((event,facts))
    worker._last_dds_publication_sequences={};worker._r07c_restart_started_ns=None
    worker.fault_hooks=set();worker.descriptor={};worker.ingress=None
    worker._pending_future_receipts=[];worker._pending_future_receipts_lock=threading.Lock()
    worker._pending_future_ground_truth=[];worker._pending_future_ground_truth_lock=threading.Lock()
    worker._ground_truth_max_age_ns=200_000_000
    worker._reset_oracle_trace_state={'lock':threading.Lock(),'remaining':0,
        'producer_detail':False,'schedstat_remaining':1}
    worker._oracle_schedstat_reader=lambda:(_ for _ in ()).throw(OSError('not readable'))
    msg=Odometry();msg.header.stamp.sec=2;msg.header.stamp.nanosec=210_000_000
    def fail(_message, **_kwargs): raise ValueError('original ingress error')
    receive=worker.observed_callback(Odometry,'/mecanum/internal/ground_truth/odom',fail)
    now=time.time_ns()
    with pytest.raises(ValueError,match='original ingress error'):
        receive(serialize_message(msg),{'publication_sequence_number':1,
            'source_timestamp':now-151_000_000,'received_timestamp':now-150_000_000})
    probe=next(f for e,f in events if e=='RESET_ORACLE_SCHEDSTAT')
    assert probe['before']['status']==probe['after']['status']=='unavailable'
    assert 'not readable' in probe['before']['error']


def test_oracle_schedstat_rejects_malformed_counters_without_propagating():
    for value in (None, (1,2), (-1,2,3), ('1',2,3)):
        captured=runner_module.capture_oracle_schedstat(lambda:value)
        assert captured['status']=='unavailable' and captured['schedstat'] is None
        assert captured['read_started_ns'] <= captured['read_completed_ns']


def test_observed_emit_lock_reports_true_contention_without_losing_order():
    worker=object.__new__(TrainingWorkerIO)
    worker._emit_lock=threading.RLock();worker._oracle_lock_probe=threading.local()
    worker._event_sink_owner=None;worker.events=[];rows=[]
    worker._event_sink=lambda name,facts:rows.append((name,facts))
    locked=threading.Event();release=threading.Event();done=threading.Event();probe={}
    def holder():
        with worker._emit_lock:
            locked.set();assert release.wait(2.)
    def producer():
        worker._oracle_lock_probe.current=probe
        worker._emit('PHYSICS_PAIR',{'iteration':61})
        done.set()
    a=threading.Thread(target=holder);a.start();assert locked.wait(1.)
    b=threading.Thread(target=producer);b.start()
    try:assert not done.wait(.02)
    finally:release.set()
    a.join(1.);b.join(1.)
    assert not a.is_alive() and not b.is_alive()
    row=probe['emit_lock_attempts'][0]
    assert row['event']=='PHYSICS_PAIR' and row['immediate'] is False
    assert row['holder_before_try'] is None and row['holder_after_failed_try'] is None
    assert f'owner={a.ident}' in row['lock_repr_after_failed_try']
    assert row['try_returned_ns'] <= row['lock_repr_started_ns'] <= row['lock_repr_completed_ns'] <= row['acquired_ns']
    assert row['started_ns']<=row['try_returned_ns']<=row['acquired_ns']
    assert [row for row in rows if row[0]=='PHYSICS_PAIR']==[('PHYSICS_PAIR',{'iteration':61})]


def test_observed_emit_lock_reentrant_and_exception_release():
    worker=object.__new__(TrainingWorkerIO)
    worker._emit_lock=threading.RLock();worker._oracle_lock_probe=threading.local()
    worker._oracle_lock_probe.current={};worker._event_sink_owner=None;worker.events=[]
    worker._event_sink=lambda *_args:(_ for _ in ()).throw(ValueError('sink failure'))
    with worker._emit_lock:
        with pytest.raises(ValueError,match='sink failure'):
            worker._emit('PHYSICS_PAIR',{'iteration':61})
        assert worker._oracle_lock_probe.current['emit_lock_attempts'][0]['immediate'] is True
        assert worker._oracle_lock_probe.current['emit_lock_attempts'][0]['lock_repr_after_failed_try'] is None
    acquired=[]
    def check():
        with worker._emit_lock:acquired.append(True)
    thread=threading.Thread(target=check);thread.start();thread.join(1.)
    assert acquired==[True] and not thread.is_alive()


def test_observed_emit_lock_caps_probes_without_losing_events():
    worker=object.__new__(TrainingWorkerIO)
    worker._emit_lock=threading.RLock();worker._oracle_lock_probe=threading.local()
    worker._oracle_lock_probe.current={};worker._event_sink_owner=None;worker.events=[]
    events=[];worker._event_sink=lambda name,facts:events.append((name,facts))
    for n in range(35):worker._emit('PHYSICS_PAIR',{'iteration':n})
    probe=worker._oracle_lock_probe.current
    assert len(probe['emit_lock_attempts'])==32 and probe['emit_lock_omitted']==3
    assert [facts['iteration'] for _,facts in events]==list(range(35))


def test_emit_holder_snapshot_reports_observations_during_real_contention():
    worker = object.__new__(TrainingWorkerIO)
    attempted = threading.Event()
    class SignallingLock:
        def __init__(self): self.lock=threading.RLock(); self.failed=False
        def acquire(self, blocking=True):
            if blocking and self.failed: attempted.set()
            result=self.lock.acquire(blocking=blocking)
            if not blocking and not result: self.failed=True
            return result
        def release(self): self.lock.release()
        def __enter__(self): self.acquire(); return self
        def __exit__(self, *_args): self.release()
    worker._emit_lock = SignallingLock(); worker._oracle_lock_probe = threading.local()
    worker._reset_emit_trace_state = {'lock':threading.Lock(), 'remaining':0, 'holder_detail':True}
    worker._event_sink_owner = None; worker.events = []; rows = []
    entered, release = threading.Event(), threading.Event()
    def sink(name, facts):
        rows.append((name, facts))
        if name == 'HELD':
            entered.set(); assert release.wait(2.)
    worker._event_sink = sink
    holder = threading.Thread(target=lambda:worker._emit('HELD', {}), name='holder-test')
    probe = {}
    def producer():
        worker._oracle_lock_probe.current = probe
        worker._emit('PHYSICS_PAIR', {'iteration':61})
    holder.start(); assert entered.wait(1.)
    waiter = threading.Thread(target=producer); waiter.start()
    try: assert attempted.wait(1.)
    finally: release.set()
    holder.join(1.); waiter.join(1.)
    assert not holder.is_alive() and not waiter.is_alive()
    row=probe['emit_lock_attempts'][0]
    assert row['immediate'] is False
    assert row['holder_before_try']==row['holder_after_failed_try']
    h=row['holder_after_failed_try']
    assert h['event']=='HELD' and h['thread_name']=='holder-test' and h['thread_id']==holder.ident
    assert h['acquired_ns'] <= row['holder_before_try_observed_ns'] <= row['try_returned_ns'] <= row['holder_after_failed_try_observed_ns'] <= row['acquired_ns']
    assert [x for x in rows if x[0] in ('HELD','PHYSICS_PAIR')]==[('HELD',{}),('PHYSICS_PAIR',{'iteration':61})]
    assert getattr(worker,'_emit_trace_holder',None) is None


def test_emit_holder_snapshot_preserves_different_racing_observations():
    from mecanum_nav_rl.runtime_simulation.b23_runner import observed_emit_lock
    class Owner: pass
    owner=Owner(); owner._emit_trace_holder={'event':'FIRST'}
    class ChangingLock:
        def acquire(self, blocking=True):
            if not blocking:
                owner._emit_trace_holder={'event':'SECOND'}
                return False
            return True
        def release(self): pass
    probe={}
    with observed_emit_lock(ChangingLock(),probe,'PROBE',owner): pass
    row=probe['emit_lock_attempts'][0]
    assert row['holder_before_try']=={'event':'FIRST'}
    assert row['holder_after_failed_try']=={'event':'SECOND'}


def test_emit_holder_snapshot_nested_and_sink_exception_restore():
    worker=object.__new__(TrainingWorkerIO)
    worker._emit_lock=threading.RLock(); worker._oracle_lock_probe=threading.local()
    worker._reset_emit_trace_state={'lock':threading.Lock(),'remaining':0,'holder_detail':True}
    worker._event_sink_owner=None;worker.events=[]; observed=[]
    def sink(name, facts):
        observed.append(worker._emit_trace_holder['event'])
        if name=='OUTER':
            with pytest.raises(ValueError,match='inner failure'):
                worker._emit('INNER',{})
            observed.append(worker._emit_trace_holder['event'])
        else:
            raise ValueError('inner failure')
    worker._event_sink=sink
    worker._emit('OUTER',{})
    assert observed==['OUTER','INNER','OUTER']
    assert getattr(worker,'_emit_trace_holder',None) is None


def test_emit_lock_repr_failure_is_diagnostic_only():
    from mecanum_nav_rl.runtime_simulation.b23_runner import observed_emit_lock
    class ReprFailureLock:
        def __init__(self): self.released=False
        def acquire(self,blocking=True): return bool(blocking)
        def release(self): self.released=True
        def __repr__(self): raise ValueError('diagnostic failure')
    lock=ReprFailureLock(); probe={}; delivered=[]
    with observed_emit_lock(lock,probe,'PHYSICS_PAIR'):
        delivered.append(1)
    row=probe['emit_lock_attempts'][0]
    assert row['lock_repr_after_failed_try'] is None and row['lock_repr_error']=='ValueError'
    assert row['lock_repr_started_ns'] <= row['lock_repr_completed_ns']
    assert delivered==[1] and lock.released


def test_emit_lock_repr_after_failed_try_can_observe_new_owner_or_unlocked():
    from mecanum_nav_rl.runtime_simulation.b23_runner import observed_emit_lock
    class ChangedLock:
        def acquire(self,blocking=True): return bool(blocking)
        def release(self): pass
        def __repr__(self): return '<unlocked _thread.RLock object owner=0 count=0>'
    probe={}
    with observed_emit_lock(ChangedLock(),probe,'PHYSICS_PAIR'): pass
    row=probe['emit_lock_attempts'][0]
    assert row['immediate'] is False and 'owner=0' in row['lock_repr_after_failed_try']


def test_emit_lock_repr_is_bounded():
    from mecanum_nav_rl.runtime_simulation.b23_runner import observed_emit_lock
    class LongReprLock:
        def acquire(self,blocking=True): return bool(blocking)
        def release(self): pass
        def __repr__(self): return 'x'*1000
    probe={}
    with observed_emit_lock(LongReprLock(),probe,'PHYSICS_PAIR'): pass
    assert len(probe['emit_lock_attempts'][0]['lock_repr_after_failed_try'])==256


def test_oracle_take_timing_wraps_jazzy_take_without_changing_delivery():
    import asyncio
    from rclpy.executors import SingleThreadedExecutor
    from rclpy.subscription import Subscription
    from mecanum_nav_rl.runtime_simulation.b23_runner import install_oracle_take_timing, _B23_EXECUTOR_DISPATCH
    class Handle:
        def __init__(self,result): self.result=result; self.calls=0
        def __enter__(self): return self
        def __exit__(self,*args): return False
        def take_message(self,typ,raw): self.calls+=1; return self.result
    class Sub:
        msg_type=bytes; raw=True; _callback_type=Subscription.CallbackType.WithMessageInfo
        def __init__(self,result): self.handle=Handle(result);self.received=[]
        def callback(self,*args): self.received.append(args)
    executor=object.__new__(SingleThreadedExecutor)
    executor._sigint_gc=None
    assert install_oracle_take_timing(executor)
    info={'publication_sequence_number':7,'source_timestamp':11,'received_timestamp':22}
    sub=Sub((b'synthetic-cdr',info)); _B23_EXECUTOR_DISPATCH.current={}
    try:
        result=executor._take_subscription(sub); marks=dict(_B23_EXECUTOR_DISPATCH.current)
        asyncio.run(result())
        assert sub.handle.calls==1 and sub.received==[(b'synthetic-cdr',info)]
        assert marks['take_started_ns']<=marks['take_returned_ns']
        assert type(marks['take_returned_system_ns']) is int
        assert marks['take_returned_ns']<=marks['take_clock_before_ns']<=marks['take_clock_after_ns']
        empty=Sub(None); assert executor._take_subscription(empty) is None and empty.handle.calls==1
        class Broken(Handle):
            def take_message(self,*args): raise ValueError('original take failure')
        sub.handle=Broken(None)
        with pytest.raises(ValueError,match='original take failure'): executor._take_subscription(sub)
    finally:
        _B23_EXECUTOR_DISPATCH.current=None


def test_oracle_take_timing_refuses_unknown_executor_implementation():
    from mecanum_nav_rl.runtime_simulation.b23_runner import install_oracle_take_timing
    class Other:
        def _take_subscription(self,sub): return 'unchanged'
    executor=Other()
    assert not install_oracle_take_timing(executor)
    assert executor._take_subscription(None)=='unchanged'


def test_jazzy_handler_take_timing_preserves_callback_group_and_dispatch_cleanup():
    from rclpy.executors import SingleThreadedExecutor, Executor
    from rclpy.subscription import Subscription
    from mecanum_nav_rl.runtime_simulation.b23_runner import install_oracle_take_timing, _B23_EXECUTOR_DISPATCH
    seen=[]
    class Group:
        def beginning_execution(self,entity): seen.append('begin'); return True
        def ending_execution(self,entity): seen.append('end')
    class Handle:
        def __enter__(self):return self
        def __exit__(self,*args):return False
        def take_message(self,typ,raw):seen.append('take');return b'wire',{'publication_sequence_number':9}
    class Entity:
        msg_type=bytes;raw=True;_callback_type=Subscription.CallbackType.WithMessageInfo
        topic_name='/mecanum/internal/ground_truth/odom'
        def __init__(self):self.handle=Handle();self.callback_group=Group();self._executor_event=False
        def callback(self,raw,info):
            seen.append(('callback',raw,info,dict(_B23_EXECUTOR_DISPATCH.current)))
    class Tracker:
        def __enter__(self):return self
        def __exit__(self,*args):return False
    executor=object.__new__(SingleThreadedExecutor);executor._sigint_gc=None
    executor._guard=NS(trigger=lambda:seen.append('trigger'));executor._is_shutdown=False
    executor._work_tracker=Tracker();executor._tasks_lock=threading.Lock();executor._pending_tasks={}
    assert install_oracle_take_timing(executor)
    entity=Entity(); task=Executor._make_handler(executor,entity,None,executor._take_subscription)
    batch=NS(wait_for_ready_callbacks=lambda **_:(task,entity,NS(get_name=lambda:'oracle')))
    assert runner_module.spin_ready_callback_batch(batch,max_callbacks=1)==1
    assert seen[0]=='begin' and seen[1]=='take' and seen[2]=='trigger'
    callback=seen[3];assert callback[0:3]==('callback',b'wire',{'publication_sequence_number':9})
    assert callback[3]['take_started_ns']<=callback[3]['take_returned_ns']
    assert seen[4:]==['end','trigger'] and _B23_EXECUTOR_DISPATCH.current is None


def test_oracle_diagnostic_does_not_wait_for_emit_lock_after_delivery(tmp_path):
    from nav_msgs.msg import Odometry
    from rclpy.serialization import serialize_message
    from mecanum_nav_rl.runtime_simulation.b23_runner import QueuedRunEvidence, RunEvidence
    sink=QueuedRunEvidence(RunEvidence(tmp_path,'worker',run_id='offline',invocation_id='offline'))
    worker=object.__new__(TrainingWorkerIO);worker._emit_lock=threading.RLock()
    worker._event_sink_owner=sink;worker._event_sink=sink.record;worker.emit=worker._emit
    worker.events=[];worker._accepted_policy_event_keys=set();worker.now=time.monotonic_ns
    worker.ros_now=lambda:2_210_000_000;worker._last_dds_publication_sequences={}
    worker._r07c_restart_started_ns=None;worker.fault_hooks=set();worker.descriptor={};worker.ingress=None
    worker._pending_future_receipts=[];worker._pending_future_receipts_lock=threading.Lock()
    worker._pending_future_ground_truth=[];worker._pending_future_ground_truth_lock=threading.Lock()
    worker._ground_truth_max_age_ns=200_000_000
    worker._reset_oracle_trace_state={'lock':threading.Lock(),'remaining':1,'producer_detail':False}
    entered=threading.Event();proceed=threading.Event();done=threading.Event();errors=[]
    def consumer(*args,**kwargs):entered.set();assert proceed.wait(2.)
    receive=worker.observed_callback(Odometry,'/mecanum/internal/ground_truth/odom',consumer)
    msg=Odometry();msg.header.stamp.sec=2;msg.header.stamp.nanosec=210_000_000
    wire=serialize_message(msg)
    def call():
        try:
            now=time.time_ns();receive(wire,{'publication_sequence_number':1,'source_timestamp':now,'received_timestamp':now})
        except BaseException as error:errors.append(error)
        finally:done.set()
    thread=threading.Thread(target=call);thread.start()
    try:
        assert entered.wait(1.)
        with worker._emit_lock:
            time.sleep(.03)
            proceed.set();finished_while_locked=done.wait(.2)
    finally:
        proceed.set();thread.join(2.);sink.close(deadline_ns=time.monotonic_ns()+2_000_000_000)
    assert finished_while_locked, 'oracle diagnostic waited for unrelated _emit_lock holder'
    assert not errors and not thread.is_alive()
    import json
    rows=[json.loads(line) for line in (tmp_path/'worker-events.jsonl').open()]
    names=[row['event'] for row in rows]
    assert names.index('INGRESS_WIRE_RECEIVED') < names.index('RESET_ORACLE_CALLBACK_TIMING') < names.index('B23_INGRESS_CALLBACK_SLOW')


@pytest.mark.parametrize('callback_fails', [False, True])
def test_oracle_diagnostic_queue_failure_fails_closed_without_masking_callback(tmp_path,callback_fails):
    from nav_msgs.msg import Odometry
    from rclpy.serialization import serialize_message
    from mecanum_nav_rl.runtime_simulation.b23_runner import QueuedRunEvidence, RunEvidence
    sink=QueuedRunEvidence(RunEvidence(tmp_path,'worker',run_id='offline',invocation_id='offline'))
    worker=object.__new__(TrainingWorkerIO);worker._emit_lock=threading.RLock()
    worker._event_sink_owner=sink;worker.events=[];worker._accepted_policy_event_keys=set()
    def record(name,facts):
        if name=='RESET_ORACLE_CALLBACK_TIMING':
            sink._error=RuntimeError('synthetic queue failure')
        return sink.record(name,facts)
    worker._event_sink=record;worker.emit=worker._emit;worker.now=time.monotonic_ns
    worker.ros_now=lambda:2_210_000_000;worker._last_dds_publication_sequences={}
    worker._r07c_restart_started_ns=None;worker.fault_hooks=set();worker.descriptor={};worker.ingress=None
    worker._pending_future_receipts=[];worker._pending_future_receipts_lock=threading.Lock()
    worker._pending_future_ground_truth=[];worker._pending_future_ground_truth_lock=threading.Lock()
    worker._ground_truth_max_age_ns=200_000_000
    worker._reset_oracle_trace_state={'lock':threading.Lock(),'remaining':1,'producer_detail':False}
    def consumer(*args,**kwargs):
        if callback_fails:raise ValueError('original callback failure')
    receive=worker.observed_callback(Odometry,'/mecanum/internal/ground_truth/odom',consumer)
    msg=Odometry();msg.header.stamp.sec=2;msg.header.stamp.nanosec=210_000_000
    now=time.time_ns()
    try:
        with pytest.raises(ValueError if callback_fails else RuntimeError,
                match='original callback failure' if callback_fails else 'queued worker evidence writer failed'):
            receive(serialize_message(msg),{'publication_sequence_number':1,'source_timestamp':now,'received_timestamp':now})
    finally:
        with pytest.raises(RuntimeError,match='queued worker evidence writer failed'):
            sink.close(deadline_ns=time.monotonic_ns()+2_000_000_000)
    assert isinstance(sink.error,RuntimeError)


def test_oracle_gap_accumulates_wait_and_yield_without_changing_executor_order():
    from rclpy.executors import TimeoutException
    from mecanum_nav_rl.runtime_simulation.b23_runner import _B23_EXECUTOR_DISPATCH
    seen=[];done=threading.Event()
    class Handler:
        def __call__(self):seen.append('callback')
        def exception(self):return None
        def result(self):return None
    class Executor:
        def __init__(self):self.n=0
        def wait_for_ready_callbacks(self,**kwargs):
            self.n+=1;seen.append('wait')
            if self.n==1:return Handler(),NS(topic_name='oracle'),NS(get_name=lambda:'oracle')
            raise TimeoutException()
    def yielding(duration):seen.append(('yield',duration));done.set()
    _B23_EXECUTOR_DISPATCH.oracle_gap_enabled=True
    _B23_EXECUTOR_DISPATCH.oracle_gap={'wait_count':0,'wait_total_ns':0,
        'wait_last_start_ns':None,'wait_last_end_ns':None,'yield_count':0,'yield_total_ns':0,
        'yield_last_start_ns':None,'yield_last_end_ns':None}
    try:
        runner_module.spin_worker_executor_until_stopped(Executor(),done,yield_fn=yielding)
        gap=dict(_B23_EXECUTOR_DISPATCH.oracle_gap)
    finally:
        _B23_EXECUTOR_DISPATCH.oracle_gap_enabled=False;_B23_EXECUTOR_DISPATCH.oracle_gap=None
    assert seen==['wait','callback','wait',('yield',0)]
    assert gap['wait_count']==2 and gap['yield_count']==1
    assert gap['wait_total_ns']>=0 and gap['yield_total_ns']>=0
    assert gap['wait_last_start_ns']<=gap['wait_last_end_ns']
    assert gap['yield_last_start_ns']<=gap['yield_last_end_ns']
    assert _B23_EXECUTOR_DISPATCH.current is None


def test_oracle_gap_measurement_preserves_yield_exception():
    from rclpy.executors import TimeoutException
    from mecanum_nav_rl.runtime_simulation.b23_runner import _B23_EXECUTOR_DISPATCH
    class Executor:
        def wait_for_ready_callbacks(self,**kwargs):raise TimeoutException()
    def yielding(_):raise ValueError('yield failure')
    _B23_EXECUTOR_DISPATCH.oracle_gap_enabled=True
    _B23_EXECUTOR_DISPATCH.oracle_gap={'wait_count':0,'wait_total_ns':0,
        'wait_last_start_ns':None,'wait_last_end_ns':None,'yield_count':0,'yield_total_ns':0,
        'yield_last_start_ns':None,'yield_last_end_ns':None}
    try:
        with pytest.raises(ValueError,match='yield failure'):
            runner_module.spin_worker_executor_until_stopped(Executor(),threading.Event(),yield_fn=yielding)
    finally:
        _B23_EXECUTOR_DISPATCH.oracle_gap_enabled=False;_B23_EXECUTOR_DISPATCH.oracle_gap=None


def test_safety_timer_overrun_diagnostic_does_not_block_tick_on_emit_lock(tmp_path):
    from mecanum_nav_rl.runtime_safety.safety_supervisor_node import SafetySupervisorNode
    from mecanum_nav_rl.runtime_simulation.b23_runner import QueuedRunEvidence, RunEvidence

    sink = QueuedRunEvidence(RunEvidence(tmp_path, 'worker', run_id='offline', invocation_id='offline'))
    worker = object.__new__(TrainingWorkerIO)
    worker._emit_lock = threading.RLock()
    worker._event_sink_owner = sink
    worker._event_sink = sink.record
    worker.emit = worker._emit
    worker.events = []
    worker._accepted_policy_event_keys = set()
    ticked = threading.Event()
    done = threading.Event()
    errors = []
    # This is the production timer method with a stand-in tick, not a ROS graph.
    adapter = NS(emit=worker.emit, tick=ticked.set, safety_period_ns=20_000_000,
        last_tick_phase_timing=None)
    node = NS(local_training=adapter, _local_training_steady_now_ns=lambda:100_000_000,
        _local_training_last_timer_ns=0, _local_training_last_callback_wall_ns=1,
        _local_training_last_callback_cpu_ns=1, _take_local_training_callback_stats=lambda:{})

    def run():
        try:
            SafetySupervisorNode._tick_local_training_steady(node)
        except BaseException as error:
            errors.append(error)
        finally:
            done.set()

    thread = threading.Thread(target=run)
    try:
        with worker._emit_lock:
            thread.start()
            tick_while_held = ticked.wait(.2)
    finally:
        thread.join(2.)
        sink.close(deadline_ns=time.monotonic_ns()+2_000_000_000)
    assert tick_while_held, 'overrun diagnostic held up the periodic Safety tick'
    assert done.is_set() and not errors
    import json
    rows = [json.loads(line) for line in (tmp_path/'worker-events.jsonl').open()]
    event = next(row for row in rows if row['event']=='SAFETY_TIMER_OVERRUN')
    assert event['facts']['period_ns']==20_000_000 and event['facts']['gap_ns']==100_000_000


def test_safety_timing_whitelist_retains_facts_and_critical_event_lock(tmp_path):
    from mecanum_nav_rl.runtime_simulation.b23_runner import QueuedRunEvidence, RunEvidence
    import json

    sink = QueuedRunEvidence(RunEvidence(tmp_path, 'worker', run_id='offline', invocation_id='offline'))
    worker = object.__new__(TrainingWorkerIO)
    worker._emit_lock = threading.RLock()
    worker._event_sink_owner = sink
    worker._event_sink = sink.record
    worker.events = []
    worker._accepted_policy_event_keys = set()
    names = ('SAFETY_CALLBACK_QUEUE_DELAY_SNAPSHOT', 'SAFETY_TIMER_CALLBACK_SLOW',
        'SAFETY_TIMER_OVERRUN', 'SAFETY_STATE_PUBLICATION_SERIALIZATION_HOLD')
    diagnostic_done = threading.Event()
    critical_started = threading.Event()
    critical_done = threading.Event()
    errors = []

    def emit_diagnostics():
        try:
            for idx, name in enumerate(names):
                worker._emit(name, {'sequence':idx, 'nested':{'value':idx}})
        except BaseException as error:
            errors.append(error)
        finally:
            diagnostic_done.set()

    def emit_critical():
        critical_started.set()
        try:
            worker._emit('SAFETY_REJECTED', {'source':4, 'sequence':91})
        except BaseException as error:
            errors.append(error)
        finally:
            critical_done.set()

    diag = threading.Thread(target=emit_diagnostics)
    critical = threading.Thread(target=emit_critical)
    try:
        with worker._emit_lock:
            diag.start()
            critical.start()
            assert critical_started.wait(1.)
            diag_completed = diagnostic_done.wait(.3)
            critical_blocked = not critical_done.is_set()
    finally:
        diag.join(2.)
        critical.join(2.)
        sink.close(deadline_ns=time.monotonic_ns()+2_000_000_000)
    assert diag_completed and critical_blocked and not errors
    rows = [json.loads(line) for line in (tmp_path/'worker-events.jsonl').open()]
    selected = [row for row in rows if row['event'] in names]
    assert [row['event'] for row in selected]==list(names)
    assert [row['facts'] for row in selected]==[{'sequence':i, 'nested':{'value':i}} for i in range(4)]
    assert worker.events==[('SAFETY_REJECTED', {'source':4, 'sequence':91})]


def test_safety_timing_whitelist_retains_queue_error(tmp_path):
    from mecanum_nav_rl.runtime_simulation.b23_runner import QueuedRunEvidence, RunEvidence

    sink = QueuedRunEvidence(RunEvidence(tmp_path, 'worker', run_id='offline', invocation_id='offline'))
    worker = object.__new__(TrainingWorkerIO)
    worker._emit_lock = threading.RLock()
    worker._event_sink_owner = sink
    worker._event_sink = sink.record
    worker.events = []
    sink._error = RuntimeError('synthetic queue failure')
    try:
        with pytest.raises(RuntimeError, match='queued worker evidence writer failed'):
            worker._emit('SAFETY_TIMER_OVERRUN', {'gap_ns':99})
    finally:
        with pytest.raises(RuntimeError, match='queued worker evidence writer failed'):
            sink.close(deadline_ns=time.monotonic_ns()+2_000_000_000)


def test_r01a_ingress_lock_capture_is_opt_in_and_closes_on_failure():
    from mecanum_nav_rl.runtime_simulation.b23_runner import oracle_lock_attribution_enabled, r01a_ingress_lock_capture
    from mecanum_nav_rl.runtime_simulation.local_training_lock_probe import BoundedIngressLock, BoundedEmitLock
    assert oracle_lock_attribution_enabled({'case':'R01a'}) is False
    assert oracle_lock_attribution_enabled({'case':'R01a', 'oracle_lock_attribution':True}) is True
    with pytest.raises(ValueError, match='R01a only'):
        oracle_lock_attribution_enabled({'case':'R08', 'oracle_lock_attribution':True})
    with pytest.raises(ValueError, match='R01a only'):
        oracle_lock_attribution_enabled({'case':'R01a', 'oracle_lock_attribution':1})
    probe = BoundedIngressLock()
    emit_probe = BoundedEmitLock()
    io = NS(ingress=NS(lock=probe), _emit_lock=emit_probe)
    with pytest.raises(ValueError, match='reset failed'):
        with r01a_ingress_lock_capture(io):
            raise ValueError('reset failed')
    assert probe.report()['window']['end_ns'] is not None
    assert emit_probe.report()['window']['end_ns'] is not None

    class BrokenEmit(BoundedEmitLock):
        def close_window(self): raise OSError('probe clock failure')
    io._emit_lock = BrokenEmit()
    with pytest.raises(ValueError, match='reset failed'):
        with r01a_ingress_lock_capture(io):
            raise ValueError('reset failed')
    assert io._emit_lock._metadata_errors


def test_probe_drain_after_failed_pump_only_when_writers_joined(tmp_path, monkeypatch):
    """Pump lỗi vẫn được báo; chỉ xuất probe khi mọi writer thật đã dừng."""
    import asyncio
    from mecanum_nav_rl.runtime_simulation.b23_runner import TrainingWorkerIO, BoundedPhysicsWakeProbe
    from mecanum_nav_rl.runtime_simulation.local_training_lock_probe import BoundedIngressLock, BoundedEmitLock

    async def exercise(writer_alive):
        class Gate:
            def set_policy_hold(self, value): pass
            def set_stream_enabled(self, value): pass
        class Ingress:
            lock = BoundedIngressLock()
            def inhibit(self): pass
            def pause_admission_publication(self): pass
        class Control:
            owned_calls = []
            async def inhibit(self, *, deadline_ns): await asyncio.sleep(0)
            def cancel_pending_calls(self): pass
        class Thread:
            def is_alive(self): return writer_alive
        async def broken_pump():
            raise RuntimeError('oracle executor failed')
        io = TrainingWorkerIO.__new__(TrainingWorkerIO)
        io._lock_attribution = True
        io._emit_lock = BoundedEmitLock()
        io._emit_lock.open_window()
        io._physics_wake_probe = BoundedPhysicsWakeProbe()
        io._physics_wake_probe.open()
        io.safety = NS(local_training=Gate(), _local_training_timer_thread=Thread(),
            _local_training_cutoff_retry_threads=set(),
            _stop_local_training_periodic_timer=lambda: None)
        io.ingress = Ingress()
        io.subscriptions = []
        io.pump_task = asyncio.create_task(broken_pump())
        io.calls = []
        io.control = Control()
        io._r07b_cleanup_control = None
        io.now = lambda: 100
        io.close_context = lambda: []
        io._stop_worker_executor_thread = lambda **kwargs: True
        io.emit = lambda *args: None
        io.descriptor = {'run_id':'run', 'invocation_id':'inv', 'session_id':'session', 'run_root':str(tmp_path)}
        result = await io.stop(deadline_ns=1_000_000_000)
        assert not result
        assert any('pump_join:' in error and 'oracle executor failed' in error for error in io.cleanup_errors)
        return io.cleanup_errors

    errors = asyncio.run(exercise(False))
    report = tmp_path / 'ingress-lock-probe.json'
    assert report.exists()
    assert json.loads(report.read_text())['run_id'] == 'run'
    emit_report = tmp_path / 'emit-lock-probe.json'
    assert json.loads(emit_report.read_text())['session_id'] == 'session'
    scan_report = tmp_path / 'scan-split-probe.json'
    assert json.loads(scan_report.read_text())['invocation_id'] == 'inv'
    assert json.loads(scan_report.read_text())['records'] == []
    wake_report = tmp_path / 'physics-wake-probe.json'
    assert json.loads(wake_report.read_text())['session_id'] == 'session'
    report.unlink()
    emit_report.unlink()
    scan_report.unlink()
    wake_report.unlink()
    errors = asyncio.run(exercise(True))
    assert not report.exists()
    assert not emit_report.exists()
    assert not scan_report.exists()
    assert not wake_report.exists()
    assert 'ingress_lock_probe_not_drained_after_unclean_join' in errors
    (tmp_path / 'oracle-dispatch-probe.json').unlink()
    original_write = runner_module.write_record_once
    def fail_scan_write(path, data):
        if path.name == 'scan-split-probe.json':
            raise OSError('synthetic scan report failure')
        return original_write(path, data)
    monkeypatch.setattr(runner_module, 'write_record_once', fail_scan_write)
    errors = asyncio.run(exercise(False))
    assert any('scan_split_probe_write:' in error for error in errors)
    assert not scan_report.exists()
    for artifact in ('ingress-lock-probe.json', 'emit-lock-probe.json', 'oracle-dispatch-probe.json', 'physics-wake-probe.json'):
        (tmp_path / artifact).unlink()
    def fail_wake_write(path, data):
        if path.name == 'physics-wake-probe.json':
            raise OSError('synthetic wake report failure')
        return original_write(path, data)
    monkeypatch.setattr(runner_module, 'write_record_once', fail_wake_write)
    errors = asyncio.run(exercise(False))
    assert any('physics_wake_probe_write:' in error for error in errors)
    assert not wake_report.exists()
    assert scan_report.exists()
    for artifact in ('ingress-lock-probe.json', 'emit-lock-probe.json',
                     'oracle-dispatch-probe.json', 'scan-split-probe.json'):
        (tmp_path / artifact).unlink()
    def fail_emit_write(path, data):
        if path.name == 'emit-lock-probe.json':
            raise OSError('synthetic emit report failure')
        return original_write(path, data)
    monkeypatch.setattr(runner_module, 'write_record_once', fail_emit_write)
    errors = asyncio.run(exercise(False))
    assert any('emit_lock_probe_write:' in error for error in errors)
    assert any('pump_join:' in error and 'oracle executor failed' in error for error in errors)
    assert not emit_report.exists()


@pytest.mark.parametrize('lock_attribution', [False, True])
def test_reset_schedstat_disabled_on_both_trace_stages(lock_attribution):
    """Callback oracle production không đọc schedstat khi reset."""
    import asyncio
    import hashlib
    from nav_msgs.msg import Odometry
    from rclpy.serialization import serialize_message

    worker = object.__new__(TrainingWorkerIO)
    worker.now = time.monotonic_ns
    worker.ros_now = lambda: 2_210_000_000
    worker._lock_attribution = lock_attribution
    events, delivered, reads = [], [], []
    worker.events = []
    worker._event_sink_owner = None
    worker._oracle_lock_probe = threading.local()
    worker._emit_lock = threading.RLock()
    worker._event_sink = lambda event, facts: events.append((event, facts))
    worker.emit = worker._emit
    worker._last_dds_publication_sequences = {}
    worker._r07c_restart_started_ns = None
    worker.fault_hooks = set()
    worker.descriptor = {}
    worker.ingress = None
    worker._pending_future_receipts = []
    worker._pending_future_receipts_lock = threading.Lock()
    worker._pending_future_ground_truth = []
    worker._pending_future_ground_truth_lock = threading.Lock()
    worker._ground_truth_max_age_ns = 200_000_000
    worker._oracle_schedstat_reader = lambda: (reads.append(1) or (10, 20, 1))
    msg = Odometry()
    msg.header.stamp.sec, msg.header.stamp.nanosec = 2, 210_000_000
    wire = serialize_message(msg)
    digest = hashlib.sha256(wire).hexdigest()
    receive = worker.observed_callback(Odometry, '/mecanum/internal/ground_truth/odom',
        lambda value, received_steady_ns=None: delivered.append((value, received_steady_ns)))

    def deliver(seq):
        now = time.time_ns()
        receive(wire, {'publication_sequence_number':seq,
            'source_timestamp':now - 151_000_000, 'received_timestamp':now - 150_000_000})

    class Adapter:
        async def execute_async(self):
            assert worker._reset_oracle_trace_state.get('schedstat_remaining', 0) == 0
            deliver(1)
            assert not reads
            runner_module.refresh_reset_oracle_trace_after_scan(worker)
            deliver(2)
            return 'done'

    assert asyncio.run(runner_module.execute_reset_with_bounded_thread_handoff(
        Adapter(), trace_owner=worker)) == 'done'
    wires = [facts for name, facts in events if name == 'INGRESS_WIRE_RECEIVED']
    probes = [facts for name, facts in events if name == 'RESET_ORACLE_SCHEDSTAT']
    assert len(delivered) == len(wires) == 2
    assert all(facts['wire_sha256'] == digest for facts in wires)
    assert all(value.header.stamp.nanosec == 210_000_000 and stamp > 0 for value, stamp in delivered)
    assert len(reads) == 0
    assert len(probes) == 0


def test_oracle_dispatch_capture_tracks_rising_age_and_caps():
    """Gắn timing producer với wire thật, giới hạn và ghi rõ số bị bỏ."""
    import hashlib
    from nav_msgs.msg import Odometry
    from rclpy.serialization import serialize_message
    from mecanum_nav_rl.runtime_simulation.local_training_lock_probe import BoundedIngressLock

    class Sink:
        def record(self, event, facts, *, collected_ns=None): pass
        def sync(self): pass
        def close(self): pass
    queued = QueuedRunEvidence(Sink(), capacity=4096)
    worker = object.__new__(TrainingWorkerIO)
    worker.now = time.monotonic_ns
    worker.ros_now = lambda: 2_210_000_000
    worker._lock_attribution = True
    worker._oracle_dispatch_records, worker._oracle_dispatch_dropped = [], 0
    worker._event_sink_owner = queued
    worker._event_sink = queued.record
    worker.events = []
    worker._oracle_lock_probe = threading.local()
    worker._emit_lock = threading.RLock()
    worker.emit = worker._emit
    worker._last_dds_publication_sequences = {}
    worker._r07c_restart_started_ns = None
    worker.fault_hooks = set()
    worker.descriptor = {}
    lock = BoundedIngressLock()
    lock.open_window()
    worker.ingress = NS(lock=lock)
    worker._pending_future_receipts = []
    worker._pending_future_receipts_lock = threading.Lock()
    worker._pending_future_ground_truth = []
    worker._pending_future_ground_truth_lock = threading.Lock()
    worker._ground_truth_max_age_ns = 200_000_000
    delivered = []
    msg = Odometry()
    msg.header.stamp.sec, msg.header.stamp.nanosec = 2, 210_000_000
    wire = serialize_message(msg)
    receive = worker.observed_callback(Odometry, '/mecanum/internal/ground_truth/odom',
        lambda value, received_steady_ns=None: delivered.append(value))
    try:
        for seq in range(1, 35):
            now = time.time_ns()
            age = 10_000_000 if seq == 1 else 90_000_000
            receive(wire, {'publication_sequence_number':seq,
                'source_timestamp':now-age, 'received_timestamp':now-age})
            if seq == 1:
                assert worker._oracle_dispatch_records[0]['publication_sequence_number'] == 1
                assert worker._oracle_dispatch_records[0]['dds_to_callback_system_ns'] < 50_000_000
        lock.close_window()
        assert len(delivered) == 34
        assert len(worker._oracle_dispatch_records) == 32
        assert worker._oracle_dispatch_dropped == 2
        assert [row['publication_sequence_number'] for row in worker._oracle_dispatch_records] == list(range(3, 35))
        assert all(row['wire_sha256'] == hashlib.sha256(wire).hexdigest()
            and row['message_identity']['source_stamp_ns'] == 2_210_000_000
            and row['timing']['omitted'] == 0
            for row in worker._oracle_dispatch_records)
        assert all(any(leaf['kind'] == 'queue' for leaf in row['timing']['records'])
            for row in worker._oracle_dispatch_records)
    finally:
        queued.close(deadline_ns=time.monotonic_ns()+2_000_000_000)


def test_cleanup_stops_new_oracle_delivery_before_inhibit():
    """Dữ liệu oracle xếp hàng sau điểm đóng không chạy trong lúc đợi ACK."""
    import asyncio
    from nav_msgs.msg import Odometry
    from rclpy.serialization import serialize_message

    async def exercise():
        io = TrainingWorkerIO.__new__(TrainingWorkerIO)
        io.now = time.monotonic_ns
        io.ros_now = lambda: 2_210_000_000
        io._event_sink_owner = None
        io._last_dds_publication_sequences = {}
        io._r07c_restart_started_ns = None
        io.fault_hooks = set()
        io.descriptor = {}
        io._pending_future_receipts = []
        io._pending_future_receipts_lock = threading.Lock()
        io._pending_future_ground_truth = []
        io._pending_future_ground_truth_lock = threading.Lock()
        io._ground_truth_max_age_ns = 200_000_000
        io.emit = lambda *args: None
        delivered, acknowledged, wakes = [], [], []
        msg = Odometry()
        msg.header.stamp.sec, msg.header.stamp.nanosec = 2, 210_000_000
        wire = serialize_message(msg)
        callback = io.observed_callback(Odometry, '/mecanum/internal/ground_truth/odom',
            lambda value, received_steady_ns=None: delivered.append(value))
        class Control:
            owned_calls = []
            async def inhibit(self, *, deadline_ns):
                now = time.time_ns()
                callback(wire, {'publication_sequence_number':1,
                    'source_timestamp':now-1_000_000, 'received_timestamp':now-1_000_000})
                await asyncio.sleep(0)
                acknowledged.append(True)
            def cancel_pending_calls(self): pass
        class Gate:
            def set_policy_hold(self, value): pass
            def set_stream_enabled(self, value): pass
        class Ingress:
            def inhibit(self): pass
            def pause_admission_publication(self): pass
        io.safety = NS(local_training=Gate())
        io.ingress = Ingress()
        io.oracle_executor_stop = threading.Event()
        io.oracle_executor = NS(wake=lambda: wakes.append(True))
        io.subscriptions = []
        io.pump_task = None
        io.calls = []
        io.control = Control()
        io._r07b_cleanup_control = None
        io.close_context = lambda: []
        io._stop_worker_executor_thread = lambda **kwargs: True
        assert await io.stop(deadline_ns=io.now()+1_000_000_000)
        assert delivered == []
        assert acknowledged == [True] and wakes == [True]
        assert io.oracle_executor_stop.is_set()

    asyncio.run(exercise())


def test_oracle_inflight_failure_during_cleanup_is_retained(monkeypatch):
    from rclpy.executors import ShutdownException

    for error, retained in ((ValueError('in-flight gap'), True), (ShutdownException(), False)):
        worker = object.__new__(TrainingWorkerIO)
        worker.oracle_executor_stop = threading.Event()
        worker.oracle_executor_error = None
        worker.oracle_executor = object()
        worker._oracle_cleanup_started = True
        def spin(executor, stop, *, before_wait, max_nonempty_batches_per_yield):
            assert max_nonempty_batches_per_yield == 2
            assert callable(before_wait)
            stop.set()
            raise error
        monkeypatch.setattr(runner_module, 'spin_worker_executor_until_stopped', spin)
        worker._spin_oracle_executor()
        if retained:
            assert worker.oracle_executor_error is error
        else:
            assert worker.oracle_executor_error is None


def test_worker_pump_yields_after_each_deferred_oracle_pair():
    """Pair đầu đánh thức validator trước khi pump xử lý pair kế."""
    import asyncio
    from collections import deque

    async def exercise():
        delivered = []
        pair_ready = asyncio.Event()
        worker = TrainingWorkerIO.__new__(TrainingWorkerIO)
        worker.stop_requested = False
        worker.pump_error = None
        worker.safety_executor_error = None
        worker.worker_executor_error = None
        worker._event_sink_owner = None
        worker._pending_future_ground_truth_lock = threading.Lock()
        worker._ground_truth_max_age_ns = 200_000_000
        worker.fault_hooks = set()
        worker.now = lambda: 100_000_000
        worker.ros_now = lambda: 1_000_000_000
        worker.emit = lambda *args: None
        worker._deliver_future_receipts_after_clock = lambda: None
        worker._deliver_r04d_ingress_lifecycle_if_due = lambda: None
        worker.pause = asyncio.sleep
        def process(message, raw, received_ns):
            delivered.append((message, raw, received_ns))
            if message == 'first':
                pair_ready.set()
            else:
                worker.stop_requested = True
        worker._pending_future_ground_truth = deque([
            (100, 1, process, 'first', b'first'),
            (200, 2, process, 'second', b'second')])
        async def validator():
            await pair_ready.wait()
            return list(delivered)
        waiting = asyncio.create_task(validator())
        await asyncio.sleep(0)
        pump = asyncio.create_task(worker._pump())
        observed = await asyncio.wait_for(waiting, 1.0)
        await asyncio.wait_for(pump, 1.0)
        assert observed == [('first', b'first', 1)]
        assert delivered == [('first', b'first', 1), ('second', b'second', 2)]
        assert worker.pump_error is None
    asyncio.run(exercise())


def test_failed_reset_validation_correlates_only_unique_exact_source_rows():
    from collections import deque
    io = object.__new__(TrainingWorkerIO)
    events = []
    io.emit = lambda event, facts: events.append((event, facts))
    io._reset_wake_trace_state = {'lock':threading.Lock(), 'validator_remaining':0}
    backend = {'topic':'/mecanum/local_training/backend_state', 'source_stamp_ns':510,
        'physics_iteration':51, 'status_sequence':72, 'dds_receive_steady_ns':100,
        'callback_steady_ns':140, 'wire_sha256':'a'*64, 'source_timestamp_system_ns':1234}
    oracle = {'topic':'/mecanum/internal/ground_truth/odom', 'source_stamp_ns':510,
        'physics_iteration':None, 'dds_receive_steady_ns':101,
        'callback_steady_ns':150, 'wire_sha256':'b'*64, 'source_timestamp_system_ns':1235}
    io._physics_source_ingress_recent = deque([backend, oracle], maxlen=64)
    sample = NS(iteration=51, stamp_ns=510, receive_steady_ns=100, oracle_receive_steady_ns=101)
    io._trace_reset_validation(sample, 160, 170, True)
    assert events == []
    io._trace_reset_validation(sample, 160, 170, False)
    name, facts = events.pop()
    assert name == 'RESET_VALIDATION_FAILED_SOURCE_MATCH'
    assert facts['snapshot_status'] == 'OK'
    assert facts['matches']['backend'] == {'count':1, 'status':'EXACT', 'row':backend}
    assert facts['matches']['oracle'] == {'count':1, 'status':'EXACT', 'row':oracle}
    io._physics_source_ingress_recent.append(dict(backend))
    io._physics_source_ingress_recent.remove(oracle)
    io._trace_reset_validation(sample, 180, 190, False)
    facts = events[-1][1]
    assert facts['matches']['backend'] == {'count':2, 'status':'UNKNOWN', 'row':None}
    assert facts['matches']['oracle'] == {'count':0, 'status':'UNKNOWN', 'row':None}


def test_reset_validation_success_never_reads_source_snapshot():
    class NoRead:
        def __iter__(self):
            raise AssertionError('success path must not inspect source deque')
    io = object.__new__(TrainingWorkerIO)
    io.emit = lambda *args: None
    io._reset_wake_trace_state = {'lock':threading.Lock(), 'validator_remaining':1}
    io._physics_source_ingress_recent = NoRead()
    io._trace_reset_validation(NS(iteration=1, stamp_ns=2), 3, 4, True)
    events = []
    io.emit = lambda name, facts: events.append((name, facts))
    io._trace_reset_validation(NS(iteration=1, stamp_ns=2), 3, 4, False)
    assert events[-1][1]['snapshot_status'] == 'UNKNOWN'


def test_oracle_executor_drains_deferred_when_main_loop_busy():
    """Oracle executor tiến FIFO dù asyncio pump không được chạy."""
    from collections import deque
    from rclpy.executors import TimeoutException

    worker = TrainingWorkerIO.__new__(TrainingWorkerIO)
    worker.oracle_executor_stop = threading.Event()
    worker.oracle_executor_error = None
    worker._oracle_deferred_owner_enabled = True
    worker._pending_future_ground_truth_lock = threading.Lock()
    worker._ground_truth_max_age_ns = 200_000_000
    worker.fault_hooks = set()
    worker.now = lambda: 100_000_000
    worker.ros_now = lambda: 1_000_000_000
    worker.emit = lambda *args: None
    delivered = []
    done = threading.Event()
    def process(message, raw, received_ns):
        delivered.append((message, raw, received_ns, threading.get_native_id()))
        if len(delivered) == 2:
            worker.oracle_executor_stop.set()
            done.set()
    worker._pending_future_ground_truth = deque([
        (100, 1, process, 'first', b'first'),
        (200, 2, process, 'second', b'second')])
    class Executor:
        def wait_for_ready_callbacks(self, **kwargs):
            worker.oracle_executor_stop.wait(0.002)
            raise TimeoutException()
    worker.oracle_executor = Executor()
    thread = threading.Thread(target=worker._spin_oracle_executor, daemon=True)
    thread.start()
    try:
        assert done.wait(0.2), 'deferred FIFO không tiến khi main pump bận'
    finally:
        worker.oracle_executor_stop.set()
        thread.join(1.0)
    assert not thread.is_alive() and worker.oracle_executor_error is None
    assert [(v[0],v[1],v[2]) for v in delivered] == [
        ('first', b'first', 1), ('second', b'second', 2)]
    assert all(v[3] == thread.native_id for v in delivered)


def test_oracle_owner_disabled_keeps_deferred_until_pump_and_r07b_quarantines():
    """Trước pin và với hook rollback, executor không lấy quyền FIFO."""
    from collections import deque
    from rclpy.executors import TimeoutException

    worker = TrainingWorkerIO.__new__(TrainingWorkerIO)
    worker.oracle_executor_stop = threading.Event()
    worker.oracle_executor_error = None
    worker._oracle_deferred_owner_enabled = False
    worker._pending_future_ground_truth_lock = threading.Lock()
    worker._ground_truth_max_age_ns = 200_000_000
    worker.fault_hooks = {'time_only_rollback_after_contact_proof'}
    worker._r07b_rollback_observed = {'observed_steady_ns': 90}
    worker._r07b_rollback_pending_before_ns = 50
    worker.now = lambda: 100
    worker.ros_now = lambda: 1000
    events = []
    worker.emit = lambda name, facts: events.append(name)
    delivered = []
    worker._pending_future_ground_truth = deque([
        (10, 1, lambda *args: delivered.append(args), 'first', b'first')])

    class Executor:
        def wait_for_ready_callbacks(self, **kwargs):
            worker.oracle_executor_stop.set()
            raise TimeoutException()

    worker.oracle_executor = Executor()
    worker._spin_oracle_executor()
    assert not delivered and len(worker._pending_future_ground_truth) == 1
    worker._deliver_future_ground_truth_after_clock()
    assert not delivered and not worker._pending_future_ground_truth
    assert events == ['B23_R07B_DEFERRED_ORACLE_QUARANTINED_ON_ROLLBACK']


def test_oracle_owner_retains_expiry_as_executor_error_and_stops_at_cleanup():
    from collections import deque

    worker = TrainingWorkerIO.__new__(TrainingWorkerIO)
    worker.oracle_executor_stop = threading.Event()
    worker.oracle_executor_error = None
    worker._oracle_deferred_owner_enabled = True
    worker._pending_future_ground_truth_lock = threading.Lock()
    worker._ground_truth_max_age_ns = 200
    worker.fault_hooks = set()
    worker.now = lambda: 301
    worker.ros_now = lambda: 1000
    events = []
    worker.emit = lambda name, facts: events.append(name)
    delivered = []
    worker._pending_future_ground_truth = deque([
        (10, 100, lambda *args: delivered.append(args), 'first', b'first')])
    worker.oracle_executor = NS(wait_for_ready_callbacks=lambda **kw: None)
    worker._spin_oracle_executor()
    assert isinstance(worker.oracle_executor_error, TimeoutError)
    assert events == ['ORACLE_CLOCK_CATCHUP_EXPIRED']
    assert not delivered and len(worker._pending_future_ground_truth) == 1
    worker._oracle_cleanup_started = True
    worker._deliver_future_ground_truth_after_clock()
    assert not delivered and len(worker._pending_future_ground_truth) == 1


def test_oracle_executor_catches_up_eligible_fifo_while_dds_is_ready():
    """Đầu vào dồn không giữ FIFO đủ điều kiện mãi ở cùng độ sâu."""
    from collections import deque
    from rclpy.executors import TimeoutException

    worker = TrainingWorkerIO.__new__(TrainingWorkerIO)
    worker.oracle_executor_stop = threading.Event()
    worker.oracle_executor_error = None
    worker._oracle_deferred_owner_enabled = True
    worker._pending_future_ground_truth_lock = threading.Lock()
    worker._ground_truth_max_age_ns = 200_000_000
    worker.fault_hooks = set()
    worker.now = lambda: 100_000_000
    worker.ros_now = lambda: 1_000_000_000
    worker.emit = lambda *args: None
    delivered = []
    def process(message, raw, received_ns):
        delivered.append((message, received_ns))
    worker._pending_future_ground_truth = deque([
        (100, 1, process, 'first', b'first'),
        (200, 2, process, 'second', b'second')])
    depths = []
    class Handler:
        def __init__(self, number):
            self.number = number
        def __call__(self):
            name = 'new' + str(self.number)
            received = self.number + 2
            raw = name.encode()
            deferred = runner_module.enqueue_ros_clock_catchup(
                worker._pending_future_ground_truth,
                worker._pending_future_ground_truth_lock,
                source_stamp_ns=300 + self.number, ros_now_ns=worker.ros_now(),
                received_steady_ns=received, now_steady_ns=worker.now(),
                process=process, message=name, wire=raw)
            if deferred is None:
                process(name, raw, received)
            depths.append(len(worker._pending_future_ground_truth))
        def exception(self): return None
        def result(self): return None
    class Executor:
        count = 0
        def wait_for_ready_callbacks(self, **kwargs):
            if self.count == 3:
                worker.oracle_executor_stop.set()
                raise TimeoutException()
            self.count += 1
            return Handler(self.count), NS(topic_name='oracle'), NS(get_name=lambda: 'oracle')
    worker.oracle_executor = Executor()
    worker._spin_oracle_executor()
    assert worker.oracle_executor_error is None
    assert not worker._pending_future_ground_truth
    assert delivered == [('first', 1), ('second', 2), ('new1', 3),
                         ('new2', 4), ('new3', 5)]
    assert depths[-1] == 0


def test_oracle_executor_yields_after_two_nonempty_batches_and_when_idle(monkeypatch):
    """Giới hạn hai batch; idle luôn nhường ngay."""
    stop = threading.Event()
    counts = iter([1, 1, 0])
    callbacks = []
    yields = []
    def fake_batch(executor, **kwargs):
        n = next(counts)
        callbacks.append(n)
        if len(callbacks) == 3:
            stop.set()
        return n
    monkeypatch.setattr(runner_module, 'spin_ready_callback_batch', fake_batch)
    spin_worker_executor_until_stopped(
        NS(wait_for_ready_callbacks=lambda **kw: None), stop,
        yield_fn=lambda seconds: yields.append((len(callbacks), seconds)),
        max_nonempty_batches_per_yield=2)
    assert yields == [(2, 0), (3, 0)]


@pytest.mark.parametrize('replacement', [False, True])
@pytest.mark.parametrize('reply', [True, False])
def test_cleanup_does_not_restart_failed_training_pump_for_control_ack(replacement, reply):
    """ACK giả nhưng session/control production thật; giữ lỗi oracle gốc."""
    import asyncio
    import concurrent.futures
    from mecanum_nav_rl_interfaces.srv import LocalTrainingBackendControl as Control
    from mecanum_nav_rl.runtime_simulation.local_training_ports import LocalTrainingBackendControlPort
    from mecanum_nav_rl.runtime_simulation.local_training_coordinator import BackendSessionIdentity, BackendControlSession

    async def exercise():
        timers = []
        requests = []
        class Client:
            def call_async(self, request):
                requests.append(request)
                future = concurrent.futures.Future()
                if reply:
                    answer = Control.Response()
                    answer.schema_version = answer.RESPONSE_SCHEMA_VERSION
                    answer.backend_instance_id = request.expected_backend_instance_id
                    answer.request_sequence = request.request_sequence
                    answer.result = answer.RESULT_APPLIED
                    answer.reason_code = answer.REASON_NONE
                    answer.binding_revision = request.expected_binding_revision + 1
                    answer.applied_binding_revision = answer.binding_revision
                    answer.applied_physics_iteration = 100
                    answer.applied_sim_stamp.sec = 1
                    timer = threading.Timer(0.01, future.set_result, args=(answer,))
                    timers.append(timer)
                    timer.start()
                return future
        class Gate:
            def set_policy_hold(self, value): pass
            def set_stream_enabled(self, value): pass
        class Ingress:
            def inhibit(self): pass
            def pause_admission_publication(self): pass
        events = []
        def session(backend):
            return BackendControlSession(LocalTrainingBackendControlPort(Client()),
                BackendSessionIdentity('session', 'a'*64, 'b'*64, 7, backend),
                emit=lambda name, facts: events.append((name, facts)))
        io = TrainingWorkerIO.__new__(TrainingWorkerIO)
        io.now = time.monotonic_ns
        io.pause = asyncio.sleep
        io.emit = lambda name, facts: events.append((name, facts))
        io.safety = NS(local_training=Gate())
        io.ingress = Ingress()
        io.subscriptions = []
        io.calls = []
        io.control = session(8)
        io._r07b_cleanup_control = session(9) if replacement else None
        io.stop_requested = False
        io.pump_error = None
        io.safety_executor_error = None
        io.worker_executor_error = None
        io.oracle_executor_error = ValueError('exact oracle join gap')
        io._stop_worker_executor_thread = lambda **kwargs: True
        restarts = []
        io.executor = object()
        io._restart_worker_executor_thread = lambda: restarts.append(True) or True
        io.close_context = lambda: []
        io.pump_task = asyncio.create_task(io._pump())
        try:
            await io.pump_task
        except RuntimeError:
            pass
        assert io.pump_task.done()
        result = await io.stop(deadline_ns=io.now() + (1_000_000_000 if reply else 80_000_000))
        for timer in timers:
            timer.join()
        assert not result
        assert restarts == [True]  # Executor rclpy của replacement vẫn được phục hồi.
        assert any('original_pump_error:' in e and 'oracle executor failed' in e for e in io.cleanup_errors)
        assert not any('pump_join:' in e for e in io.cleanup_errors)
        assert any('oracle_executor_error:' in e and 'exact oracle join gap' in e for e in io.cleanup_errors)
        assert requests and requests[0].operation == Control.Request.OP_INHIBIT
        assert requests[0].expected_backend_instance_id == (9 if replacement else 8)
        if reply:
            assert any(name == 'ACK_OBSERVED' for name, _ in events)
            assert not any('inhibit:' in e for e in io.cleanup_errors)
        else:
            assert any('inhibit:' in e for e in io.cleanup_errors)
            assert not any(name == 'ACK_OBSERVED' for name, _ in events)
        cleanup = next(facts for name, facts in events if name == 'WORKER_CLEANUP')
        assert cleanup['pump_joined'] is True
        assert cleanup['owned_calls_pending'] == 0 and cleanup['rpc_pending'] == 0
    asyncio.run(exercise())


def test_clock_catchup_probe_is_scoped_to_r01a_and_exclusive():
    from mecanum_nav_rl.runtime_simulation.b23_runner import clock_catchup_probe_enabled
    assert not clock_catchup_probe_enabled({'case':'R01b'})
    assert clock_catchup_probe_enabled({'case':'R01a', 'clock_catchup_probe':True})
    with pytest.raises(ValueError):
        clock_catchup_probe_enabled({'case':'R01b', 'clock_catchup_probe':True})
    with pytest.raises(ValueError):
        clock_catchup_probe_enabled({'case':'R01a', 'clock_catchup_probe':True,
            'oracle_lock_attribution':True})
    with pytest.raises(ValueError):
        clock_catchup_probe_enabled({'case':'R01a', 'clock_catchup_probe':'true'})


def test_clock_catchup_probe_real_jazzy_timesource_preserves_subscription():
    import rclpy
    from rclpy.context import Context
    from rclpy.node import Node
    from rclpy.parameter import Parameter
    from rclpy.executors import SingleThreadedExecutor
    from rosgraph_msgs.msg import Clock
    from mecanum_nav_rl.runtime_simulation.b23_runner import BoundedClockCatchupProbe, install_clock_catchup_probe

    context = Context()
    rclpy.init(context=context)
    node = None
    executor = None
    try:
        node = Node('b23_clock_probe_offline', context=context,
            parameter_overrides=[Parameter('use_sim_time', value=True)])
        executor = SingleThreadedExecutor(context=context)
        sub = node._time_source._clock_sub
        original_group, original_qos, original_handle = sub.callback_group, sub.qos_profile, sub.handle
        probe = BoundedClockCatchupProbe()
        assert install_clock_catchup_probe(node, executor, probe) is sub
        assert sub.callback_group is original_group and sub.qos_profile is original_qos and sub.handle is original_handle
        from rclpy.subscription import Subscription
        from rclpy.clock import JumpThreshold
        from rclpy.duration import Duration
        assert sub._callback_type == Subscription.CallbackType.WithMessageInfo
        jumps = []
        jump_handle = node.get_clock().create_jump_callback(
            JumpThreshold(min_forward=None, min_backward=Duration(nanoseconds=-1),
                on_clock_change=False), post_callback=lambda jump: jumps.append(jump.delta.nanoseconds))
        probe.open()
        message = Clock()
        message.clock.sec, message.clock.nanosec = 2, 500_000_000
        sub.callback(message, {'source_timestamp':12, 'received_timestamp':15})
        assert node.get_clock().now().nanoseconds == 2_500_000_000
        assert len(probe.clock_rows) == 1
        row = probe.clock_rows[0]
        assert row['stamp_ns'] == 2_500_000_000 and row['received_system_ns'] == 15
        assert row['clock_before_ns'] <= row['clock_after_ns'] <= row['override_completed_ns']
        assert row['callback_succeeded'] is True
        message.clock.sec = 1
        sub.callback(message, {'source_timestamp':13, 'received_timestamp':16})
        assert jumps and jumps[-1] == -1_000_000_000
        assert node.get_clock().now().nanoseconds == 1_500_000_000
        probe.close()
        sub.callback(message, {'source_timestamp':12, 'received_timestamp':15})
        assert len(probe.clock_rows) == 2
        jump_handle.unregister()
    finally:
        if executor is not None:
            executor.shutdown(timeout_sec=1.0)
        if node is not None:
            node.destroy_node()
        rclpy.shutdown(context=context)


def test_clock_catchup_probe_bound_and_preserves_callback_exception():
    from mecanum_nav_rl.runtime_simulation.b23_runner import BoundedClockCatchupProbe, install_clock_catchup_probe
    from rosgraph_msgs.msg import Clock
    class Source:
        def clock_callback(self, message):
            raise ValueError('original clock failure')
    source = Source()
    sub = NS(topic_name='/clock', callback=source.clock_callback)
    source._clock_sub = sub
    probe = BoundedClockCatchupProbe()
    install_clock_catchup_probe(NS(_time_source=source), NS(), probe)
    probe.open()
    with pytest.raises(ValueError, match='original clock failure'):
        sub.callback(Clock(), {'source_timestamp':0, 'received_timestamp':0})
    assert len(probe.clock_rows) == 1 and probe.clock_rows[0]['callback_succeeded'] is False
    for i in range(520):
        probe.append('deferred', {'n':i})
    assert len(probe.deferred_rows) == 512 and probe.dropped['deferred'] == 8


def test_clock_catchup_probe_records_deferred_failure_without_masking():
    from collections import deque
    from mecanum_nav_rl.runtime_simulation.b23_runner import BoundedClockCatchupProbe
    worker = TrainingWorkerIO.__new__(TrainingWorkerIO)
    worker._pending_future_ground_truth_lock = threading.Lock()
    worker._ground_truth_max_age_ns = 200_000_000
    worker.fault_hooks = set()
    worker.now = lambda: 100_000_000
    worker.ros_now = lambda: 1_000_000_000
    worker.emit = lambda *args: None
    worker._clock_catchup_probe = BoundedClockCatchupProbe()
    worker._clock_catchup_probe.open()
    def fail(message, raw, received):
        raise ValueError('original deferred failure')
    worker._pending_future_ground_truth = deque([(100, 1, fail, 'x', b'x')])
    with pytest.raises(ValueError, match='original deferred failure'):
        worker._deliver_future_ground_truth_after_clock()
    row = worker._clock_catchup_probe.deferred_rows[0]
    assert row['source_stamp_ns'] == 100 and row['received_steady_ns'] == 1
    assert row['ros_now_ns'] == 1_000_000_000 and row['completed_ns'] >= row['started_ns']
    assert row['process_succeeded'] is False


def test_clock_probe_real_jazzy_executor_delivers_message_info():
    """DDS và TimeSource thật trong context/domain riêng, không dùng Gazebo."""
    import rclpy
    from rclpy.context import Context
    from rclpy.node import Node
    from rclpy.parameter import Parameter
    from rclpy.executors import SingleThreadedExecutor
    from rclpy.qos import QoSProfile, ReliabilityPolicy
    from rosgraph_msgs.msg import Clock
    from mecanum_nav_rl.runtime_simulation.b23_runner import BoundedClockCatchupProbe, install_clock_catchup_probe
    context = Context()
    rclpy.init(context=context, domain_id=193)
    subscriber = publisher_node = executor = None
    try:
        subscriber = Node('b23_clock_sub_offline', context=context,
            parameter_overrides=[Parameter('use_sim_time', value=True)])
        publisher_node = Node('b23_clock_pub_offline', context=context)
        publisher = publisher_node.create_publisher(Clock, '/clock',
            QoSProfile(depth=1, reliability=ReliabilityPolicy.BEST_EFFORT))
        executor = SingleThreadedExecutor(context=context)
        probe = BoundedClockCatchupProbe()
        sub = install_clock_catchup_probe(subscriber, executor, probe)
        executor.add_node(subscriber)
        probe.open()
        deadline = time.monotonic() + 2.0
        msg = Clock()
        msg.clock.sec, msg.clock.nanosec = 3, 250_000_000
        while not probe.clock_rows and time.monotonic() < deadline:
            publisher.publish(msg)
            executor.spin_once(timeout_sec=0.02)
        assert probe.clock_rows, 'isolated DDS clock callback was not delivered'
        row = probe.clock_rows[0]
        assert row['stamp_ns'] == 3_250_000_000 and row['callback_succeeded'] is True
        assert type(row['source_system_ns']) is int and type(row['received_system_ns']) is int
        assert subscriber.get_clock().now().nanoseconds == 3_250_000_000
        assert sub.callback_group is subscriber.default_callback_group
    finally:
        if executor is not None:
            executor.shutdown(timeout_sec=1.0)
        if subscriber is not None:
            subscriber.destroy_node()
        if publisher_node is not None:
            publisher_node.destroy_node()
        rclpy.shutdown(context=context)


def test_clock_probe_export_only_after_writer_threads_join(tmp_path):
    import asyncio
    from mecanum_nav_rl.runtime_simulation.b23_runner import BoundedClockCatchupProbe

    async def exercise(writer_alive):
        class Gate:
            def set_policy_hold(self, value): pass
            def set_stream_enabled(self, value): pass
        class Ingress:
            def inhibit(self): pass
            def pause_admission_publication(self): pass
        class Control:
            owned_calls = []
            async def inhibit(self, *, deadline_ns): await asyncio.sleep(0)
            def cancel_pending_calls(self): pass
        class Thread:
            def is_alive(self): return writer_alive
        io = TrainingWorkerIO.__new__(TrainingWorkerIO)
        io.safety = NS(local_training=Gate())
        io.ingress = Ingress()
        io.subscriptions = []
        io.pump_task = None
        io.calls = []
        io.control = Control()
        io._r07b_cleanup_control = None
        io.now = time.monotonic_ns
        io.close_context = lambda: []
        io._stop_worker_executor_thread = lambda **kwargs: True
        io.oracle_executor_thread = Thread()
        io.emit = lambda *args: None
        io.descriptor = {'run_id':'run', 'invocation_id':'inv', 'run_root':str(tmp_path)}
        io._clock_catchup_probe = BoundedClockCatchupProbe()
        io._clock_catchup_probe.open()
        ok = await io.stop(deadline_ns=io.now()+1_000_000_000)
        return ok, io.cleanup_errors
    ok, errors = asyncio.run(exercise(False))
    report = tmp_path/'clock-catchup-probe.json'
    assert ok and not errors and report.exists()
    data = json.loads(report.read_text())
    assert data['run_id'] == 'run' and data['window']['end_ns'] is not None
    report.unlink()
    ok, errors = asyncio.run(exercise(True))
    assert not ok and 'clock_catchup_probe_not_drained_after_unclean_join' in errors
    assert not report.exists()


def test_clock_probe_preserves_previous_executor_entity():
    from mecanum_nav_rl.runtime_simulation.b23_runner import BoundedClockCatchupProbe, spin_ready_callback_batch
    probe = BoundedClockCatchupProbe()
    probe.open()
    class Handler:
        def __call__(self): pass
        def exception(self): return None
        def result(self): return None
    class Executor:
        _b23_clock_probe = probe
        def wait_for_ready_callbacks(self, **kwargs):
            return Handler(), NS(topic_name='/mecanum/safety_state'), NS(get_name=lambda: 'worker')
    assert spin_ready_callback_batch(Executor(), max_callbacks=1) == 1
    assert probe.previous_entity['topic'] == '/mecanum/safety_state'
    assert probe.previous_entity['node'] == 'worker'
    assert probe.previous_entity['completed_ns'] >= probe.previous_entity['started_ns']


def test_clock_probe_deferred_fifo_keeps_original_receive_and_expiry():
    from collections import deque
    from mecanum_nav_rl.runtime_simulation.b23_runner import BoundedClockCatchupProbe
    worker = TrainingWorkerIO.__new__(TrainingWorkerIO)
    worker._pending_future_ground_truth_lock = threading.Lock()
    worker._ground_truth_max_age_ns = 200
    worker.fault_hooks = set()
    worker.now = lambda: 100
    worker.ros_now = lambda: 1000
    worker.emit = lambda *args: None
    worker._clock_catchup_probe = BoundedClockCatchupProbe()
    worker._clock_catchup_probe.open()
    delivered = []
    def receive(message, raw, steady_ns):
        delivered.append((message, raw, steady_ns))
    worker._pending_future_ground_truth = deque([
        (10, 1, receive, 'a', b'a'), (20, 2, receive, 'b', b'b')])
    worker._deliver_future_ground_truth_after_clock()
    worker._deliver_future_ground_truth_after_clock()
    assert delivered == [('a', b'a', 1), ('b', b'b', 2)]
    assert [(r['source_stamp_ns'], r['received_steady_ns'], r['process_succeeded'])
        for r in worker._clock_catchup_probe.deferred_rows] == [(10, 1, True), (20, 2, True)]
    worker.now = lambda: 300
    worker._pending_future_ground_truth.append((30, 3, receive, 'c', b'c'))
    with pytest.raises(TimeoutError, match='original receive freshness age'):
        worker._deliver_future_ground_truth_after_clock()
    assert delivered == [('a', b'a', 1), ('b', b'b', 2)]
    assert len(worker._clock_catchup_probe.deferred_rows) == 2


def test_reset_join_profile_does_not_wait_for_emit_lock(tmp_path):
    sink = QueuedRunEvidence(RunEvidence(tmp_path, 'worker', run_id='offline', invocation_id='offline'))
    worker = object.__new__(TrainingWorkerIO)
    worker._emit_lock = threading.RLock()
    worker._event_sink_owner = sink
    worker._event_sink = sink.record
    worker.emit = worker._emit
    worker.events = []
    worker.now = time.monotonic_ns
    worker.deadline_ns = time.monotonic_ns() + 5_000_000_000
    worker.check = lambda **_kwargs: None
    pair = NS(iteration=57)
    completed = threading.Event()
    results = []
    errors = []

    def run():
        try:
            results.append(asyncio.run(worker.until(lambda: pair, deadline_ns=worker.deadline_ns,
                phase='fresh reset physics pair')))
        except BaseException as error:
            errors.append(error)
        finally:
            completed.set()

    thread = threading.Thread(target=run)
    try:
        with worker._emit_lock:
            thread.start()
            returned_while_locked = completed.wait(.3)
    finally:
        thread.join(2.)
        sink.close(deadline_ns=time.monotonic_ns() + 2_000_000_000)
    assert returned_while_locked, 'join profile delayed the selected physics pair'
    assert not errors and results == [pair] and worker.events == []
    rows = [json.loads(line) for line in (tmp_path/'worker-events.jsonl').open()]
    profile = next(row['facts'] for row in rows if row['event'] == 'RESET_PHYSICS_JOIN_PROFILE')
    assert profile['iteration'] == 57 and profile['polls'] == 1
    assert profile['started_ns'] <= profile['completed_ns']


def test_reset_join_profile_preserves_queue_failure(tmp_path):
    sink = QueuedRunEvidence(RunEvidence(tmp_path, 'worker', run_id='offline', invocation_id='offline'))
    worker = object.__new__(TrainingWorkerIO)
    worker._emit_lock = threading.RLock()
    worker._event_sink_owner = sink
    worker._event_sink = sink.record
    worker.emit = worker._emit
    worker.now = time.monotonic_ns
    worker.deadline_ns = time.monotonic_ns() + 5_000_000_000
    worker.check = lambda **_kwargs: None
    sink._error = RuntimeError('synthetic writer failure')
    try:
        with pytest.raises(RuntimeError, match='queued worker evidence writer failed'):
            asyncio.run(worker.until(lambda: NS(iteration=57), deadline_ns=worker.deadline_ns,
                phase='fresh reset physics pair'))
    finally:
        with pytest.raises(RuntimeError, match='queued worker evidence writer failed'):
            sink.close(deadline_ns=time.monotonic_ns() + 2_000_000_000)


def test_reset_join_profile_queue_capacity_fails_closed():
    started = threading.Event()
    release = threading.Event()

    def write(*_args, **_kwargs):
        started.set()
        assert release.wait(2.)

    sink = QueuedRunEvidence(NS(record=write), capacity=1)
    worker = object.__new__(TrainingWorkerIO)
    worker._emit_lock = threading.RLock()
    worker._event_sink_owner = sink
    worker._event_sink = sink.record
    worker.emit = worker._emit
    worker.now = time.monotonic_ns
    worker.deadline_ns = time.monotonic_ns() + 5_000_000_000
    worker.check = lambda **_kwargs: None
    try:
        sink.record('first', {})
        assert started.wait(1.)
        sink.record('second', {})
        with pytest.raises(RuntimeError, match='capacity exceeded'):
            asyncio.run(worker.until(lambda: NS(iteration=57), deadline_ns=worker.deadline_ns,
                phase='fresh reset physics pair'))
        assert sink.error is not None
    finally:
        release.set()
        with pytest.raises(RuntimeError, match='queued worker evidence writer failed'):
            sink.close(deadline_ns=time.monotonic_ns() + 2_000_000_000)


@pytest.mark.parametrize('topic', ['oracle', 'backend'])
def test_delayed_ingress_dispatch_does_not_capture_python_stacks(monkeypatch, topic):
    from collections import deque
    from nav_msgs.msg import Odometry
    from mecanum_nav_rl_interfaces.msg import SimulationContactState
    from rclpy.serialization import serialize_message
    import hashlib

    value, _clock = worker()
    value._r07c_restart_started_ns = None
    value.ingress = NS(r08_selected_application_sequence=9, _oracles={}, _states={})
    value._pending_future_ground_truth = deque()
    value._pending_future_ground_truth_lock = threading.Lock()
    events, delivered = [], []
    value.emit = lambda name, facts: events.append((name, facts))
    monkeypatch.setattr(runner_module.time, 'time_ns', lambda: 1_200_000_000)
    monkeypatch.setattr(runner_module, 'worker_thread_identity_snapshot',
        lambda **_kwargs: pytest.fail('stack snapshot blocked ingress dispatch'))
    if topic == 'oracle':
        message = Odometry()
        message.header.frame_id = 'world'
        message.child_frame_id = 'base_link'
        message.pose.pose.orientation.w = 1.0
        name = '/mecanum/internal/ground_truth/odom'
        message_type = Odometry
    else:
        message = SimulationContactState()
        message.applied_receipt_valid = True
        message.applied_final_publisher_instance_id = 123
        message.applied_final_publish_sequence = 9
        message.applied_physics_iteration = 42
        message.status_sequence = 77
        name = '/mecanum/local_training/backend_state'
        message_type = SimulationContactState
    wire = serialize_message(message)
    def consume(msg, **kwargs):
        delivered.append((msg, kwargs))
        return 'consumed'
    receive = value.observed_callback(message_type, name, consume)
    assert receive(wire, {'source_timestamp':1_039_000_000,
        'received_timestamp':1_040_000_000, 'publication_sequence_number':17}) == 'consumed'
    assert len(delivered) == 1
    assert delivered[0][1]['received_steady_ns'] == value.now() - 160_000_000
    assert not any(name.endswith('CALLBACK_DELAY_THREAD_SNAPSHOT') for name, _ in events)
    if topic == 'oracle':
        row = next(facts for event, facts in events if event == 'INGRESS_WIRE_RECEIVED')
        assert row['wire_sha256'] == hashlib.sha256(wire).hexdigest()
        assert row['message_info']['publication_sequence_number'] == 17
    else:
        row = next(facts for event, facts in events if event == 'B23_EXACT_INGRESS_CALLBACK')
        assert row['physics_iteration'] == 42 and row['status_sequence'] == 77
        assert row['publication_sequence_number'] == 17


def test_reset_measurement_evidence_does_not_wait_for_emit_lock(tmp_path):
    sink = QueuedRunEvidence(RunEvidence(tmp_path, 'worker', run_id='offline', invocation_id='offline'))
    io = object.__new__(TrainingWorkerIO)
    io._emit_lock = threading.RLock()
    io._event_sink_owner = sink
    io._event_sink = sink.record
    io.events = []
    completed = threading.Event()
    errors = []
    facts = {'iteration':60, 'stamp_ns':600_000_000, 'steady_ns':123456}
    def produce():
        try:
            io._emit('RESET_MEASUREMENT', facts)
        except BaseException as error:
            errors.append(error)
        finally:
            completed.set()
    thread = threading.Thread(target=produce)
    try:
        with io._emit_lock:
            thread.start()
            returned_while_locked = completed.wait(.3)
    finally:
        thread.join(2.)
        sink.close(deadline_ns=time.monotonic_ns() + 2_000_000_000)
    assert returned_while_locked, 'measurement evidence delayed reset on unrelated emit lock'
    assert not errors and io.events == []
    rows = [json.loads(line) for line in (tmp_path/'worker-events.jsonl').open()]
    assert [(row['event'], row['facts']) for row in rows] == [('RESET_MEASUREMENT', facts)]


@pytest.mark.parametrize('event', ['RESET_MEASUREMENT', 'B23_EXACT_INGRESS_CALLBACK',
    'RESET_PHYSICS_SNAPSHOT_LOCK_WAIT', 'INGRESS_LOCK_TIMING',
    'ORACLE_INGRESS_LOCK_WAIT', 'RESET_ORACLE_POST_LOCK_TIMING',
    'B23_INGRESS_CALLBACK_SLOW', 'B23_BACKEND_STATUS_EXECUTOR_SLOW_CYCLE',
    'RESET_MEASUREMENT_VALIDATION', 'B23_WORKER_PUMP_GAP', 'B23_WORKER_PAUSE_OVERRUN'])
def test_reset_measurement_evidence_preserves_queue_failure(tmp_path, event):
    sink = QueuedRunEvidence(RunEvidence(tmp_path, 'worker', run_id='offline', invocation_id='offline'))
    io = object.__new__(TrainingWorkerIO)
    io._emit_lock = threading.RLock()
    io._event_sink_owner = sink
    io._event_sink = sink.record
    io.events = []
    io.backend_status_executor_thread = threading.current_thread()
    sink._error = RuntimeError('synthetic writer failure')
    try:
        with pytest.raises(RuntimeError, match='queued worker evidence writer failed'):
            io._emit(event, {'iteration':60, 'topic':'/mecanum/local_training/backend_state'})
    finally:
        with pytest.raises(RuntimeError, match='queued worker evidence writer failed'):
            sink.close(deadline_ns=time.monotonic_ns() + 2_000_000_000)


@pytest.mark.parametrize('event', ['RESET_MEASUREMENT', 'B23_EXACT_INGRESS_CALLBACK',
    'RESET_PHYSICS_SNAPSHOT_LOCK_WAIT', 'INGRESS_LOCK_TIMING',
    'ORACLE_INGRESS_LOCK_WAIT', 'RESET_ORACLE_POST_LOCK_TIMING',
    'B23_INGRESS_CALLBACK_SLOW', 'B23_BACKEND_STATUS_EXECUTOR_SLOW_CYCLE',
    'RESET_MEASUREMENT_VALIDATION', 'B23_WORKER_PUMP_GAP', 'B23_WORKER_PAUSE_OVERRUN'])
def test_reset_measurement_evidence_queue_capacity_fails_closed(event):
    started, release = threading.Event(), threading.Event()
    def write(*_args, **_kwargs):
        started.set()
        assert release.wait(2.)
    sink = QueuedRunEvidence(NS(record=write), capacity=1)
    io = object.__new__(TrainingWorkerIO)
    io._emit_lock = threading.RLock()
    io._event_sink_owner = sink
    io._event_sink = sink.record
    io.events = []
    io.backend_status_executor_thread = threading.current_thread()
    try:
        sink.record('first', {})
        assert started.wait(1.)
        sink.record('second', {})
        with pytest.raises(RuntimeError, match='capacity exceeded'):
            io._emit(event, {'iteration':60, 'topic':'/mecanum/local_training/backend_state'})
        assert sink.error is not None
    finally:
        release.set()
        with pytest.raises(RuntimeError, match='queued worker evidence writer failed'):
            sink.close(deadline_ns=time.monotonic_ns() + 2_000_000_000)


@pytest.mark.parametrize('topic', ['receipt', 'backend'])
def test_exact_ingress_evidence_does_not_block_dispatch_on_emit_lock(tmp_path, monkeypatch, topic):
    from mecanum_nav_rl_interfaces.msg import FinalIssuedCommandReceipt, SimulationContactState
    from rclpy.serialization import serialize_message

    io, clock = worker()
    io._r07c_restart_started_ns = None
    io._emit_lock = threading.RLock()
    sink = QueuedRunEvidence(RunEvidence(tmp_path, 'worker', run_id='offline', invocation_id='offline'))
    io._event_sink_owner = sink
    io._event_sink = sink.record
    io.events = []
    io._accepted_policy_event_keys = set()
    io.ingress = NS(r08_selected_application_sequence=None, _oracles={}, _states={})
    # Tách event exact khi ngân sách chẩn đoán tuổi đã hết.
    io._ingress_delay_diagnostics = {'/mecanum/final_issued_command':4}
    monkeypatch.setattr(runner_module.time, 'time_ns', lambda: 1_200_000_000)
    at_exact, proceed, delivered, finished = (threading.Event() for _ in range(4))
    errors = []
    def emit(name, facts):
        if name == 'B23_EXACT_INGRESS_CALLBACK':
            at_exact.set()
            if not proceed.wait(2.):
                raise RuntimeError('test did not release exact callback')
        return io._emit(name, facts)
    io.emit = emit
    def dispatch(message, **kwargs):
        sink.record('TEST_DISPATCH', {'received':kwargs.get('received_ns',
            kwargs.get('received_steady_ns'))})
        delivered.set()
        return message
    if topic == 'receipt':
        msg = FinalIssuedCommandReceipt()
        msg.source = msg.SOURCE_SAFE_STOP
        msg.final_publisher_instance_id = 123
        msg.final_publish_sequence = 26
        msg.sequence = 26
        name = '/mecanum/final_issued_command'
        msg_type = FinalIssuedCommandReceipt
    else:
        msg = SimulationContactState()
        msg.applied_receipt_valid = True
        msg.applied_final_publisher_instance_id = 123
        msg.applied_final_publish_sequence = 26
        msg.applied_physics_iteration = 94
        msg.status_sequence = 77
        name = '/mecanum/local_training/backend_state'
        msg_type = SimulationContactState
    receive = io.observed_callback(msg_type, name, dispatch)
    def run():
        try:
            receive(serialize_message(msg), {'source_timestamp':1_039_000_000,
                'received_timestamp':1_040_000_000, 'publication_sequence_number':17})
        except BaseException as error:
            errors.append(error)
        finally:
            finished.set()
    thread = threading.Thread(target=run)
    try:
        thread.start()
        assert at_exact.wait(2.)
        with io._emit_lock:
            proceed.set()
            delivered_while_locked = delivered.wait(.3)
    finally:
        proceed.set()
        thread.join(2.)
        sink.close(deadline_ns=time.monotonic_ns() + 2_000_000_000)
    assert delivered_while_locked, 'exact ingress evidence delayed dispatch on unrelated emit lock'
    assert finished.is_set() and not errors
    rows = [json.loads(line) for line in (tmp_path/'worker-events.jsonl').open()]
    exact = next(i for i, row in enumerate(rows) if row['event'] == 'B23_EXACT_INGRESS_CALLBACK')
    dispatched = next(i for i, row in enumerate(rows) if row['event'] == 'TEST_DISPATCH')
    assert exact < dispatched
    facts = rows[exact]['facts']
    assert facts['publisher_instance_id'] == 123 and facts['final_publish_sequence'] == 26
    assert facts['publication_sequence_number'] == 17
    assert facts['dds_receive_steady_ns'] == clock.ns - 160_000_000


def test_snapshot_wait_evidence_does_not_wait_for_emit_lock(tmp_path):
    class ObservedLock:
        def __init__(self):
            self.raw = threading.Lock()
            self.failed_try = threading.Event()
        def acquire(self, blocking=True):
            result = self.raw.acquire(blocking=blocking)
            if not blocking and not result:
                self.failed_try.set()
            return result
        def release(self):
            self.raw.release()
    sink = QueuedRunEvidence(RunEvidence(tmp_path, 'worker', run_id='offline', invocation_id='offline'))
    io = object.__new__(TrainingWorkerIO)
    io._emit_lock = threading.RLock()
    io._event_sink_owner = sink
    io._event_sink = sink.record
    io.events = []
    lock = ObservedLock()
    ingress = NS(lock=lock, physics_pairs=[1, 2])
    completed = threading.Event()
    results, errors = [], []
    def snapshot():
        try:
            results.append(runner_module.reset_physics_pair_snapshot(ingress,
                now_ns=time.monotonic_ns, emit=io._emit, profile={'captured':True}))
        except BaseException as error:
            errors.append(error)
        finally:
            completed.set()
    thread = threading.Thread(target=snapshot)
    lock.acquire()
    released = False
    try:
        thread.start()
        assert lock.failed_try.wait(1.)
        with io._emit_lock:
            lock.release()
            released = True
            returned_while_locked = completed.wait(.3)
    finally:
        if not released:
            lock.release()
        thread.join(2.)
        sink.close(deadline_ns=time.monotonic_ns() + 2_000_000_000)
    assert returned_while_locked, 'snapshot diagnostic delayed retained pair on unrelated emit lock'
    assert results == [(1, 2)] and not errors and io.events == []
    rows = [json.loads(line) for line in (tmp_path/'worker-events.jsonl').open()]
    facts = next(row['facts'] for row in rows if row['event']=='RESET_PHYSICS_SNAPSHOT_LOCK_WAIT')
    assert facts['pair_count'] == 2 and facts['stack_capture_once'] is None
    assert facts['started_ns'] <= facts['acquired_ns']


def test_admission_lock_timing_evidence_does_not_wait_for_emit_lock(tmp_path, monkeypatch):
    from mecanum_nav_rl.runtime_simulation import local_training_ingress as ingress_module
    ticks = iter((100_000_000, 100_100_000, 106_100_000))
    monkeypatch.setattr(ingress_module, 'time', NS(monotonic_ns=lambda: next(ticks)))
    sink = QueuedRunEvidence(RunEvidence(tmp_path, 'worker', run_id='offline', invocation_id='offline'))
    io = object.__new__(TrainingWorkerIO)
    io._emit_lock = threading.RLock()
    io._event_sink_owner = sink
    io._event_sink = sink.record
    io.events = []
    ingress = object.__new__(ingress_module.LocalTrainingIngress)
    ingress.lock = threading.Lock()
    ingress.emit = io._emit
    finished = threading.Event()
    errors, updates = [], []
    identity = {'sample_sequence':17, 'source_stamp_ns':610_000_000}
    def run():
        try:
            with ingress._timed_ingress_lock('admission_publication', identity):
                updates.append('committed under ingress lock')
        except BaseException as error:
            errors.append(error)
        finally:
            finished.set()
    thread = threading.Thread(target=run)
    try:
        with io._emit_lock:
            thread.start()
            returned_while_locked = finished.wait(.3)
            ingress_lock_free = ingress.lock.acquire(blocking=False)
            if ingress_lock_free:
                ingress.lock.release()
    finally:
        thread.join(2.)
        sink.close(deadline_ns=time.monotonic_ns() + 2_000_000_000)
    assert returned_while_locked, 'ingress timing evidence delayed the producer'
    assert ingress_lock_free and not errors and updates == ['committed under ingress lock']
    rows = [json.loads(line) for line in (tmp_path/'worker-events.jsonl').open()]
    facts = next(row['facts'] for row in rows if row['event']=='INGRESS_LOCK_TIMING')
    assert facts['section']=='admission_publication' and facts['identity']==identity
    assert facts['lock_wait_ns']==100_000 and facts['lock_hold_ns']==6_000_000


def test_scan_split_production_clearance_identity_failures_and_cap(monkeypatch):
    from collections import OrderedDict
    from sensor_msgs.msg import LaserScan
    from rclpy.serialization import serialize_message
    from mecanum_nav_rl.runtime_simulation.local_training_ingress import ReceivedScan

    class WindowLock:
        def __init__(self):
            self.raw = threading.RLock()
            self.attempt = threading.Event()
            self._window = {'start_ns':time.monotonic_ns(),
                'deadline_ns':time.monotonic_ns()+10_000_000_000, 'end_ns':None}
        def __enter__(self): self.attempt.set(); self.raw.acquire(); return self
        def __exit__(self, *_args): self.raw.release()
    now = time.monotonic_ns()
    scan = LaserScan()
    scan.range_min, scan.range_max = .1, 12.
    scan.angle_min, scan.angle_increment = -2.35, .0094
    scan.ranges = [2.0] * 500
    saved = ReceivedScan(900_000_000, now, serialize_message(scan))
    io = object.__new__(TrainingWorkerIO)
    io._lock_attribution = True
    io._scan_split_records, io._scan_split_dropped = [], 0
    io.ingress = NS(lock=WindowLock(), scans=OrderedDict([(saved.stamp_ns, saved)]),
        lifecycle=NS(barrier_stamp=NS(sec=0,nanosec=0)), scan_reset_stamp_ns=0,
        profile={'scan_max_age_ms':250, 'robot_bounding_radius_m':.18})
    io.now, io.ros_now = lambda: now + 1_000_000, lambda: 1_000_000_000
    tf = NS(transform=NS(translation=NS(x=0.,y=0.,z=.14),rotation=NS(x=0.,y=0.,z=0.,w=1.)))
    io.safety = NS(_tf_buffer=NS(lookup_transform=lambda *_args:tf))
    io.asset = {'sensor':{'extrinsic_xyz_m':[0.,0.,.14]}}
    pair = NS(iteration=61, stamp_ns=610_000_000)
    actual = io._reset_scan_clearance(pair)
    assert actual == pytest.approx(1.82, abs=1e-6)
    record = io._scan_split_records[-1]
    assert (record['iteration'], record['stamp_ns']) == (61, 610_000_000)
    assert record['thread_native_id'] == threading.get_native_id()
    assert (record['scan_stamp_ns'], record['scan_received_steady_ns']) == (saved.stamp_ns, now)
    assert record['success'] and record['metadata_errors']==0
    marks = record['marks']
    names = ('clocks_started','clocks_completed','fresh_started','snapshot_started',
        'snapshot_lock_started','snapshot_lock_acquired','snapshot_copy_completed',
        'snapshot_lock_released','snapshot_completed','fresh_completed','deserialize_started','deserialize_completed',
        'tf_started','tf_lookup_completed','tf_validated','geometry_started','geometry_completed','clearance_finished')
    assert all(marks[a][0] <= marks[b][0] and marks[a][1] <= marks[b][1]
        for a,b in zip(names,names[1:]))
    io.now = lambda: now + 1_000_000_000
    with pytest.raises(RuntimeError, match='no fresh post-barrier scan'):
        io._reset_scan_clearance(pair)
    assert not io._scan_split_records[-1]['success']
    io.now = lambda: now + 1_000_000
    io.safety._tf_buffer.lookup_transform = lambda *_: (_ for _ in ()).throw(RuntimeError('TF missing'))
    with pytest.raises(RuntimeError, match='TF missing'):
        io._reset_scan_clearance(pair)
    assert not io._scan_split_records[-1]['success']
    assert 'tf_started' in io._scan_split_records[-1]['marks']
    assert 'tf_validated' not in io._scan_split_records[-1]['marks']
    io.safety._tf_buffer.lookup_transform = lambda *_:tf
    io._scan_split_records = [record] * 64
    assert io._reset_scan_clearance(pair) == pytest.approx(actual)
    assert len(io._scan_split_records)==64 and io._scan_split_dropped==1
    io._lock_attribution = False
    assert io._reset_scan_clearance(pair) == pytest.approx(actual)
    assert len(io._scan_split_records)==64 and io._scan_split_dropped==1
    io._lock_attribution = True
    io._scan_split_records = []
    io.ingress.lock.attempt.clear()
    io.ingress.lock.raw.acquire()
    results = []
    thread = threading.Thread(target=lambda: results.append(io._reset_scan_clearance(pair)))
    try:
        thread.start()
        assert io.ingress.lock.attempt.wait(1.)
    finally:
        io.ingress.lock.raw.release()
        thread.join(2.)
    assert results == [pytest.approx(actual)]
    contended = io._scan_split_records[-1]
    assert contended['thread_native_id'] == thread.native_id
    assert contended['marks']['snapshot_lock_started'][0] <= contended['marks']['snapshot_lock_acquired'][0]
    io._scan_split_records = []
    monkeypatch.setattr(runner_module.time, 'thread_time_ns',
        lambda: (_ for _ in ()).throw(RuntimeError('observer clock failed')))
    assert io._reset_scan_clearance(pair) == pytest.approx(actual)
    assert io._scan_split_records[-1]['success']
    assert io._scan_split_records[-1]['metadata_errors'] > 0


def test_bounded_physics_wake_probe_real_wait_and_closed_callback():
    from mecanum_nav_rl.runtime_simulation.b23_runner import BoundedPhysicsWakeProbe
    async def exercise():
        io = object.__new__(TrainingWorkerIO)
        io.now = time.monotonic_ns
        io.pause = asyncio.sleep
        io.deadline_ns = io.now() + 1_000_000_000
        io.check = lambda **_: None
        io.emit = lambda *_: None
        io._physics_pair_event = asyncio.Event()
        io._physics_wake_probe = BoundedPhysicsWakeProbe(capacity=32)
        io._physics_wake_probe.open()
        callbacks = []
        loop = asyncio.get_running_loop()
        io._policy_input_loop = NS(call_soon_threadsafe=lambda callback: callbacks.append(callback))
        retained = []
        task = asyncio.create_task(io.until(lambda: retained[0] if retained else None,
            deadline_ns=io.deadline_ns, phase='fresh reset physics pair'))
        await asyncio.sleep(0)
        pair = NS(iteration=4, stamp_ns=40)
        def produce():
            retained.append(pair)
            io._physics_wake_probe.record('retained', pair.iteration, pair.stamp_ns)
            io._notify_physics_pair_waiter(pair.iteration, pair.stamp_ns)
        thread = threading.Thread(target=produce, name='b23-oracle-ingress')
        thread.start(); thread.join(1)
        assert not thread.is_alive() and len(callbacks) == 1
        callbacks.pop()()
        assert await task is pair
        channels = io._physics_wake_probe.channels
        oracle = channels['b23-oracle-ingress']['rows']
        assert [x['stage'] for x in oracle] == ['retained','notify_entry','enqueue_entry','enqueue_return']
        assert all(x['iteration'] == 4 and x['stamp_ns'] == 40 for x in oracle)
        loop_rows = channels['MainThread']['rows']
        assert {'wait_start','wait_resume','loop_set_entry','loop_set_return','predicate'} <= {x['stage'] for x in loop_rows}
        io._physics_pair_event.clear()
        io._physics_pair_waiters = 1
        io._notify_physics_pair_waiter(5, 50)
        assert len(callbacks) == 1
        queued_event = io._physics_pair_event
        io._physics_pair_event = asyncio.Event()
        io._physics_wake_probe.close()
        count = sum(len(v['rows']) for v in channels.values())
        callbacks.pop()()
        assert queued_event.is_set() and not io._physics_pair_event.is_set()
        assert count == sum(len(v['rows']) for v in channels.values())
    asyncio.run(exercise())


def test_bounded_physics_wake_probe_capacity_and_cancel():
    from mecanum_nav_rl.runtime_simulation.b23_runner import BoundedPhysicsWakeProbe
    async def exercise():
        io = object.__new__(TrainingWorkerIO)
        io.now = time.monotonic_ns; io.pause = asyncio.sleep
        io.deadline_ns = io.now() + 1_000_000_000
        io.check = lambda **_: None; io.emit = lambda *_: None
        io._physics_pair_event = asyncio.Event()
        io._physics_wake_probe = BoundedPhysicsWakeProbe(capacity=3)
        io._physics_wake_probe.open()
        task = asyncio.create_task(io.until(lambda: None, deadline_ns=io.deadline_ns,
            phase='fresh reset physics pair'))
        await asyncio.sleep(0)
        task.cancel()
        with pytest.raises(asyncio.CancelledError): await task
        rows = io._physics_wake_probe.channels['MainThread']['rows']
        assert any(x.get('outcome') == 'exception_or_cancel' for x in rows)
        for _ in range(8): io._physics_wake_probe.record('overflow')
        assert len(rows) == 3 and io._physics_wake_probe.channels['MainThread']['dropped'] > 0
        assert all(row['stage'] == 'overflow' for row in rows)
        assert io._physics_pair_waiters == 0
    asyncio.run(exercise())


def test_bounded_physics_wake_probe_distinguishes_blocked_enqueue_from_delayed_loop():
    from mecanum_nav_rl.runtime_simulation.b23_runner import BoundedPhysicsWakeProbe
    io = object.__new__(TrainingWorkerIO)
    io._physics_pair_waiters = 1
    io._physics_pair_event = threading.Event()
    io._physics_wake_probe = BoundedPhysicsWakeProbe()
    io._physics_wake_probe.open()
    entered, release = threading.Event(), threading.Event()
    callbacks = []
    def blocked_enqueue(callback):
        entered.set()
        if not release.wait(1): raise RuntimeError('test enqueue timeout')
        callbacks.append(callback)
    io._policy_input_loop = NS(call_soon_threadsafe=blocked_enqueue)
    thread = threading.Thread(target=lambda: io._notify_physics_pair_waiter(7, 70),
        name='b23-oracle-ingress')
    try:
        thread.start()
        assert entered.wait(1)
        rows = io._physics_wake_probe.channels['b23-oracle-ingress']['rows']
        assert [x['stage'] for x in rows] == ['notify_entry','enqueue_entry']
    finally:
        release.set(); thread.join(1)
    assert not thread.is_alive()
    assert rows[-1]['stage'] == 'enqueue_return'
    assert not io._physics_pair_event.is_set()
    callbacks[0]()
    assert io._physics_pair_event.is_set()
    loop_rows = io._physics_wake_probe.channels['MainThread']['rows']
    assert [x['stage'] for x in loop_rows] == ['loop_set_entry','loop_set_return']
    assert rows[-1]['mono_ns'] <= loop_rows[0]['mono_ns']


def test_bounded_physics_wake_probe_metadata_failure_preserves_set():
    from mecanum_nav_rl.runtime_simulation.b23_runner import BoundedPhysicsWakeProbe
    io = object.__new__(TrainingWorkerIO)
    io._physics_pair_waiters = 1
    io._physics_pair_event = threading.Event()
    io._physics_wake_probe = BoundedPhysicsWakeProbe()
    io._physics_wake_probe.open()
    io._physics_wake_probe.deadline_ns = None
    io._policy_input_loop = NS(call_soon_threadsafe=lambda cb: cb())
    io._notify_physics_pair_waiter(7, 70)
    assert io._physics_pair_event.is_set()
    assert io._physics_wake_probe.metadata_error


@pytest.mark.parametrize('oracle_probe', [False, True])
def test_emit_lock_probe_records_actual_holder_and_waiter_with_identity(oracle_probe):
    """Outer hold thật và wait bracket cùng RLock, không suy holder từ snapshot."""
    from mecanum_nav_rl.runtime_simulation.local_training_lock_probe import BoundedEmitLock
    entered, release, finished = threading.Event(), threading.Event(), threading.Event()
    rows = []
    class Sink:
        def record(self, event, facts, *, collected_ns=None): rows.append((event, facts))
        def sync(self): pass
        def close(self): pass
    queue = QueuedRunEvidence(Sink(), capacity=16)
    worker = object.__new__(TrainingWorkerIO)
    worker._emit_lock = BoundedEmitLock()
    worker._event_sink_owner = queue
    worker._oracle_lock_probe = threading.local()
    worker.events = []
    def sink(event, facts):
        if event == 'HOLDER':
            entered.set()
            assert release.wait(1.)
        queue.record(event, facts)
    worker._event_sink = sink
    worker._emit_lock.open_window()
    holder = threading.Thread(target=lambda:worker._emit('HOLDER', {'iteration':87}))
    def produce():
        if oracle_probe:
            worker._oracle_lock_probe.current = {}
        worker._emit('PHYSICS_PAIR', {'iteration':88, 'stamp_ns':880000000,
            'identity':[1, 2, 3], 'oracle_sha256':'a'*64, 'backend_sha256':'b'*64})
        finished.set()
    waiter = threading.Thread(target=produce)
    holder.start()
    assert entered.wait(1.)
    waiter.start()
    try:
        assert not finished.wait(.02)
    finally:
        release.set()
    holder.join(1.)
    waiter.join(1.)
    assert not holder.is_alive() and not waiter.is_alive()
    worker._emit_lock.close_window()
    queue.close(deadline_ns=time.monotonic_ns()+2_000_000_000)
    report = worker._emit_lock.report()
    entries = [row for slot in report['threads'] for row in slot['rows']]
    h = next(row for row in entries if row[4].get('event') == 'HOLDER')
    w = next(row for row in entries if row[4].get('event') == 'PHYSICS_PAIR')
    assert h[1] <= w[0] < h[6] <= w[1]
    assert w[4]['iteration'] == 88 and w[4]['stamp_ns'] == 880000000
    assert w[4]['identity'] == (1, 2, 3) and w[4]['oracle_sha256'] == 'a'*64
    assert [name for name, _ in rows if name in ('HOLDER', 'PHYSICS_PAIR')] == [
        'HOLDER', 'PHYSICS_PAIR']
    assert all(slot['dropped'] == 0 for slot in report['threads'])


def test_emit_lock_probe_nested_failed_try_overflow_and_exception():
    from mecanum_nav_rl.runtime_simulation.local_training_lock_probe import BoundedEmitLock
    lock = BoundedEmitLock()
    lock._rows_per_slot = 1
    lock.open_window()
    attempted = []
    with lock:
        with lock:
            thread = threading.Thread(target=lambda:attempted.append(lock.acquire(False)))
            thread.start()
            thread.join(1.)
            assert not thread.is_alive()
        assert attempted == [False]
    try:
        with lock:
            raise ValueError('original failure')
    except ValueError as error:
        assert str(error) == 'original failure'
    assert lock.acquire(False)
    lock.release()
    lock.close_window()
    report = lock.report()
    slot = next(slot for slot in report['threads'] if slot['tid'] == threading.get_native_id())
    assert len(slot['rows']) == 1 and slot['rows'][0][5] == 1
    assert slot['dropped'] == 2
    assert len(report['threads']) == 1


def test_emit_lock_probe_sink_failure_releases_lock_without_masking_error():
    from mecanum_nav_rl.runtime_simulation.local_training_lock_probe import BoundedEmitLock
    io = object.__new__(TrainingWorkerIO)
    io._emit_lock = BoundedEmitLock()
    io._event_sink_owner = None
    io.events = []
    def fail(_name, _facts):
        raise ValueError('original sink error')
    io._event_sink = fail
    io._emit_lock.open_window()
    with pytest.raises(ValueError, match='original sink error'):
        io._emit('PHYSICS_PAIR', {'iteration':88})
    acquired = []
    def other_thread():
        acquired.append(io._emit_lock.acquire(False))
        if acquired[-1]: io._emit_lock.release()
    thread = threading.Thread(target=other_thread)
    thread.start()
    thread.join(1.)
    assert not thread.is_alive() and acquired == [True]
    io._emit_lock.close_window()


@pytest.mark.parametrize('kind', ['callback', 'cycle'])
def test_backend_slow_diagnostics_do_not_wait_for_unrelated_emit_lock(kind):
    """Backend giữ nguyên delivery nhưng enqueue diagnostic không đợi emit lock."""
    from collections import deque
    from mecanum_nav_rl_interfaces.msg import SimulationContactState
    from rclpy.executors import TimeoutException
    from rclpy.serialization import serialize_message
    records, delivered, failures = [], [], []
    entered, proceed = threading.Event(), threading.Event()
    class Sink:
        def record(self, name, facts, *, collected_ns=None): records.append((name, facts))
        def sync(self): pass
        def close(self): pass
    queue = QueuedRunEvidence(Sink(), capacity=64)
    worker = object.__new__(TrainingWorkerIO)
    worker._event_sink = queue.record
    worker._event_sink_owner = queue
    worker._emit_lock = threading.RLock()
    worker.emit = worker._emit
    worker.events = []
    worker.now = time.monotonic_ns
    worker._last_dds_publication_sequences = {}
    worker._physics_source_ingress_recent = deque(maxlen=64)
    worker.fault_hooks = set()
    worker.descriptor = {'backend_instance_id':41}
    worker.ingress = NS(backend_state=None)
    worker._r07c_restart_started_ns = None
    worker._gil_cond_probe = None
    worker.backend_status_executor_stop = threading.Event()
    worker.backend_status_executor_error = None
    message = SimulationContactState()
    message.backend_instance_id, message.status_sequence, message.physics_iteration = 41, 27, 19
    message.header.stamp.nanosec = 190_000_000
    def receive(value, received_steady_ns=None):
        delivered.append((value.physics_iteration, value.status_sequence))
        entered.set()
        assert proceed.wait(2.)
        time.sleep(.025)
    callback = worker.observed_callback(SimulationContactState,
        '/mecanum/local_training/backend_state', receive)
    wire = serialize_message(message)
    class Handler:
        def __call__(self):
            entered.set()
            assert proceed.wait(2.)
            time.sleep(.025)
            worker.backend_status_executor_stop.set()
        def exception(self): return None
        def result(self): return None
    class Executor:
        def __init__(self): self.pending = True
        def wait_for_ready_callbacks(self, *, timeout_sec):
            if self.pending:
                self.pending = False
                return Handler(), None, None
            raise TimeoutException()
    worker.backend_status_executor = Executor()
    done = threading.Event()
    def produce():
        try:
            if kind == 'callback':
                now = time.time_ns()
                callback(wire, {'source_timestamp':now,
                    'received_timestamp':now, 'publication_sequence_number':9})
            else:
                worker._spin_backend_status_executor()
        except BaseException as error:
            failures.append(error)
        finally:
            done.set()
    worker.backend_status_executor_thread = threading.Thread(target=produce)
    worker.backend_status_executor_thread.start()
    acquired = False
    try:
        assert entered.wait(2.)
        worker._emit_lock.acquire()
        acquired = True
        proceed.set()
        completed_while_held = done.wait(.2)
    finally:
        proceed.set()
        if acquired:
            worker._emit_lock.release()
        worker.backend_status_executor_thread.join(2.)
        queue.close(deadline_ns=time.monotonic_ns()+2_000_000_000)
    assert not worker.backend_status_executor_thread.is_alive() and not failures
    assert completed_while_held
    expected = ('B23_INGRESS_CALLBACK_SLOW' if kind == 'callback'
        else 'B23_BACKEND_STATUS_EXECUTOR_SLOW_CYCLE')
    selected = [facts for name, facts in records if name == expected]
    assert len(selected) == 1
    if kind == 'callback':
        assert delivered == [(19, 27)]
        assert selected[0]['message_identity']['physics_iteration'] == 19
        assert selected[0]['message_identity']['status_sequence'] == 27
    else:
        assert selected[0]['callback_wall_ns'] >= 20_000_000


def test_backend_diagnostic_fifo_and_other_event_lock_scope():
    records = []
    sink = QueuedRunEvidence(NS(record=lambda name, facts, **_: records.append((name, facts)),
        close=lambda: None), capacity=16)
    io = object.__new__(TrainingWorkerIO)
    io._emit_lock = threading.RLock()
    io._event_sink_owner, io._event_sink = sink, sink.record
    io.events = []
    emitted = threading.Event()
    release = threading.Event()
    def producer():
        io._emit('B23_INGRESS_CALLBACK_SLOW', {'topic':'/mecanum/local_training/backend_state', 'iteration':67})
        io._emit('B23_BACKEND_STATUS_EXECUTOR_SLOW_CYCLE', {'iteration':67})
        emitted.set()
        assert release.wait(2.)
        io._emit('PHYSICS_PAIR', {'iteration':67})
    io.backend_status_executor_thread = threading.Thread(target=producer)
    try:
        with io._emit_lock:
            io.backend_status_executor_thread.start()
            assert emitted.wait(1.)
            release.set()
            io.backend_status_executor_thread.join(.05)
            assert io.backend_status_executor_thread.is_alive()
    finally:
        release.set()
        io.backend_status_executor_thread.join(2.)
        sink.close(deadline_ns=time.monotonic_ns()+2_000_000_000)
    relevant = [(name, facts) for name, facts in records if name != 'B23_WORKER_EVENT_BLOCK']
    assert [name for name, _ in relevant] == [
        'B23_INGRESS_CALLBACK_SLOW', 'B23_BACKEND_STATUS_EXECUTOR_SLOW_CYCLE', 'PHYSICS_PAIR']
    assert all(facts['iteration'] == 67 for _, facts in relevant)


@pytest.mark.parametrize('kind', ['validation', 'pump_gap', 'pause_overrun'])
def test_main_timing_diagnostic_does_not_wait_for_emit_lock(tmp_path, monkeypatch, kind):
    """Đường validation/pump thật không chờ emit lock chỉ để ghi timing."""
    import asyncio
    io = object.__new__(TrainingWorkerIO)
    io._emit_lock = threading.RLock()
    sink = QueuedRunEvidence(RunEvidence(tmp_path, 'worker', run_id='offline', invocation_id='offline'))
    io._event_sink_owner, io._event_sink = sink, sink.record
    io.emit = io._emit
    io.events = []
    io.now = time.monotonic_ns
    io._reset_wake_trace_state = {'lock':threading.Lock(), 'validator_remaining':1}
    io.stop_requested = False
    io.safety_executor_error = io.worker_executor_error = None
    io._oracle_deferred_owner_enabled = True
    io._deliver_future_receipts_after_clock = lambda: None
    io._deliver_r04d_ingress_lifecycle_if_due = lambda: None
    io.pump_error = None
    async def pause(_seconds):
        io.stop_requested = True
    io.pause = pause
    calls = []
    def diagnostic(**_kwargs):
        calls.append(1)
        if (kind == 'pump_gap' and len(calls) == 1) or (kind == 'pause_overrun' and len(calls) == 2):
            return {'wall_ns':25_000_000, 'thread_cpu_ns':100_000}
        return None
    monkeypatch.setattr(runner_module, 'worker_latency_diagnostic', diagnostic)
    done, errors = threading.Event(), []
    def produce():
        try:
            if kind == 'validation':
                io._trace_reset_validation(NS(iteration=68, stamp_ns=680_000_000), 100, 120, True)
            else:
                asyncio.run(io._pump())
        except BaseException as error:
            errors.append(error)
        finally:
            done.set()
    thread = threading.Thread(target=produce)
    try:
        with io._emit_lock:
            thread.start()
            completed = done.wait(.3)
    finally:
        thread.join(2.)
        sink.close(deadline_ns=time.monotonic_ns()+2_000_000_000)
    assert not thread.is_alive() and not errors
    assert completed, 'diagnostic bị giữ bởi emit lock'
    expected = {'validation':'RESET_MEASUREMENT_VALIDATION', 'pump_gap':'B23_WORKER_PUMP_GAP',
        'pause_overrun':'B23_WORKER_PAUSE_OVERRUN'}[kind]
    rows = [json.loads(line) for line in (tmp_path/'worker-events.jsonl').open()]
    selected = [row['facts'] for row in rows if row['event'] == expected]
    assert len(selected) == 1
    if kind == 'validation':
        assert selected[0] == {'iteration':68, 'stamp_ns':680_000_000,
            'started_ns':100, 'completed_ns':120, 'success':True}
    else:
        assert selected[0]['wall_ns'] == 25_000_000


def test_main_timing_diagnostics_preserve_fifo_and_facts(tmp_path):
    sink = QueuedRunEvidence(RunEvidence(tmp_path, 'worker', run_id='offline', invocation_id='offline'))
    io = object.__new__(TrainingWorkerIO)
    io._emit_lock = threading.RLock()
    io._event_sink_owner, io._event_sink = sink, sink.record
    io.events = []
    events = [('RESET_MEASUREMENT_VALIDATION', {'iteration':68, 'success':True}),
        ('B23_WORKER_PAUSE_OVERRUN', {'wall_ns':25_000_000}),
        ('B23_WORKER_PUMP_GAP', {'wall_ns':30_000_000})]
    try:
        for event, facts in events:
            io._emit(event, facts)
    finally:
        sink.close(deadline_ns=time.monotonic_ns()+2_000_000_000)
    rows = [json.loads(line) for line in (tmp_path/'worker-events.jsonl').open()]
    assert [(row['event'], row['facts']) for row in rows] == events
    assert io.events == []


def test_main_timing_pump_preserves_sink_failure(monkeypatch):
    import asyncio
    io = object.__new__(TrainingWorkerIO)
    io._emit_lock = threading.RLock()
    io._event_sink = lambda *_: (_ for _ in ()).throw(RuntimeError('evidence failure'))
    io.emit = io._emit
    io.stop_requested = False
    io.pump_error = None
    io.now = time.monotonic_ns
    monkeypatch.setattr(runner_module, 'worker_latency_diagnostic', lambda **_: {'wall_ns':25_000_000})
    with pytest.raises(RuntimeError, match='evidence failure') as error:
        asyncio.run(io._pump())
    assert io.pump_error is error.value


@pytest.mark.parametrize(('lead_ns', 'sink_fails'), [(64_000_000, False),
    (65_000_000, False), (65_000_000, True)])
def test_forced_tick_phase_failure_records_actual_clocks_and_preserves_error(lead_ns, sink_fails):
    """Chỉ failure phát evidence; lỗi sink không che ValueError gốc."""
    from mecanum_nav_rl.core.lifecycle_types import EpisodeLifecycleIdentity
    worker = object.__new__(TrainingWorkerIO)
    life = EpisodeLifecycleIdentity(1, 2, 3)
    worker.ingress = NS(receipts=[], lifecycle=life,
        backend_state=NS(fault_flags=0, paused=False))
    worker.final = NS(publisher_instance_id=77)
    worker.ros_now = lambda: 1_000_000_000
    worker.now = time.monotonic_ns
    worker.safety = NS(local_training=NS(scan_period_ns=100_000_000,
        node=NS(get_clock=lambda: NS(now=lambda: NS(nanoseconds=1_000_000_000+lead_ns)))))
    events = []
    def emit(name, facts):
        events.append((name, facts))
        if sink_fails:
            raise RuntimeError('diagnostic sink failed')
    worker.emit = emit
    class NoEligibleReceipt(Exception):
        pass
    async def until(predicate, **_kwargs):
        predicate()
        raise NoEligibleReceipt()
    worker.until = until
    call = worker.align_policy_step_launch_window(deadline_ns=time.monotonic_ns()+1_000_000_000,
        zero_witness={}, force_alignment=True, force_safe_stop_tick_window_ns=(25_000_000, 35_000_000))
    if lead_ns == 64_000_000:
        with pytest.raises(NoEligibleReceipt):
            asyncio.run(call)
        assert events == []
    else:
        with pytest.raises(ValueError, match='forced tick clock-phase inputs are invalid'):
            asyncio.run(call)
        assert len(events) == 1 and events[0][0] == 'POLICY_BIND_FORCED_TICK_CLOCK_PHASE_INVALID'
        facts = events[0][1]
        assert (facts['worker_ros_ns'], facts['safety_ros_ns'], facts['safety_clock_lead_ns']) == (
            1_000_000_000, 1_000_000_000+lead_ns, lead_ns)
        assert facts['period_ns'] == 100_000_000 and facts['requested_window_ns'] == [25_000_000,35_000_000]
        assert facts['lifecycle_identity'] == [1,2,3]
        sample = facts['clock_sample']
        assert sample['worker_before_ns'] <= sample['worker_after_ns'] <= sample['safety_before_ns'] <= sample['safety_after_ns']
        assert sample['worker_cpu_before_ns'] <= sample['worker_cpu_after_ns'] <= sample['safety_cpu_before_ns'] <= sample['safety_cpu_after_ns']


def test_backend_application_notify_without_waiter_skips_enqueue():
    io = object.__new__(TrainingWorkerIO)
    enqueued = []
    io._backend_application_loop = NS(is_closed=lambda: False,
        call_soon_threadsafe=lambda callback: enqueued.append(callback))
    io._backend_application_event = NS(set=lambda: None)
    io._notify_backend_application_waiter(14, 123)
    assert enqueued == []


def test_backend_application_no_waiter_preserves_closed_loop_error():
    io = object.__new__(TrainingWorkerIO)
    loop = asyncio.new_event_loop()
    loop.close()
    io._backend_application_loop = loop
    io._backend_application_event = NS(set=lambda: None)
    with pytest.raises(RuntimeError, match='Event loop is closed'):
        io._notify_backend_application_waiter(14, 123)


def test_backend_application_waiter_registration_concurrent_cancel_and_delivery():
    async def scenario():
        io = object.__new__(TrainingWorkerIO)
        io._backend_application_loop = asyncio.get_running_loop()
        io._backend_application_event = asyncio.Event()
        io.deadline_ns = time.monotonic_ns()+1_000_000_000
        io.now = time.monotonic_ns
        io.check = lambda **_kwargs: None
        state = {}
        async def wait(key):
            return await io.until_backend_application(lambda: state.get(key),
                deadline_ns=io.deadline_ns, phase='test waiter registration')
        first = asyncio.create_task(wait('first'))
        second = asyncio.create_task(wait('second'))
        try:
            await asyncio.sleep(0)
            assert io._backend_application_waiters == 2
            first.cancel()
            with pytest.raises(asyncio.CancelledError):
                await first
            assert io._backend_application_waiters == 1
            def publish():
                state['second'] = {'publish_sequence':21}
                io._notify_backend_application_waiter(21, time.monotonic_ns())
            thread = threading.Thread(target=publish)
            thread.start()
            thread.join(1.)
            assert not thread.is_alive()
            assert await second == {'publish_sequence':21}
            assert io._backend_application_waiters == 0
        finally:
            first.cancel()
            second.cancel()
            await asyncio.gather(first, second, return_exceptions=True)
    asyncio.run(scenario())


def test_backend_application_early_retain_and_fault_restore_registration():
    async def scenario():
        io = object.__new__(TrainingWorkerIO)
        io._backend_application_loop = asyncio.get_running_loop()
        io._backend_application_event = asyncio.Event()
        io.deadline_ns = time.monotonic_ns()+1_000_000_000
        io.now = time.monotonic_ns
        io.check = lambda **_kwargs: None
        def already_retained():
            assert io._backend_application_waiters == 1
            return {'publish_sequence':14}
        result = await io.until_backend_application(already_retained,
            deadline_ns=io.deadline_ns, phase='early exact application')
        assert result['publish_sequence'] == 14
        assert io._backend_application_waiters == 0
        def fail(**_kwargs):
            raise RuntimeError('original check fault')
        io.check = fail
        with pytest.raises(RuntimeError, match='original check fault'):
            await io.until_backend_application(lambda: None,
                deadline_ns=io.deadline_ns, phase='fault exact application')
        assert io._backend_application_waiters == 0
    asyncio.run(scenario())


@pytest.mark.parametrize('arrival', ['during_clear', 'during_wait'])
def test_backend_application_waiter_rechecks_and_wakes_across_arrival_race(arrival):
    async def scenario():
        io = object.__new__(TrainingWorkerIO)
        io._backend_application_loop = asyncio.get_running_loop()
        io.deadline_ns = time.monotonic_ns()+1_000_000_000
        io.now = time.monotonic_ns
        io.check = lambda **_kwargs: None
        state = {}
        event = asyncio.Event()
        class ControlledEvent:
            def set(self):
                event.set()
            def clear(self):
                event.clear()
                if arrival == 'during_clear' and not state:
                    state['exact'] = {'publish_sequence':21}
                    io._notify_backend_application_waiter(21, time.monotonic_ns())
            async def wait(self):
                if arrival == 'during_wait' and not state:
                    state['exact'] = {'publish_sequence':21}
                    io._notify_backend_application_waiter(21, time.monotonic_ns())
                return await event.wait()
        io._backend_application_event = ControlledEvent()
        result = await io.until_backend_application(lambda: state.get('exact'),
            deadline_ns=io.deadline_ns, phase='arrival race')
        assert result == {'publish_sequence':21}
        assert io._backend_application_waiters == 0
    asyncio.run(scenario())


def test_backend_application_notify_with_waiter_preserves_callback_error():
    io = object.__new__(TrainingWorkerIO)
    io._backend_application_waiters = 1
    expected = RuntimeError('original enqueue failure')
    def fail(_callback):
        raise expected
    io._backend_application_loop = NS(is_closed=lambda: False, call_soon_threadsafe=fail)
    io._backend_application_event = NS(set=lambda: None)
    with pytest.raises(RuntimeError, match='original enqueue failure') as error:
        io._notify_backend_application_waiter(14, 123)
    assert error.value is expected


def test_backend_application_waiter_timeout_cleans_registration():
    async def scenario():
        io = object.__new__(TrainingWorkerIO)
        io._backend_application_loop = asyncio.get_running_loop()
        io._backend_application_event = asyncio.Event()
        io.deadline_ns = time.monotonic_ns()+10_000_000
        io.now = time.monotonic_ns
        io.check = lambda **_kwargs: None
        with pytest.raises(TimeoutError, match='exact application timeout'):
            await io.until_backend_application(lambda: None,
                deadline_ns=io.deadline_ns, phase='exact application timeout')
        assert io._backend_application_waiters == 0
    asyncio.run(scenario())


def test_policy_step_handoff_covers_await_and_restores_on_error_and_cancel():
    """POLICY dùng handoff trong suốt await và khôi phục cả lỗi/hủy."""
    import sys
    from mecanum_nav_rl.runtime_simulation.b23_runner import TrainingWorkerIO

    import inspect
    assert inspect.iscoroutinefunction(TrainingWorkerIO.policy_step)
    assert inspect.signature(TrainingWorkerIO.policy_step) == inspect.signature(
        TrainingWorkerIO.policy_step.__wrapped__)
    original = sys.getswitchinterval()
    async def exercise(cancel):
        value = object.__new__(TrainingWorkerIO)
        value.now = lambda: 100
        value.deadline_ns = 2_000_000_100
        entered = asyncio.Event()
        async def freeze(*, deadline_ns):
            entered.set()
            assert sys.getswitchinterval() == 0.001
            if cancel:
                await asyncio.Event().wait()
            await asyncio.sleep(0)
            assert sys.getswitchinterval() == 0.001
            raise RuntimeError('original policy error')
        value.freeze_step_streams = freeze
        task = asyncio.create_task(value.policy_step(object(), (0.4, 0., 0.)))
        await entered.wait()
        assert sys.getswitchinterval() == 0.001
        if cancel:
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
        else:
            with pytest.raises(RuntimeError, match='original policy error'):
                await task
        assert sys.getswitchinterval() == original
    asyncio.run(exercise(False))
    asyncio.run(exercise(True))
    assert sys.getswitchinterval() == original

    async def overlap():
        value = object.__new__(TrainingWorkerIO)
        value.now = lambda: 100
        value.deadline_ns = 2_000_000_100
        entered = asyncio.Event()
        async def freeze(*, deadline_ns):
            entered.set()
            await asyncio.Event().wait()
        value.freeze_step_streams = freeze
        with runner_module.bounded_worker_thread_handoff():
            task = asyncio.create_task(value.policy_step(object(), (0.4, 0., 0.)))
            await entered.wait()
            class B1:
                def commit_step(self, cutoff):
                    assert sys.getswitchinterval() == 0.001
                    return cutoff
            assert runner_module.commit_b1_with_bounded_thread_handoff(B1(), 123) == 123
        assert sys.getswitchinterval() == 0.001
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert sys.getswitchinterval() == original
    asyncio.run(overlap())
