"""Nhường pump giữa receipt deferred trong standstill R01a."""
import asyncio
import hashlib
import importlib.util
import threading
import time
from collections import deque
from pathlib import Path

import pytest
from rclpy.serialization import deserialize_message, serialize_message
from mecanum_nav_rl_interfaces.msg import FinalIssuedCommandReceipt
from mecanum_nav_rl.runtime_simulation.b23_runner import TrainingWorkerIO


def load_fixture(name, filename):
    path = Path(__file__).resolve().parent / filename
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


async def monitor_case():
    ingress_fixture = load_fixture('receipt_ingress_fixture', 'test_local_training_ingress.py')
    reset_fixture = load_fixture('receipt_reset_fixture', 'test_local_training_reset.py')
    f = ingress_fixture.source.__wrapped__()
    clock = reset_fixture.ResetStreamClock()
    adapter, _ = reset_fixture.async_reset_fixture(clock, reset_fixture.Services(), [])
    adapter._monitor_yield_batch = 2
    io = object.__new__(TrainingWorkerIO)
    io._pending_future_receipts = deque()
    io._pending_future_receipts_lock = threading.Lock()
    io._future_receipt_dispatch_active = False
    io._r01a_smoke = True
    io._r01a_standstill_receipt_yield = True
    io._receipt_max_age_ns = 500_000_000
    io._oracle_deferred_owner_enabled = True
    io.fault_hooks = ()
    io.now = lambda: f.clock.steady
    io.ros_now = lambda: f.clock.ros
    io.emit = lambda *_: None
    io.pause = asyncio.sleep
    io.stop_requested = False
    io.pump_error = None
    for name in ('safety_executor_error', 'worker_executor_error', 'receipt_executor_error',
                 'control_executor_error', 'backend_status_executor_error', 'oracle_executor_error'):
        setattr(io, name, None)
    io._deliver_r04d_ingress_lifecycle_if_due = lambda: None
    ready, validated, receipts_done = asyncio.Event(), asyncio.Event(), asyncio.Event()
    second, release = threading.Event(), threading.Event()
    marks, messages, expected = [], [], []

    def trace(sample, started, ended, success):
        if sample.iteration == 22:
            marks.append(('validation', started, ended, success, release.is_set()))
            validated.set()

    adapter._validation_trace = trace

    async def measured():
        for sample in clock.stream(1, 300_000_000):
            yield sample
        await ready.wait()
        yield next(clock.stream(22, 510_000_000))
        await asyncio.Event().wait()

    def process(message, wire, received):
        marks.append(('receipt_enter', message.final_publish_sequence, time.monotonic_ns()))
        if message.final_publish_sequence == 1:
            ready.set()
        else:
            second.set()
            assert release.wait(1)
        f.ingress._on_receipt_wire(message, wire, received_ns=received)
        messages.append((message.final_publish_sequence, received, hashlib.sha256(wire).hexdigest(), wire.hex()))
        if message.final_publish_sequence == 2:
            receipts_done.set()
        marks.append(('receipt_exit', message.final_publish_sequence, time.monotonic_ns()))

    for sequence in (1, 2):
        f.advance()
        message = f.receipt(sequence)
        wire = serialize_message(message)
        expected.append((sequence, f.clock.steady, hashlib.sha256(wire).hexdigest(), wire.hex()))
        io._pending_future_receipts.append((f.clock.ros, f.clock.steady, process, message, wire))

    def controlled_release():
        assert second.wait(1)
        time.sleep(.04)
        release.set()

    helper = threading.Thread(target=controlled_release)
    helper.start()

    async def w1():
        pump = asyncio.create_task(io._pump())
        try:
            await asyncio.wait_for(validated.wait(), 1)
            await asyncio.wait_for(receipts_done.wait(), 1)
        finally:
            io.stop_requested = True
            await asyncio.wait_for(pump, 1)
        raise RuntimeError('fixture finished')

    try:
        with pytest.raises(RuntimeError, match='fixture finished'):
            await adapter.execute_async(
                target=reset_fixture.ResetTarget(0, 0, .1, 0),
                measured_standstill=measured(), applied_zero_receipt=w1,
                reset_emulator_and_buffers=lambda: None, reset_deadline=clock.now() + 15)
    finally:
        release.set()
        helper.join(1)
    assert not helper.is_alive()
    assert io.pump_error is None and not io._pending_future_receipts
    receipt_events = [facts for event, facts in f.events if event == 'RECEIPT_RECEIVED']
    assert messages == expected
    assert [facts['receipt_key'] for facts in receipt_events] == ['55:1', '55:2']
    for facts, item in zip(receipt_events, expected):
        original = bytes.fromhex(item[3])
        stored = bytes.fromhex(facts['message_cdr_hex'])
        assert facts['received_ns'] == item[1]
        assert f.ingress._receipt_bytes[item[0]] == stored == original
        assert deserialize_message(original, FinalIssuedCommandReceipt) == \
            deserialize_message(stored, FinalIssuedCommandReceipt)
    assert io._r01a_receipt_yield_count == 1
    return marks


