"""Kiểm thử cô lập lịch backend R01a, không tạo ROS context."""
import asyncio
import contextlib
from dataclasses import replace
from functools import partial
import threading
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock

import pytest
from rclpy.executors import TimeoutException
from mecanum_nav_rl.runtime_simulation import b23_runner as runner
from mecanum_nav_rl.simulation import local_training_reset as reset_module
from mecanum_nav_rl.simulation.local_training_io import validate_dual_clock_freshness
import test_local_training_ingress as ingress
import test_local_training_reset as resets


MS = 1_000_000


class Pump:
    """Các đồng hồ chỉ tiến theo dữ liệu giả, callback dùng hàm batch thật."""

    def __init__(self, patch, cost=2*MS):
        self.stop = threading.Event()
        self.scope = runner._R01aBackendScope()
        self.now = 0
        self.cpu = 0
        self.cost = cost
        self.waits = []
        self.done = []
        self.yields = []
        self.probes = []
        self.cycles = []
        self.timeout = set()
        self.error = RuntimeError('lỗi thử nghiệm')
        self.fail = None
        self.hook = lambda stage: None
        self.deliver = lambda index: None
        self.wait = lambda index: 10 if index in self.timeout else 0
        self.worker = lambda: None
        clock = NS(monotonic_ns=lambda: self.now, thread_time_ns=lambda: self.cpu)
        patch.setattr(runner, 'time', clock)
        patch.setattr(runner, 'spin_ready_callback_batch',
                      partial(runner.spin_ready_callback_batch, now_ns=clock.monotonic_ns))

    def stage(self, stage):
        self.hook(stage)
        if stage == self.fail:
            raise self.error

    def wait_for_ready_callbacks(self, *, timeout_sec):
        assert timeout_sec == .010 and len(self.waits) < 512
        index = len(self.waits)
        self.waits.append(self.now)
        self.stage('wait')
        self.now += self.wait(index)
        if index in self.timeout:
            raise TimeoutException()
        pump = self

        class Handler:
            def __call__(self):
                pump.stage('handler')
                pump.deliver(index)
                pump.now += pump.cost
                pump.cpu += pump.cost

            def exception(self):
                return pump.error if pump.fail == 'exception' else None

            def result(self):
                pump.stage('result')
                pump.done.append(index)

        return Handler(), None, None

    def observe(self, facts):
        self.cycles.append(facts)
        self.stage('observer')

    def release(self, delay):
        assert delay == 0
        self.yields.append(len(self.done))
        self.worker()
        self.stage('yield')

    def run(self, *, active=True, probe=False, limit=1, **kwargs):
        def release(delay):
            self.release(delay)
            if len(self.yields) == limit:
                self.stop.set()

        trace = NS(active=lambda: True, record=lambda event, **kw: self.probes.append(event))
        with self.scope.measurement() if active else contextlib.nullcontext():
            runner.spin_backend_status_executor_until_stopped(
                self, self.stop, reset_scope=self.scope, cycle_observer=self.observe,
                diagnostic_threshold_ns=1, yield_fn=release,
                dispatch_probe=trace if probe else None, **kwargs)


@pytest.mark.parametrize('ns,expected', [(9_999_999, 2), (10_000_000, 1), (10_000_001, 1)])
def test_diagnostics_in_budget(monkeypatch, ns, expected):
    p = Pump(monkeypatch)

    def delay(stage):
        if stage == 'observer':
            p.now += ns - p.cost

    p.hook = delay
    p.run()
    assert p.yields == [expected]
    assert [c['wait_calls'] for c in p.cycles] == [1]*expected


@pytest.mark.parametrize('timeout,cost,expected,waits', [
    ({0}, 2*MS, [0, 2], [1, 1, 1]),
    ({1}, MS, [1, 5], [2, 2, 2]),
    ({1}, 2*MS, [1, 3], [1, 1, 1, 1]),
    (set(), 100, [128, 256], [64]*4),
    (set(), MS, [4, 8], [2]*4),
    (set(), 20*MS, [1, 2], [1, 1]),
])
def test_wait_count_cap_budget_and_chain(monkeypatch, timeout, cost, expected, waits):
    p = Pump(monkeypatch, cost)
    p.timeout = timeout
    p.run(limit=2, probe=True)
    assert p.yields == expected
    assert [c['wait_calls'] for c in p.cycles] == waits
    assert p.probes.count('backend_wait_timeout') == len(timeout)
    assert p.probes.count('backend_batch_yield') == 2
    assert p.probes.count('backend_ready_dispatch') == expected[-1]
    assert p.done == [i for i in range(sum(waits)) if i not in timeout]


