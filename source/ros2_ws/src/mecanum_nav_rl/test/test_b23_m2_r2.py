"""Kiểm ngân sách cleanup B2.3 bằng đồng hồ và đầu nhận ngoại tuyến."""
import asyncio
import threading
import time
from types import SimpleNamespace as NS

import pytest

from mecanum_nav_rl.runtime_simulation import b23_runner as runner

S = 10**9


@pytest.mark.parametrize('available', [0, 1, 250_000_000, 2*S, 30*S])
def test_shared_shutdown_join(available):
    clock = [3*S]
    end = clock[0] + available
    waits = []
    worker = runner.TrainingWorkerIO.__new__(runner.TrainingWorkerIO)
    worker.now = lambda: clock[0]
    worker._cleanup_deadline_ns = end
    worker.context = NS(ok=lambda: False)
    worker.nodes = []
    worker.emit = lambda *args: None
    worker.safety = NS()
    worker.executor = None

    def consume(kind, timeout):
        ns = round(timeout*S)
        assert ns == min(S, max(0, end-clock[0]))
        waits.append((kind, ns))
        clock[0] += min(ns, 300_000_000)
        return True

    def thread():
        return NS(ident=1, join=lambda timeout: consume('join', timeout),
                  is_alive=lambda: False)

    for role in ('receipt', 'control', 'backend_status', 'oracle', 'safety'):
        setattr(worker, role+'_executor',
                NS(shutdown=lambda timeout_sec: consume('shutdown', timeout_sec)))
        setattr(worker, role+('_thread' if role == 'safety' else '_executor_thread'), thread())
    worker.worker_executor_thread = thread()
    errors = worker.close_context()
    assert len(waits) == 11
    assert clock[0] <= end
    assert errors == (['context_cleanup_deadline_exhausted'] if clock[0] == end else [])
    print('R2', available, waits)


@pytest.mark.parametrize('available', [0, 5_000_000, 3*S])
def test_worker_join_does_not_renew(available):
    worker = runner.TrainingWorkerIO.__new__(runner.TrainingWorkerIO)
    stamp = [3*S]
    end = stamp[0]+available
    worker.now = lambda: stamp[0]
    worker.worker_executor_stop = threading.Event()
    waits = []

    def join(timeout):
        assert worker.worker_executor_stop.is_set()
        ns = round(timeout*S)
        assert ns == min(S, end-stamp[0])
        waits.append(ns)
        stamp[0] += ns

    worker.worker_executor_thread = NS(join=join, is_alive=lambda: True)
    for _ in range(4):
        assert not worker._stop_worker_executor_thread(deadline_ns=end)
    assert sum(waits) == available and waits[-1] == 0


@pytest.mark.parametrize('remaining', [0, 1_000_000])
def test_cancel_not_acknowledged(remaining):
    async def exercise():
        release = asyncio.Event()

        async def blocked():
            try:
                await release.wait()
            except asyncio.CancelledError:
                await release.wait()
        task = asyncio.create_task(blocked())
        await asyncio.sleep(0)
        try:
            with pytest.raises(TimeoutError, match='not joined'):
                await runner._join_cancelled(task, time.monotonic_ns()+remaining, time.monotonic_ns)
            assert not task.done()
        finally:
            release.set()
            await task
    asyncio.run(exercise())


def test_evidence_gate_close_deadline():
    queue = runner.QueuedRunEvidence(NS(close=lambda: None))
    held, release = threading.Event(), threading.Event()

    def producer():
        with queue._condition:
            held.set()
            release.wait(2)
    owner = threading.Thread(target=producer)
    owner.start()
    try:
        assert held.wait(1)
        with pytest.raises(TimeoutError, match='close exceeded'):
            queue.close(deadline_ns=time.monotonic_ns()+10_000_000)
        assert owner.is_alive() and not queue._closed
    finally:
        release.set()
        owner.join(1)
        queue.close(deadline_ns=time.monotonic_ns()+S)
    assert not queue._thread.is_alive()


@pytest.mark.parametrize('end,limit', [(35, 5), (40, 10), (100, 13)])
def test_active_wait_reserves_stop(tmp_path, monkeypatch, end, limit):
    monkeypatch.setattr(runner, 'time', NS(monotonic_ns=lambda: 3*S))
    window = runner._WorkerCleanupWindow(tmp_path, 'r', 'i', end*S, 3*S)
    window.watch()
    try:
        for _ in range(3):
            assert window.wait_end(99*S) == limit*S
    finally:
        window.close()


@pytest.mark.parametrize('finished', [False, True])
def test_launch_rechecks_stop_reserve(monkeypatch, finished):
    clock = [33*S-1]
    waits = []

    async def wait(tasks, timeout):
        assert len(tasks) == 1 and next(iter(tasks)) is task
        waits.append(timeout)
        clock[0] += round(timeout*S)

    # Task giả có thể đã hoàn tất đúng lúc hết hạn dành cho Worker.
    task = type('Task', (), {'done': lambda self: finished and bool(waits)})()
    monkeypatch.setattr(runner, 'time', NS(monotonic_ns=lambda: clock[0]))
    monkeypatch.setattr(runner, 'asyncio', NS(wait=wait))
    window = NS(wait_end=lambda _: 33*S)
    with pytest.raises(TimeoutError, match='launch interrupted'):
        asyncio.run(runner._wait_owned_launch(task, window, 120*S, asyncio.Event()))
    assert waits == [1/S]


@pytest.mark.parametrize('left', [0, 4_000_000, 90_000_000])
def test_stop_through_context_and_monitor(left):
    clock = [3*S]
    end = clock[0]+left
    order = []
    worker = runner.TrainingWorkerIO.__new__(runner.TrainingWorkerIO)
    worker.now = lambda: clock[0]
    worker.emit = lambda *_: None

    async def inhibit(deadline_ns):
        assert deadline_ns == end
        order.append('inhibit')
        if not left:
            raise TimeoutError('expired')

    def join(timeout):
        assert order == ['inhibit']
        assert stop.is_set()
        assert round(timeout*S) == left
        clock[0] += left
        order.append('join')

    def shutdown(timeout_sec):
        assert timeout_sec == 0
        order.append('shutdown')
        return True

    stop = threading.Event()
    worker.control = NS(inhibit=inhibit, cancel_pending_calls=lambda: None, owned_calls=[])
    worker._r07b_cleanup_control = None
    worker.safety = NS(local_training=NS(set_policy_hold=lambda _: None,
                                        set_stream_enabled=lambda _: None),
                       _stop_local_training_liveness_monitor=lambda: pytest.fail('join 100 ms'),
                       _local_training_liveness_stop=stop,
                       _local_training_liveness_thread=NS(join=join, is_alive=lambda: True))
    worker.ingress = NS(inhibit=lambda: None, pause_admission_publication=lambda: None)
    worker.context = NS(ok=lambda: False)
    worker.nodes, worker.subscriptions, worker.calls = [], [], []
    worker.executor = worker.pump_task = worker.safety_thread = None
    worker.safety_executor = NS(shutdown=shutdown)
    assert not asyncio.run(worker.stop(deadline_ns=end))
    assert order == ['inhibit', 'join', 'shutdown']
    assert clock[0] == end
    assert 'safety_liveness_monitor_not_joined' in worker.cleanup_errors
    assert 'context_cleanup_deadline_exhausted' in worker.cleanup_errors