def test_r01a_monitor_runs_between_two_deferred_receipts():
    marks = asyncio.run(monitor_case())
    validation = next(mark for mark in marks if mark[0] == 'validation')
    assert validation[-1] is False, 'monitor bị chặn đến khi receipt 2 hoàn tất'


def receipt_worker():
    from mecanum_nav_rl_interfaces.msg import FinalIssuedCommandReceipt

    io = object.__new__(TrainingWorkerIO)
    io._pending_future_receipts = deque()
    io._pending_future_receipts_lock = threading.Lock()
    io._future_receipt_dispatch_active = False
    io._receipt_max_age_ns = 500
    io.fault_hooks = ()
    io.now = lambda: 1_000
    io.ros_now = lambda: 1_000
    io.emit = lambda *_: None

    def message(source=None):
        value = FinalIssuedCommandReceipt()
        value.source = value.SOURCE_SAFE_STOP if source is None else source
        return value

    return io, message


def test_closed_w1_receipt_batch_processes_at_most_three_ready_items():
    io, message = receipt_worker()
    delivered = []
    def process(msg, wire, received):
        delivered.append((wire, received))
    for index in range(5):
        io._pending_future_receipts.append((900, 950, process, message(), bytes([index])))
    assert io._deliver_future_receipts_after_clock(
        yield_after_safe_stop=True, max_safe_stop_per_turn=3) is True
    assert delivered == [(bytes([index]), 950) for index in range(3)]
    assert len(io._pending_future_receipts) == 2
    assert io._deliver_future_receipts_after_clock(
        yield_after_safe_stop=True, max_safe_stop_per_turn=3) is None
    assert delivered == [(bytes([index]), 950) for index in range(5)]


def test_closed_w1_batch_retains_future_and_rejects_expired():
    io, message = receipt_worker()
    delivered = []
    def process(msg, wire, received):
        delivered.append(wire)
    io._pending_future_receipts.extend([
        (900, 950, process, message(), b'one'),
        (1100, 950, process, message(), b'future'),
    ])
    assert io._deliver_future_receipts_after_clock(
        yield_after_safe_stop=True, max_safe_stop_per_turn=3) is None
    assert delivered == [b'one'] and len(io._pending_future_receipts) == 1
    io.now = lambda: 2_000
    with pytest.raises(TimeoutError):
        io._deliver_future_receipts_after_clock(
            yield_after_safe_stop=True, max_safe_stop_per_turn=3)
    assert delivered == [b'one'] and len(io._pending_future_receipts) == 1


def test_closed_w1_batch_callback_failure_keeps_head():
    io, message = receipt_worker()
    def fail(*args):
        raise ValueError('receipt failure')
    io._pending_future_receipts.append((900, 950, fail, message(), b'one'))
    with pytest.raises(ValueError, match='receipt failure'):
        io._deliver_future_receipts_after_clock(
            yield_after_safe_stop=True, max_safe_stop_per_turn=3)
    assert len(io._pending_future_receipts) == 1
    assert not io._future_receipt_dispatch_active