@pytest.mark.parametrize('when', ['before', 'wait', 'handler', 'result', 'observer', 'between', 'yield'])
def test_stop_does_not_preempt_or_admit_next(monkeypatch, when):
    p = Pump(monkeypatch)
    if when == 'before':
        p.stop.set()
    p.hook = lambda stage: p.stop.set() if stage == when else None
    original = p.scope.current

    def snapshot():
        token = original()
        if when == 'between' and p.cycles:
            p.stop.set()
        return token

    p.scope.current = snapshot
    p.run(probe=True)
    assert len(p.done) == (0 if when == 'before' else 2 if when == 'yield' else 1)
    assert len(p.waits) == len(p.done)
    assert p.probes.count('backend_batch_yield') == int(when == 'yield')


@pytest.mark.parametrize('stage', ['wait', 'handler', 'exception', 'result', 'observer'])
def test_worker_latches_original_fault(monkeypatch, stage):
    p = Pump(monkeypatch, 21*MS)
    p.fail = stage
    io = object.__new__(runner.TrainingWorkerIO)
    io.backend_status_executor = p
    io.backend_status_executor_stop = p.stop
    io._backend_reset_scope = p.scope
    io.emit = lambda name, facts: p.observe(facts)
    with p.scope.measurement():
        io._spin_backend_status_executor()
    assert io.backend_status_executor_error is p.error
    assert len(p.waits) == 1 and p.scope.current() is None


@pytest.mark.parametrize('transition', ['enter', 'exit', 'replace', 'after_decision'])
def test_cross_thread_scope_boundary(monkeypatch, transition):
    p = Pump(monkeypatch)
    reached, resume = threading.Event(), threading.Event()
    original = p.scope.current
    reads = []

    def snapshot():
        if p.cycles:
            reads.append(1)
            if len(reads) == (2 if transition == 'after_decision' else 1):
                reached.set()
                assert resume.wait(2)
        return original()

    def hook(stage):
        if stage == 'observer' and transition == 'enter':
            reached.set()
            assert resume.wait(2)

    p.hook = hook
    p.scope.current = snapshot
    errors = []

    def work():
        try:
            p.run(active=False)
        except BaseException as error:
            errors.append(error)

    with contextlib.ExitStack() as stack:
        if transition != 'enter':
            stack.enter_context(p.scope.measurement())
        thread = threading.Thread(target=work)
        thread.start()
        try:
            assert reached.wait(2)
            stack.close()
            if transition != 'exit':
                stack.enter_context(p.scope.measurement())
        finally:
            resume.set()
            thread.join(3)
        assert not thread.is_alive() and not errors
        assert p.yields == [1]


