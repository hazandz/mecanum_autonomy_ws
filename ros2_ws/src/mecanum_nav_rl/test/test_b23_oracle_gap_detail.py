import threading
import time
from types import SimpleNamespace

import pytest

from mecanum_nav_rl.runtime_simulation import b23_runner as runner


def test_gap_detail_tracks_production_spin_and_errors():
    local = runner._B23_EXECUTOR_DISPATCH
    local.oracle_detail_enabled = True
    local.oracle_gap_enabled = False
    local.oracle_gap = {}
    events = []

    class Handler:
        def __call__(self):
            time.sleep(.002)
            local.oracle_gap = {'key': 'callback-finished'}
            events.append('handler')
        def exception(self):
            return None
        def result(self):
            return None

    class Executor:
        def wait_for_ready_callbacks(self, **kwargs):
            time.sleep(.002)
            return Handler(), SimpleNamespace(topic_name='/oracle'), SimpleNamespace(get_name=lambda: 'oracle')

    def before():
        time.sleep(.002)
        events.append('before')

    def after():
        time.sleep(.002)
        events.append('after')

    try:
        assert runner.spin_ready_callback_batch(Executor(), max_callbacks=1,
            before_wait=before, after_callback=after) == 1
        records = local.oracle_gap['detail']
        assert [row['kind'] for row in records] == ['handler', 'after_callback']
        assert all(row['completed_ns'] >= row['started_ns'] for row in records)
        assert all(row['completed_cpu_ns'] >= row['started_cpu_ns'] for row in records)
        assert all(row['thread_native_id'] == threading.get_native_id() for row in records)
        runner.oracle_gap_timed_call('before_wait', before)
        runner.oracle_gap_timed_call('wait', lambda: time.sleep(.002))
        runner.oracle_gap_timed_call('yield', lambda: time.sleep(.002))
        assert [row['kind'] for row in records[-3:]] == ['before_wait', 'wait', 'yield']
        assert all(row['completed_ns'] - row['started_ns'] >= 1_000_000 for row in records)
        def fail():
            raise ValueError('original')
        with pytest.raises(ValueError, match='original'):
            runner.oracle_gap_timed_call('after_callback', fail)
        assert records[-1]['kind'] == 'after_callback'
        for _ in range(70):
            runner.oracle_gap_timed_call('before_wait', lambda: None)
        assert len(records) == 64
        assert local.oracle_gap['detail_dropped'] > 0
    finally:
        local.oracle_detail_enabled = False
        local.oracle_gap = None


def test_gap_detail_yield_and_after_callback_exception_in_production_spin():
    local = runner._B23_EXECUTOR_DISPATCH
    local.oracle_detail_enabled = True
    local.oracle_gap_enabled = True
    local.oracle_gap = {'yield_count': 0, 'yield_total_ns': 0,
                        'yield_last_start_ns': None, 'yield_last_end_ns': None,
                        'wait_count': 0, 'wait_total_ns': 0,
                        'wait_last_start_ns': None, 'wait_last_end_ns': None}
    stop = threading.Event()

    class Handler:
        def __call__(self):
            time.sleep(.003)
        def exception(self):
            return None
        def result(self):
            return None

    class Executor:
        def wait_for_ready_callbacks(self, **kwargs):
            return Handler(), SimpleNamespace(topic_name='/oracle'), SimpleNamespace(get_name=lambda: 'oracle')

    def yield_once(_seconds):
        time.sleep(.002)
        stop.set()

    try:
        runner.spin_worker_executor_until_stopped(Executor(), stop,
            max_nonempty_batches_per_yield=1, yield_fn=yield_once)
        yields = [row for row in local.oracle_gap['detail'] if row['kind'] == 'yield']
        assert len(yields) == 1
        assert yields[0]['completed_ns'] - yields[0]['started_ns'] >= 1_000_000
        def fail():
            raise LookupError('callback cleanup failure')
        with pytest.raises(LookupError, match='callback cleanup failure'):
            runner.spin_ready_callback_batch(Executor(), max_callbacks=1, after_callback=fail)
        assert local.oracle_gap['detail'][-1]['kind'] == 'after_callback'
    finally:
        local.oracle_gap_enabled = False
        local.oracle_detail_enabled = False
        local.oracle_gap = None


def test_oracle_wire_snapshot_is_immutable_and_identified():
    import hashlib
    from nav_msgs.msg import Odometry
    from rclpy.serialization import serialize_message
    from collections import deque

    io = runner.TrainingWorkerIO.__new__(runner.TrainingWorkerIO)
    io.now = lambda: 10**18
    io.ros_now = lambda: 2_210_000_000
    events = []
    io.emit = lambda name, facts: events.append((name, facts))
    io._last_dds_publication_sequences = {}
    io._r07c_restart_started_ns = None
    io.fault_hooks = set()
    io.descriptor = {}
    io.ingress = None
    io._pending_future_receipts = deque()
    io._pending_future_receipts_lock = threading.Lock()
    io._pending_future_ground_truth = deque()
    io._pending_future_ground_truth_lock = threading.Lock()
    io._ground_truth_max_age_ns = 200_000_000
    io._reset_oracle_trace_state = {'lock': threading.Lock(), 'remaining': 0, 'producer_detail': False}
    message = Odometry()
    message.header.stamp.sec = 2
    message.header.stamp.nanosec = 210_000_000
    wire = serialize_message(message)
    local = runner._B23_EXECUTOR_DISPATCH
    local.oracle_detail_enabled = True
    local.oracle_gap_enabled = True
    local.current = {'take_clock_before_ns': 1, 'take_clock_after_ns': 2,
                     'take_returned_system_ns': 1, 'ready_selected_ns': 1, 'wait_started_ns': 1}
    local.previous_oracle = {'wire_sha256': hashlib.sha256(wire).hexdigest(),
                             'callback_finished_ns': 10, 'callback_finished_cpu_ns': 5,
                             'thread_native_id': threading.get_native_id()}
    local.oracle_gap = {'detail': [{'kind': 'handler', 'started_ns': 8, 'completed_ns': 12}]}
    old_gap = local.oracle_gap
    try:
        callback = io.observed_callback(Odometry, '/mecanum/internal/ground_truth/odom', lambda *_args, **_kwargs: None)
        callback(wire, {'publication_sequence_number': 1, 'received_timestamp': 1_796_314_820_094_590_473})
        facts = next(facts for name, facts in events if name == 'INGRESS_WIRE_RECEIVED')
        old_gap['detail'][0]['completed_ns'] = 999
        assert facts['executor_gap_since_previous']['detail'][0]['completed_ns'] == 12
        assert facts['executor_previous_callback']['wire_sha256'] == hashlib.sha256(wire).hexdigest()
        assert facts['executor_previous_callback']['thread_native_id'] == threading.get_native_id()
    finally:
        local.oracle_detail_enabled = False
        local.oracle_gap_enabled = False
        local.current = None
        local.oracle_gap = None
        local.previous_oracle = None