def test_closed_w1_batch_yields_after_time_budget(monkeypatch):
    import mecanum_nav_rl.runtime_simulation.b23_runner as runner
    io, message = receipt_worker()
    ticks = iter((0, 2_000_000))
    monkeypatch.setattr(runner.time, 'monotonic_ns', lambda: next(ticks))
    delivered = []
    def process(msg, wire, received):
        delivered.append(wire)
    for wire in (b'one', b'two'):
        io._pending_future_receipts.append((900, 950, process, message(), wire))
    assert io._deliver_future_receipts_after_clock(yield_after_safe_stop=True,
        max_safe_stop_per_turn=3, max_batch_wall_ns=2_000_000) is True
    assert delivered == [b'one'] and len(io._pending_future_receipts) == 1


def test_closed_w1_batch_stops_grouping_on_stop_and_does_not_check_empty():
    io, message = receipt_worker()
    calls = []
    assert io._deliver_future_receipts_after_clock(yield_after_safe_stop=True,
        max_safe_stop_per_turn=3, stop_batch=lambda: calls.append('stop') or True) is None
    assert calls == []
    delivered = []
    def process(msg, wire, received):
        delivered.append(wire)
    for wire in (b'one', b'two'):
        io._pending_future_receipts.append((900, 950, process, message(), wire))
    assert io._deliver_future_receipts_after_clock(yield_after_safe_stop=True,
        max_safe_stop_per_turn=3, stop_batch=lambda: calls.append('stop') or True) is True
    assert delivered == [b'one'] and calls == ['stop']


def test_closed_w1_pump_processes_three_before_scheduled_monitor():
    async def run():
        io, message = receipt_worker()
        io._r01a_standstill_receipt_yield = True
        io._r01a_closed_receipt_batch = True
        io._oracle_deferred_owner_enabled = True
        io.stop_requested = False
        io.abort_requested = None
        io.deadline_ns = 2_000
        io.pump_error = None
        for name in ('safety_executor_error', 'worker_executor_error', 'receipt_executor_error',
                     'control_executor_error', 'backend_status_executor_error', 'oracle_executor_error'):
            setattr(io, name, None)
        io._deliver_r04d_ingress_lifecycle_if_due = lambda: None
        io.check = lambda **kwargs: None
        async def pause(_duration):
            io.stop_requested = True
            await asyncio.sleep(0)
        io.pause = pause
        order = []
        loop = asyncio.get_running_loop()
        def process(msg, wire, received):
            order.append(wire)
            if wire == b'one':
                loop.call_soon(order.append, b'monitor')
        for wire in (b'one', b'two', b'three'):
            io._pending_future_receipts.append((900, 950, process, message(), wire))
        await io._pump()
        assert order == [b'one', b'two', b'three', b'monitor']
        assert io._r01a_closed_receipt_batch_max == 3
        assert not io._pending_future_receipts
    asyncio.run(run())


@pytest.mark.parametrize('disable_ok', [True, False])
def test_closed_w1_batch_activates_only_after_successful_disable(monkeypatch, disable_ok):
    import mecanum_nav_rl.runtime_simulation.b23_runner as runner
    from types import SimpleNamespace
    async def run():
        io = object.__new__(TrainingWorkerIO)
        io._r01a_smoke = True
        io._r01a_standstill_receipt_yield = True
        io._r01a_closed_receipt_batch = False
        adapter = SimpleNamespace(safe_stop_sequence=1, set_policy_hold=lambda _: None,
            try_disable_stream=lambda: disable_ok)
        io.safety = SimpleNamespace(local_training=adapter)
        io.ingress = SimpleNamespace(lifecycle=SimpleNamespace(episode_generation=0),
            _noise_ready=False, observation0_ack=None, last_published_sample_sequence=0)
        async def until(predicate, *, deadline_ns, phase):
            assert not io._r01a_closed_receipt_batch
            if phase == 'SAFE_STOP tick':
                adapter.safe_stop_sequence += 1
                return True
            assert phase == 'freezing reset Safety stream'
            if not predicate():
                raise TimeoutError('disable failed')
            return True
        io.until = until
        async def freeze_admission(*, deadline_ns):
            return None
        io.freeze_admission = freeze_admission
        async def drain(*args, **kwargs):
            assert io._r01a_closed_receipt_batch
            raise RuntimeError('reached drain')
        monkeypatch.setattr(runner, 'drain_final_publication_before_close', drain)
        with pytest.raises(RuntimeError if disable_ok else TimeoutError):
            await io.freeze_zero(deadline_ns=123)
        assert io._r01a_closed_receipt_batch is disable_ok
    asyncio.run(run())