@pytest.mark.parametrize('mode', ['R01a', 'R08', 'R01b'])
@pytest.mark.parametrize('outcome', ['return', 'raise', 'cancel', 'measurement_error'])
def test_reset_episode_scope(monkeypatch, mode, outcome):
    async def scenario():
        io = object.__new__(runner.TrainingWorkerIO)
        io._r01a_smoke = mode == 'R01a'
        io._backend_reset_scope = runner._R01aBackendScope()
        io.now = lambda: MS
        io.ros_now = io.now
        io.deadline_ns = 20_000*MS
        io.emit = lambda *args: None
        io.safety = NS(local_training=NS(set_stream_enabled=lambda value: None))
        io.freeze_zero = AsyncMock(return_value=NS(final_publish_sequence=1,
            source_sequence=1, applied_sim_stamp_ns=MS))
        io.reset_lifecycle_and_bind = AsyncMock(return_value=(NS(reset_epoch=2,
            episode_generation=1, runtime_generation=3, barrier_stamp=ingress.stamp(MS)), None))
        io.ingress = NS(_noise_ready=True, inhibit=lambda: None, profile={'oracle_max_age_ms':250})
        io.until = AsyncMock()
        io.descriptor = dict(session_id='test', config_hash='a'*64, backend_instance_id=22)
        io.final = NS(publisher_instance_id=55)
        io.safe_stop_source_id = 44
        io.pause = asyncio.sleep
        io.set_entity_pose = AsyncMock()
        monkeypatch.setattr(runner, 'drain_policy_before_safe_stop', AsyncMock())
        monkeypatch.setattr(runner, 'ingress_physics_pair_snapshot', lambda _: [NS(iteration=96)])
        monkeypatch.setattr(reset_module, 'LocalTrainingResetAdapter', lambda *a, **kw: None)
        entered = asyncio.Event()
        tokens = []

        def measurements(**kw):
            tokens.append(io._backend_reset_scope.current())
            assert (tokens[-1] is not None) == io._r01a_smoke
            if outcome == 'measurement_error':
                raise ValueError('đo')
            return ()

        async def handoff(*args, **kw):
            assert io._backend_reset_scope.current() is tokens[-1]
            entered.set()
            if outcome == 'cancel':
                await asyncio.Future()
            if outcome == 'raise':
                raise ValueError('đo')
            return NS()

        async def lifecycle(**kw):
            assert io._backend_reset_scope.current() is None
            raise LookupError('L2')

        io.measurements = measurements
        io.lifecycle_event = lifecycle
        monkeypatch.setattr(runner, 'execute_reset_with_bounded_thread_handoff', handoff)
        for _ in range(2):
            entered.clear()
            task = asyncio.create_task(io.reset_episode(None, seed=1, target=None))
            if outcome == 'cancel':
                await asyncio.wait_for(entered.wait(), 1)
                task.cancel()
            with pytest.raises({'cancel': asyncio.CancelledError, 'return': LookupError}.get(
                    outcome, ValueError)):
                await task
            assert io._backend_reset_scope.current() is None
            assert not any(t.get_name() == 'b23-w1-native-pause-dispatch'
                           for t in asyncio.all_tasks())
        assert len(tokens) == 2
        if io._r01a_smoke:
            assert tokens[0] is not tokens[1]

    asyncio.run(scenario())


def applied_status(f):
    status = f.backend(iteration=97, sequence=97)
    status.applied_receipt_valid = True
    status.applied_final_publisher_instance_id = 55
    status.applied_final_publish_sequence = 34
    status.applied_physics_iteration = 97
    status.applied_sim_stamp = ingress.stamp(f.clock.ros)
    return status


@pytest.mark.parametrize('receipt_first', [True, False])
def test_probe_parity_original_application_and_next_measurement(monkeypatch, receipt_first):
    def collect(patch, probe):
        p = Pump(patch)
        f = ingress.source.__wrapped__()
        received = f.clock.steady
        from mecanum_nav_rl.runtime_simulation import local_training_ingress as module
        wire = f.receipt(34)
        encode = module.serialize_message
        cdr = bytes(encode(wire))
        def replay(ns=None):
            assert module.deserialize_message(cdr, type(wire)) == wire
            return f.ingress._on_receipt_wire(wire, cdr,
                received_ns=f.clock.steady if ns is None else ns)

        notified = []
        receipts = []
        f.ingress.application_ready_callback = lambda key, ns: notified.append((key, ns))
        if receipt_first:
            receipts.append(replay())

        def deliver(i):
            if i:
                f.advance()
            f.ingress.on_ground_truth(f.gt())
            status = applied_status(f) if not i else f.backend(iteration=98, sequence=98)
            f.ingress.on_backend(status, received_steady_ns=f.clock.steady)
            if i and not receipt_first:
                receipts.append(replay(received+1))

        p.deliver = deliver
        p.run(probe=probe)
        assert p.probes == (['backend_ready_dispatch']*2 + ['backend_batch_yield'] if probe else [])
        assert p.done == [0, 1] and p.yields == [2]
        assert replay() is None
        assert f.ingress._receipt_bytes[34] == cdr
        fact = f.ingress.application_for_receipt(receipts[0])
        assert fact['received_ns'] == received
        assert fact['state'].applied_physics_iteration == 97
        assert fact['state'].applied_final_publish_sequence == 34
        assert notified == [(34, received)]
        pairs = [(s.iteration, s.backend_received_steady_ns) for s in f.ingress.physics_pairs]
        assert pairs == [(97, received), (98, received+10*MS)]
        return pairs, notified, fact['received_ns'], fact['state'], receipts[0].received_steady_ns

    with monkeypatch.context() as first:
        baseline = collect(first, False)
    with monkeypatch.context() as second:
        assert collect(second, True) == baseline


