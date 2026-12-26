"""R01a retry snapshot while a producer owns the ingress lock."""
import asyncio
import inspect
import threading
import time
from types import SimpleNamespace

import pytest
from mecanum_nav_rl.runtime_simulation import b23_runner


def test_reset_pair_snapshot_yields_to_loop_while_producer_holds_lock():
    lock = threading.RLock()
    held, release = threading.Event(), threading.Event()
    def producer():
        with lock:
            held.set()
            assert release.wait(2)
    thread = threading.Thread(target=producer)
    thread.start()
    assert held.wait(1)
    fallback = threading.Timer(.2, release.set)
    fallback.start()
    observed = []
    pair = SimpleNamespace(iteration=1, stamp_ns=10)
    ingress = SimpleNamespace(lock=lock, physics_pairs=[pair])
    io = object.__new__(b23_runner.TrainingWorkerIO)
    io.now = time.monotonic_ns
    io.deadline_ns = time.monotonic_ns()+2_000_000_000
    io.check = lambda **kwargs: None
    io.emit = lambda *args: None
    io.pause = asyncio.sleep
    async def run():
        io._physics_pair_event = asyncio.Event()
        loop = asyncio.get_running_loop()
        loop.call_soon(lambda: (observed.append(not release.is_set()), release.set()))
        kwargs = ({'nonblocking':True} if 'nonblocking' in
            inspect.signature(b23_runner.reset_physics_pair_snapshot).parameters else {})
        def predicate():
            pairs = b23_runner.reset_physics_pair_snapshot(
                ingress, now_ns=io.now, emit=io.emit, profile={'captured':True}, **kwargs)
            return pairs[0] if pairs else None
        return await io.until(predicate, deadline_ns=io.deadline_ns, phase='fresh reset physics pair')
    try:
        result = asyncio.run(run())
    finally:
        release.set(); thread.join(2); fallback.cancel(); fallback.join()
    assert not thread.is_alive()
    assert observed == [True], 'event loop did not progress while producer held ingress lock'
    assert result is pair


@pytest.mark.parametrize('mode', ['timeout', 'cancel'])
def test_busy_reset_snapshot_preserves_deadline_and_cancel(mode):
    lock = threading.RLock()
    held, release = threading.Event(), threading.Event()
    def producer():
        with lock:
            held.set()
            assert release.wait(2)
    thread = threading.Thread(target=producer)
    thread.start(); assert held.wait(1)
    class NoReadWhileBusy:
        def __iter__(self):
            pytest.fail('must not read physics deque without the producer lock')
    ingress = SimpleNamespace(lock=lock, physics_pairs=NoReadWhileBusy())
    io = object.__new__(b23_runner.TrainingWorkerIO)
    io.now = time.monotonic_ns
    io.deadline_ns = io.now() + 30_000_000
    io.check = lambda **kwargs: None
    io.emit = lambda *args: None
    io.pause = asyncio.sleep
    async def run():
        io._physics_pair_event = asyncio.Event()
        task = asyncio.create_task(io.until(lambda: b23_runner.reset_physics_pair_snapshot(
            ingress, now_ns=io.now, emit=io.emit, profile={}, nonblocking=True),
            deadline_ns=io.deadline_ns, phase='fresh reset physics pair'))
        if mode == 'cancel':
            await asyncio.sleep(.005)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
        else:
            with pytest.raises(TimeoutError, match='fresh reset physics pair'):
                await task
        assert io._physics_pair_waiters == 0
    try:
        asyncio.run(run())
    finally:
        release.set(); thread.join(2)
    assert not thread.is_alive()


def test_nonblocking_snapshot_returns_same_locked_order_and_errors():
    lock = threading.RLock()
    ingress = SimpleNamespace(lock=lock, physics_pairs=[3, 1, 2])
    now = time.monotonic_ns
    emit = lambda *args: None
    assert b23_runner.reset_physics_pair_snapshot(
        ingress, now_ns=now, emit=emit, profile={}, nonblocking=True) == (3, 1, 2)
    class Broken:
        def __iter__(self):
            raise ValueError('broken snapshot')
    ingress.physics_pairs = Broken()
    with pytest.raises(ValueError, match='broken snapshot'):
        b23_runner.reset_physics_pair_snapshot(
            ingress, now_ns=now, emit=emit, profile={}, nonblocking=True)
    acquired = []
    def other_thread():
        ok = lock.acquire(blocking=False)
        acquired.append(ok)
        if ok:
            lock.release()
    thread = threading.Thread(target=other_thread)
    thread.start(); thread.join(1)
    assert not thread.is_alive() and acquired == [True]