def test_deferred_safe_stop_yields_and_preserves_fifo_when_new_item_arrives():
    io, message = receipt_worker()
    delivered = []

    def process(msg, wire, received):
        delivered.append((wire, received))
        if wire == b'one':
            with io._pending_future_receipts_lock:
                io._pending_future_receipts.append((900, 950, process, message(), b'three'))

    io._pending_future_receipts.extend([
        (900, 950, process, message(), b'one'),
        (900, 950, process, message(), b'two'),
    ])
    assert io._deliver_future_receipts_after_clock(yield_after_safe_stop=True) is True
    assert delivered == [(b'one', 950)]
    assert io._deliver_future_receipts_after_clock(yield_after_safe_stop=True) is True
    assert delivered == [(b'one', 950), (b'two', 950)]
    assert io._deliver_future_receipts_after_clock(yield_after_safe_stop=True) is None
    assert delivered == [(b'one', 950), (b'two', 950), (b'three', 950)]
    assert not io._pending_future_receipts


def test_deferred_future_head_does_not_spin_or_yield():
    io, message = receipt_worker()
    delivered = []
    process = lambda _msg, wire, received: delivered.append((wire, received))
    io._pending_future_receipts.extend([
        (900, 950, process, message(), b'one'),
        (1_100, 950, process, message(), b'two'),
    ])
    assert io._deliver_future_receipts_after_clock(yield_after_safe_stop=True) is None
    assert delivered == [(b'one', 950)] and len(io._pending_future_receipts) == 1
    io.ros_now = lambda: 1_100
    io._deliver_future_receipts_after_clock(yield_after_safe_stop=True)
    assert delivered == [(b'one', 950), (b'two', 950)]


def test_deferred_expired_next_head_fails_before_yield():
    io, message = receipt_worker()
    delivered = []
    process = lambda _msg, wire, _received: delivered.append(wire)
    io._pending_future_receipts.extend([
        (900, 950, process, message(), b'one'),
        (900, 1, process, message(), b'expired'),
    ])
    with pytest.raises(TimeoutError, match='original B1 receipt freshness'):
        io._deliver_future_receipts_after_clock(yield_after_safe_stop=True)
    assert delivered == [b'one'] and len(io._pending_future_receipts) == 1


def test_deferred_policy_head_is_processed_without_new_yield():
    io, message = receipt_worker()
    delivered = []
    policy = message()
    policy.source = policy.SOURCE_POLICY
    process = lambda _msg, wire, _received: delivered.append(wire)
    io._pending_future_receipts.extend([
        (900, 950, process, message(), b'safe'),
        (900, 950, process, policy, b'policy'),
    ])
    assert io._deliver_future_receipts_after_clock(yield_after_safe_stop=True) is None
    assert delivered == [b'safe', b'policy']


def test_deferred_next_callback_exception_preserves_head_and_latch():
    io, message = receipt_worker()
    delivered = []

    def process(_msg, wire, _received):
        if wire == b'two':
            raise ValueError('bad receipt')
        delivered.append(wire)

    io._pending_future_receipts.extend([
        (900, 950, process, message(), b'one'),
        (900, 950, process, message(), b'two'),
    ])
    assert io._deliver_future_receipts_after_clock(yield_after_safe_stop=True) is True
    with pytest.raises(ValueError, match='bad receipt'):
        io._deliver_future_receipts_after_clock(yield_after_safe_stop=True)
    assert delivered == [b'one'] and len(io._pending_future_receipts) == 1
    assert io._future_receipt_dispatch_active is False