@pytest.mark.parametrize('change', ['publisher', 'override', 'reorder', 'receipt_order', 'replay'])
def test_no_application_repair(change):
    f = ingress.source.__wrapped__()
    msg = applied_status(f)
    f.ingress.on_receipt(f.receipt(34))
    if change == 'publisher':
        msg.applied_final_publisher_instance_id = 56
    elif change == 'override':
        msg.local_zero_override = True
    elif change == 'reorder':
        f.ingress.on_backend(f.backend(iteration=98, sequence=98))
    elif change == 'replay':
        f.ingress.on_backend(msg)
        f.advance()
        f.ingress.on_backend(msg)
        assert f.ingress._application_received_ns[34] == f.clock.steady-10*MS
        msg.status_sequence += 1
    with pytest.raises(ValueError, match='identity|override|replay|order|more than once'):
        if change == 'receipt_order':
            f.ingress.on_receipt(f.receipt(33))
        else:
            f.ingress.on_backend(msg)


@pytest.mark.parametrize('field,ms', [('backend_status_receive_age_ms', 200), ('oracle_max_age_ms', 250)])
@pytest.mark.parametrize('clock', ['ros', 'steady'])
@pytest.mark.parametrize('offset', [-1, 0, 1])
def test_dual_clock_validator(field, ms, clock, offset):
    # Đối chiếu validator chung. Backend B1 chỉ áp trần 200 ms cho receive steady.
    f = ingress.source.__wrapped__()
    assert f.ingress.profile[field] == ms
    age = ms*MS + offset
    with pytest.raises(ValueError, match='exceeds') if offset > 0 else contextlib.nullcontext():
        validate_dual_clock_freshness(source_ros_ns=0, receive_steady_ns=0,
            now_ros_ns=age if clock == 'ros' else 0,
            now_steady_ns=age if clock == 'steady' else 0, max_age_ns=ms*MS)


@pytest.mark.parametrize('offset', [-1, 0, 1])
def test_backend_b1_receive_boundary(offset):
    f = ingress.source.__wrapped__()
    chain = ingress.b1_runtime_chain(f)
    pair, = f.ingress.physics_pairs_at(chain.cutoff)
    f.clock.steady = pair.backend_received_steady_ns + 200*MS + offset
    with (pytest.raises(ingress.B1SnapshotPending, match='backend state receive age')
          if offset > 0 else contextlib.nullcontext()):
        assert chain.b1._joined(chain.cutoff)['pair'].iteration == pair.iteration


@pytest.mark.parametrize('clock', ['steady', 'ros'])
@pytest.mark.parametrize('age', [250*MS-1, 250*MS, 250*MS+1, -1])
def test_oracle_reset_age(clock, age):
    c = resets.ResetStreamClock()
    adapter = resets.stream_reset_adapter(c, resets.Services(), [])
    adapter._oracle_max_age_ns = ingress.source.__wrapped__().ingress.profile['oracle_max_age_ms']*MS
    stamp = c.ros_ns - (age if clock == 'ros' else 0)
    sample = replace(resets._measurement(98, stamp), receive_steady_ns=c.ns,
                     oracle_receive_steady_ns=c.ns-(age if clock == 'steady' else 0),
                     oracle_stamp_ns=stamp)
    with (pytest.raises(ValueError, match='oracle') if age < 0 or age > 250*MS
          else contextlib.nullcontext()):
        adapter._validate_identity_and_freshness([sample], after_steady_s=0)


@pytest.mark.parametrize('age', [100*MS-1, 100*MS, 100*MS+1, -1])
def test_w1_age(age):
    c = resets.ResetStreamClock()
    adapter = resets.stream_reset_adapter(c, resets.Services(), [])
    fact = replace(c.zero(), receive_steady_ns=c.ns-age, applied_physics_iteration=97,
                   final_publish_sequence=34, applied_final_publish_sequence=34)
    with (pytest.raises(ValueError, match='stale or future') if age < 0 or age > 100*MS
          else contextlib.nullcontext()):
        adapter._validate_applied_zero_receipt(fact)