def test_default_drain_does_not_inspect_message_source():
    io, _message = receipt_worker()
    delivered = []

    class Opaque:
        @property
        def source(self):
            raise AssertionError('default path must not inspect source')

    process = lambda _msg, wire, _received: delivered.append(wire)
    io._pending_future_receipts.extend([
        (900, 950, process, Opaque(), b'one'),
        (900, 950, process, Opaque(), b'two'),
    ])
    assert io._deliver_future_receipts_after_clock() is None
    assert delivered == [b'one', b'two']


@pytest.mark.parametrize('outcome', ['success', 'error', 'cancel', 'callback_error'])
def test_r01a_scope_closes_before_publish_and_on_every_exit(outcome):
    from mecanum_nav_rl.runtime_simulation.b23_runner import r01a_standstill_freeze_zero

    async def exercise():
        io = object.__new__(TrainingWorkerIO)
        entered = asyncio.Event()
        seen = []
        receipt = object()

        async def freeze_zero(*, deadline_ns, on_receipt_published):
            assert deadline_ns == 123
            seen.append(('inside', io._r01a_standstill_receipt_yield))
            assert not io._r01a_closed_receipt_batch
            entered.set()
            if outcome == 'cancel':
                await asyncio.Event().wait()
            if outcome == 'error':
                raise ValueError('freeze error')
            io._r01a_closed_receipt_batch = True
            on_receipt_published(receipt)
            return receipt

        def published(value):
            assert value is receipt
            assert not io._r01a_closed_receipt_batch
            seen.append(('published', io._r01a_standstill_receipt_yield))
            if outcome == 'callback_error':
                raise RuntimeError('callback error')

        io.freeze_zero = freeze_zero
        task = asyncio.create_task(r01a_standstill_freeze_zero(
            io, deadline_ns=123, on_receipt_published=published))
        await entered.wait()
        if outcome == 'cancel':
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
        elif outcome == 'error':
            with pytest.raises(ValueError, match='freeze error'):
                await task
        elif outcome == 'callback_error':
            with pytest.raises(RuntimeError, match='callback error'):
                await task
        else:
            assert await task is receipt
        assert seen[0] == ('inside', True)
        if outcome in ('success', 'callback_error'):
            assert seen[1] == ('published', False)
        assert io._r01a_standstill_receipt_yield is False
        assert io._r01a_closed_receipt_batch is False

    asyncio.run(exercise())


def test_stopping_pump_after_yield_leaves_pending_receipt_owned():
    async def exercise():
        io, message = receipt_worker()
        io._r01a_standstill_receipt_yield = True
        io._oracle_deferred_owner_enabled = True
        io.stop_requested = False
        io.pump_error = None
        io.pause = asyncio.sleep
        io._deliver_r04d_ingress_lifecycle_if_due = lambda: None
        for name in ('safety_executor_error', 'worker_executor_error', 'receipt_executor_error',
                     'control_executor_error', 'backend_status_executor_error', 'oracle_executor_error'):
            setattr(io, name, None)
        delivered = []

        def process(_msg, wire, _received):
            delivered.append(wire)
            if wire == b'one':
                asyncio.get_running_loop().call_soon(setattr, io, 'stop_requested', True)

        io._pending_future_receipts.extend([
            (900, 950, process, message(), b'one'),
            (900, 950, process, message(), b'two'),
        ])
        await asyncio.wait_for(io._pump(), 1)
        assert delivered == [b'one']
        assert len(io._pending_future_receipts) == 1
        assert io._future_receipt_dispatch_active is False
        assert io._r01a_receipt_yield_count == 1

    asyncio.run(exercise())


def test_pump_latches_later_receipt_error_and_keeps_failed_head():
    async def exercise():
        io, message = receipt_worker()
        io._r01a_standstill_receipt_yield = True
        io._oracle_deferred_owner_enabled = True
        io.stop_requested = False
        io.pump_error = None
        io.pause = asyncio.sleep
        io._deliver_r04d_ingress_lifecycle_if_due = lambda: None
        for name in ('safety_executor_error', 'worker_executor_error', 'receipt_executor_error',
                     'control_executor_error', 'backend_status_executor_error', 'oracle_executor_error'):
            setattr(io, name, None)

        def process(_msg, wire, _received):
            if wire == b'two':
                raise ValueError('second receipt failed')

        io._pending_future_receipts.extend([
            (900, 950, process, message(), b'one'),
            (900, 950, process, message(), b'two'),
        ])
        with pytest.raises(ValueError, match='second receipt failed') as error:
            await asyncio.wait_for(io._pump(), 1)
        assert io.pump_error is error.value
        assert len(io._pending_future_receipts) == 1
        assert io._future_receipt_dispatch_active is False

    asyncio.run(exercise())


def test_busy_ingress_keeps_deferred_head_until_next_pump():
    ingress_fixture = load_fixture('receipt_busy_ingress_fixture', 'test_local_training_ingress.py')
    fixture = ingress_fixture.source.__wrapped__()
    io, _ = receipt_worker()
    io.ingress = fixture.ingress
    io._receipt_max_age_ns = 500_000_000
    io._r01a_smoke = True
    io._r01a_standstill_receipt_yield = True
    io.now = lambda: fixture.clock.steady
    io.ros_now = lambda: fixture.clock.ros
    events = []
    io.emit = lambda event, facts: events.append((event, facts))
    callback = io.observed_callback(FinalIssuedCommandReceipt,
        '/mecanum/final_issued_command', fixture.ingress.on_receipt)
    fixture.clock.ros += 10_000_000
    first, second = fixture.receipt(1), fixture.receipt(2)
    fixture.clock.ros -= 10_000_000
    for msg in (first, second):
        system_ns = time.time_ns()
        callback(serialize_message(msg), {'source_timestamp': system_ns,
                                          'received_timestamp': system_ns})
    assert len(io._pending_future_receipts) == 2
    first, second = [entry[3] for entry in io._pending_future_receipts]
    fixture.clock.ros += 10_000_000
    locked, release = threading.Event(), threading.Event()
    def holder():
        with fixture.ingress.lock:
            locked.set()
            assert release.wait(2)
    thread = threading.Thread(target=holder)
    thread.start()
    try:
        assert locked.wait(1)
        assert io._deliver_future_receipts_after_clock(yield_after_safe_stop=True) is False
        assert [entry[3] for entry in io._pending_future_receipts] == [first, second]
        assert not io._future_receipt_dispatch_active
        assert io._r01a_receipt_ingress_busy_count == 1
        assert not fixture.ingress.receipts
    finally:
        release.set()
        thread.join(2)
    assert not thread.is_alive()
    assert io._deliver_future_receipts_after_clock(yield_after_safe_stop=True) is True
    assert io._deliver_future_receipts_after_clock(yield_after_safe_stop=True) is None
    assert [item.final_publish_sequence for item in fixture.ingress.receipts] == [1, 2]
    assert sum(name == 'RECEIPT_RECEIVED' for name, _ in fixture.events) == 2
    assert sum(name == 'RECEIPT_CLOCK_CATCHUP_DEFERRED' for name, _ in events) == 2


def test_busy_deferred_head_is_rechecked_for_expiry():
    from mecanum_nav_rl.runtime_simulation.local_training_ingress import RECEIPT_INGRESS_BUSY
    io, message = receipt_worker()
    msg = message()
    calls = []
    def busy(*args):
        calls.append(args)
        return RECEIPT_INGRESS_BUSY
    io._pending_future_receipts.append((900, 950, busy, msg, b'wire'))
    assert io._deliver_future_receipts_after_clock(yield_after_safe_stop=True) is False
    io.now = lambda: 2000
    with pytest.raises(TimeoutError, match='original B1 receipt freshness'):
        io._deliver_future_receipts_after_clock(yield_after_safe_stop=True)
    assert len(calls) == 1
    assert io._pending_future_receipts[0][3] is msg
    assert not io._future_receipt_dispatch_active