def test_fresh_application_does_not_renew_expired_gate():
    io = object.__new__(runner.TrainingWorkerIO)
    io._r01a_smoke = True
    ns = [1_099_999_999]
    io.now = lambda: ns[0]
    io.emit = lambda *args: None
    io.until = AsyncMock(return_value={'fields':dict(accepted_receive_steady_ns='1000000000',
                                                      steady_ns='1010000000')})
    f = ingress.source.__wrapped__()

    async def lookup(predicate, *, deadline_ns, phase):
        assert deadline_ns == 1_100_000_000
        ns[0] += 2
        return dict(state=applied_status(f), received_ns=ns[0]-MS)

    io.until_backend_application = lookup
    io.control = NS(transact=AsyncMock())
    with pytest.raises(TimeoutError, match='application exceeded zero watchdog freshness'):
        asyncio.run(io.dispatch_w1_pause_after_native_acceptance(
            f.receipt(34), deadline_ns=2_000_000_000, published_ns=990_000_000))
    io.control.transact.assert_not_awaited()


@pytest.mark.parametrize('change', ['none', 'motion', 'gap', 'short'])
def test_uninterrupted_standstill(change):
    samples = resets._samples()
    if change == 'motion':
        samples[10] = replace(samples[10], linear_xyz_mps=(0., .011, 0.))
    if change == 'gap':
        samples[10] = replace(samples[10], iteration=12)
    if change == 'short':
        samples.pop()
    with pytest.raises(ValueError) if change != 'none' else contextlib.nullcontext():
        reset_module.LocalTrainingResetAdapter.validate_standstill_window(samples)