def test_direct_receipt_preserves_blocking_ingress():
    ingress_fixture = load_fixture('receipt_direct_fixture', 'test_local_training_ingress.py')
    fixture = ingress_fixture.source.__wrapped__()
    attempted, completed = threading.Event(), threading.Event()
    def receive():
        attempted.set()
        fixture.ingress.on_receipt(fixture.receipt(1), received_ns=fixture.clock.steady)
        completed.set()
    with fixture.ingress.lock:
        thread = threading.Thread(target=receive)
        thread.start()
        assert attempted.wait(1)
        assert not completed.wait(.05)
    thread.join(2)
    assert completed.is_set() and not thread.is_alive()
    assert fixture.ingress.receipts[-1].final_publish_sequence == 1


@pytest.mark.parametrize('change', ['same', 'sequence', 'reason', 'stamp_back', 'stamp_future', 'fresh_boundary', 'fresh_inside', 'stale', 'old_invalid', 'barrier', 'pending', 'aba', 'reopen'])
def test_w1_lifecycle_heartbeat_context_guard(change):
    import copy
    ingress_fixture = load_fixture('w1_heartbeat_ingress_fixture', 'test_local_training_ingress.py')
    fixture = ingress_fixture.source.__wrapped__()
    life = fixture.life
    life.episode_generation = life.reset_epoch = life.runtime_generation = 1
    life.sequence = 4
    life.primary_state = life.PRIMARY_ACTIVE
    life.barrier_state = life.BARRIER_NON_READY
    life.barrier_stamp = ingress_fixture.stamp(390_000_000)
    life.header.stamp = ingress_fixture.stamp(200_000_000 if change == 'old_invalid' else (400_000_000 if change in ('fresh_boundary', 'fresh_inside', 'stale') else 600_000_000))
    life.motion_permitted = False
    life.reason = 'RESET_BARRIER'
    fixture.ingress.bind_lifecycle(life)
    fixture.ingress.inhibit()
    fixture.ingress.last_published_sample_sequence = 43
    if change == 'pending':
        fixture.ingress.pending_ack = object()
    io = object.__new__(TrainingWorkerIO)
    io.ingress = fixture.ingress
    io._r01a_smoke = io._r01a_standstill_receipt_yield = True
    io.now = time.monotonic_ns
    io.deadline_ns = io.now() + 1_000_000_000
    io._native_offset = 0
    io.check = lambda **kwargs: None
    io.emit = lambda *_: None
    reads = []
    async def read(**kwargs):
        kwargs['verify_context']()
        reads.append(43)
        return 43
    io._read_native_input_watermark_w1_async = read
    async def run():
        msg = copy.deepcopy(life)
        msg.header.stamp = ingress_fixture.stamp(800_000_000)
        if change == 'sequence':
            msg.sequence += 1
        elif change == 'reason':
            msg.reason = 'OTHER'
        elif change == 'stamp_back':
            msg.header.stamp = ingress_fixture.stamp(500_000_000)
        elif change == 'stamp_future':
            msg.header.stamp = ingress_fixture.stamp(1_100_000_000)
        elif change in ('fresh_boundary', 'fresh_inside', 'stale'):
            msg.header.stamp = ingress_fixture.stamp({'fresh_boundary': 500_000_000,
                'fresh_inside': 500_000_001, 'stale': 499_999_999}[change])
        elif change == 'barrier':
            msg.barrier_stamp = ingress_fixture.stamp(400_000_000)
        def update():
            try:
                fixture.ingress.bind_lifecycle(msg)
            except ValueError:
                assert change == 'barrier'
                return
            if change == 'aba':
                fixture.ingress.inhibit()
                fixture.ingress.pause_admission_publication()
            elif change == 'reopen':
                fixture.ingress.resume_fixture_inhibited_admission()
        asyncio.get_running_loop().call_soon(update)
        if change in ('same', 'fresh_boundary', 'fresh_inside'):
            await io.freeze_admission(deadline_ns=io.deadline_ns)
            assert reads == [43]
            assert io._r01a_w1_equivalent_lifecycle_count == 1
        else:
            with pytest.raises(RuntimeError, match='admission context changed'):
                await io.freeze_admission(deadline_ns=io.deadline_ns)
            assert reads == []
        assert not fixture.ingress.admission_publication_enabled
        assert not fixture.ingress._w1_lifecycle_tracking
    asyncio.run(run())