@pytest.mark.parametrize('burst', [False, True])
def test_fifo_and_competing_executors(monkeypatch, burst):
    # Nguồn độc lập với lịch chạy. Mỗi lần nhường mở một lượt cho các executor khác.
    arrivals = [(i//4*40 if burst else i*10)*MS for i in range(40)]

    def simulate(patch, active):
        p = Pump(patch, cost=4*MS)
        backlog, lateness = [], []
        ready = {'oracle': arrivals, 'Safety': list(range(0, arrivals[-1]+1, 20*MS)),
                 'receipt': list(range(0, arrivals[-1]+1, 30*MS))}
        served = {name: [] for name in ready}

        def deliver(i):
            assert arrivals[i] <= p.now
            backlog.append(sum(t <= p.now for t in arrivals)-i)
            lateness.append(p.now-arrivals[i])

        def worker():
            for name, source in ready.items():
                rows = served[name]
                while len(rows) < len(source) and source[len(rows)] <= p.now:
                    rows.append(p.now-source[len(rows)])
            p.now += 9*MS

        p.deliver = deliver
        p.worker = worker
        p.hook = lambda stage: p.stop.set() if stage == 'yield' and len(p.done) == 40 else None
        # Không cho wait giả vượt timeout 10 ms khi chờ burst kế tiếp.
        def wait(index):
            if len(p.done) == len(arrivals):
                p.timeout.add(index)
                return 10*MS
            gap = max(0, arrivals[len(p.done)]-p.now)
            if gap > 10*MS:
                p.timeout.add(index)
            return min(gap, 10*MS)

        p.wait = wait
        p.deliver = lambda _: deliver(len(p.done))
        p.run(active=active, limit=100)
        assert len(p.done) == len(arrivals)
        assert p.done == [i for i in range(len(p.waits)) if i not in p.timeout]
        assert all(0 <= b-a <= (2 if active else 1)
                   for a, b in zip([0]+p.yields, p.yields))
        assert all(len(served[name]) == len(source) for name, source in ready.items())
        return dict(max_lag=max(lateness), backlog=max(backlog), yields=len(p.yields),
                    first={k:v[0] for k,v in served.items()},
                    worst={k:max(v) for k,v in served.items()})

    with monkeypatch.context() as first:
        old = simulate(first, False)
    with monkeypatch.context() as second:
        new = simulate(second, True)
    print('burst', burst, 'mặc định', old, 'R01a', new)
    assert new['max_lag'] < old['max_lag'] and new['backlog'] < old['backlog']
    assert all(new['first'][name] > old['first'][name] for name in old['first'])


def test_slow_second_handler_can_delay_safety(monkeypatch):
    p = Pump(monkeypatch)
    p.deliver = lambda index: setattr(p, 'cost', (3 if index == 0 else 23)*MS)
    p.run()
    assert p.yields == [2] and p.now == 26*MS


def test_continuous_pairs_across_chain(monkeypatch):
    p = Pump(monkeypatch)
    f = ingress.source.__wrapped__()
    pairs = []
    f.ingress.physics_pair_ready_callback = lambda i, stamp: pairs.append((i, stamp))

    def deliver(i):
        if i:
            f.advance()
        f.ingress.on_ground_truth(f.gt())
        f.ingress.on_backend(f.backend(iteration=77+i, sequence=77+i))

    p.deliver = deliver
    p.timeout = {21}
    p.run(limit=11)
    assert p.yields == list(range(2, 21, 2))+[21]
    assert pairs == [(77+i, 1_000_000_000+i*10*MS) for i in range(21)]
    assert pairs == [(item.iteration, item.stamp_ns) for item in f.ingress.physics_pairs]


@pytest.mark.parametrize('point', ['before_grant', 'after_grant', 'in_wait'])
@pytest.mark.parametrize('change', ['replace', 'close', 'stop', 'delay'])
def test_r2_second_wait_race(monkeypatch, point, change):
    p = Pump(monkeypatch, 3*MS)
    reached, resume = threading.Event(), threading.Event()
    original = p.scope.allow_wait
    grants, errors = [], []

    def pause():
        reached.set()
        assert resume.wait(3)

    def check(token, event, started=None):
        if started is None:
            return original(token, event)
        if not grants and point == 'before_grant':
            pause()
        grants.append(original(token, event, started))
        if len(grants) == 1 and point == 'after_grant':
            pause()
        return grants[-1]

    def hook(stage):
        if point == 'in_wait' and stage == 'wait' and len(p.waits) == 2:
            pause()

    def work():
        try:
            p.run(active=False, probe=True)
        except BaseException as error:
            errors.append(error)

    p.scope.allow_wait = check
    p.hook = hook
    with contextlib.ExitStack() as stack:
        stack.enter_context(p.scope.measurement())
        thread = threading.Thread(target=work)
        thread.start()
        try:
            assert reached.wait(2)
            if change == 'stop':
                p.stop.set()
            elif change == 'delay':
                assert p.now == 3*MS
                p.now += 11*MS
            else:
                stack.close()
                if change == 'replace':
                    stack.enter_context(p.scope.measurement())
        finally:
            resume.set()
            thread.join(4)
        assert not thread.is_alive() and not errors
        expected = {'before_grant': [False], 'after_grant': [True, False],
                    'in_wait': [True, True]}[point]
        if point == 'after_grant' and change == 'stop':
            expected = [True]
        assert grants == expected
        assert p.waits == ([0, 3*MS] if point == 'in_wait' else [0])
        assert p.done == list(range(len(p.waits)))
        assert p.yields == ([] if change == 'stop' else [len(p.done)])
        assert p.probes.count('backend_ready_dispatch') == len(p.done)
    assert p.scope.current() is None


@pytest.mark.parametrize('delay', [9_999_999, 10_000_000, 10_000_001])
def test_r2_last_check_after_diagnostics(monkeypatch, delay):
    p = Pump(monkeypatch, 3*MS)
    original = p.scope.allow_wait
    calls = []

    def check(token, event, started=None):
        ok = original(token, event, started)
        if started is not None:
            calls.append(ok)
            if len(calls) == 1:
                p.now = delay
        return ok

    def clock():
        if p.scope._lock.locked():
            samples.append(p.now)
        return p.now

    samples = []
    runner.time.monotonic_ns = clock
    p.scope.allow_wait = check
    p.run()
    assert samples == [3*MS, delay]
    assert calls == [True, delay < 10*MS]
    assert p.waits == ([0, delay] if delay < 10*MS else [0])


@pytest.mark.parametrize('when', ['handler', 'wait', 'result'])
def test_r2_short_handler_stop(monkeypatch, when):
    p = Pump(monkeypatch, MS)
    p.hook = lambda stage: p.stop.set() if stage == when else None
    p.run(probe=True)
    assert p.done == [0] and p.waits == [0] and p.now == MS
    assert not p.yields and p.probes == ['backend_ready_dispatch']


@pytest.mark.parametrize('stage', ['wait', 'handler', 'exception', 'result', 'observer'])
def test_r2_second_batch_error(monkeypatch, stage):
    p = Pump(monkeypatch, 3*MS)
    p.hook = lambda name: setattr(p, 'fail', stage) if len(p.waits) == 2 else None
    with pytest.raises(RuntimeError) as exc:
        p.run()
    assert exc.value is p.error and p.scope.current() is None
    assert p.waits == [0, 3*MS] and not p.yields


def test_r2_second_wait_and_long_handler(monkeypatch):
    p = Pump(monkeypatch, 3*MS)
    p.wait = lambda index: 9*MS if index else 0
    p.deliver = lambda index: setattr(p, 'cost', (23 if index else 3)*MS)
    p.run()
    assert p.waits == [0, 3*MS] and p.done == [0, 1] and p.yields == [2]
    assert p.now == 35*MS and p.cpu == 26*MS


@pytest.mark.parametrize('phase', [1, 7, 13])
@pytest.mark.parametrize('active', [False, True])
def test_r2_shifted_bursts_with_jitter(monkeypatch, phase, active):
    # Mô hình phục vụ tuần tự lúc yield, không suy ra lịch của thread thật.
    p = Pump(monkeypatch)
    arrivals = [(phase + 40*(i//4) + (0, 1, 3, 4)[i % 4])*MS for i in range(40)]
    pending = [(start*MS, name, cost) for name, step, shift, cost in (
        ('Safety', 20, 0, 900_000), ('oracle', 10, 3, 600_000),
        ('receipt', 30, 6, 300_000)) for start in range(shift, 370, step)]
    pending.sort()
    lags = {name: [] for name in ('Safety', 'oracle', 'receipt', 'backend')}

    def wait(i):
        gap = arrivals[len(p.done)]-p.now if len(p.done) < 40 else 11*MS
        if gap > 10*MS:
            p.timeout.add(i)
        return max(0, min(gap, 10*MS))

    def deliver(i):
        j = len(p.done)
        lags['backend'].append(p.now-arrivals[j])
        p.cost = (3, 4, 6, 2, 5)[j % 5]*MS

    def worker():
        while pending and pending[0][0] <= p.now:
            due, name, cost = pending.pop(0)
            lags[name].append(p.now-due)
            p.now += cost
        if len(p.done) == 40 and not pending:
            p.stop.set()

    p.wait, p.deliver, p.worker = wait, deliver, worker
    p.run(active=active, limit=120)
    assert not pending and len(p.done) == 40
    assert p.done == [i for i in range(len(p.waits)) if i not in p.timeout]
    assert all(0 <= b-a <= 1+active for a, b in zip([0]+p.yields, p.yields))
    assert all(min(rows) >= 0 for rows in lags.values())
    print('R2 phase', phase, active, {k: (len(v), max(v)) for k, v in lags.items()})


@pytest.mark.parametrize('delta', [-1, 0, 1])
def test_r2_pause_deadline(monkeypatch, delta):
    # Mô hình điều kiện native đối chiếu source, gọi trực tiếp gate phía Python.
    gate = 19_644_081_406_751
    a97 = 19_644_090_807_639
    end = gate + 100*MS
    now = end + delta
    assert end-a97 == 90_599_112
    for ingress_limit in (end-1, end, end+1):
        deadline = min(ingress_limit, end)
        assert (deadline <= now) == (now >= deadline) == (delta >= 0 or ingress_limit < end)
    f = ingress.source.__wrapped__()
    io = object.__new__(runner.TrainingWorkerIO)
    io._r01a_smoke = True
    io.now = lambda: now
    io.ros_now = lambda: f.clock.ros
    io.emit = lambda *args: None
    io.control = NS(transact=AsyncMock())
    io.until = AsyncMock(side_effect=[{'fields': dict(accepted_receive_steady_ns=str(gate),
        steady_ns=str(a97))}, f.clock.ros])
    io.until_backend_application = AsyncMock(return_value=dict(
        state=applied_status(f), received_ns=a97))
    reason = 'acceptance exceeded' if delta > 0 else 'no remaining budget'
    with pytest.raises(TimeoutError, match=reason):
        asyncio.run(io.dispatch_w1_pause_after_native_acceptance(
            f.receipt(34), deadline_ns=end+1000*MS, published_ns=gate-MS))
    io.control.transact.assert_not_awaited()
