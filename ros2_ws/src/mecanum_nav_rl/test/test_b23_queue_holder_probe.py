import threading
import time

import pytest

from mecanum_nav_rl.runtime_simulation import b23_runner as runner


class Sink:
    def __init__(self):
        self.events = []
    def record(self, event, facts, **kwargs):
        self.events.append((event, facts))
    def sync(self):
        pass
    def close(self):
        pass


def test_holder_probe_contention_tracks_real_acquisition_and_release():
    probe = runner.BoundedQueueHolderProbe(capacity=16)
    sink = Sink()
    queue = runner.QueuedRunEvidence(sink, capacity=8, holder_probe=probe)
    entered = threading.Event()
    release = threading.Event()
    original = queue._queue.put_nowait
    def put(item):
        if item[1] == 'A':
            entered.set()
            assert release.wait(1)
        return original(item)
    queue._queue.put_nowait = put
    probe.open()
    a = threading.Thread(target=lambda: queue.record('A', {'n': 1}))
    b = threading.Thread(target=lambda: queue.record('B', {'n': 2}))
    a.start()
    assert entered.wait(1)
    b.start()
    time.sleep(.02)
    assert b.is_alive()
    release.set()
    a.join(1)
    b.join(1)
    assert not a.is_alive() and not b.is_alive()
    probe.close()
    queue.close(deadline_ns=time.monotonic_ns() + 1_000_000_000)
    records = {row['event']: row for row in probe.report()['records']}
    arow, brow = records['A'], records['B']
    for row in records.values():
        assert row['acquire_before_ns'] <= row['acquire_after_ns'] <= row['put_before_ns'] <= row['put_after_ns'] <= row['release_before_ns'] <= row['release_after_ns']
        assert not row['incomplete']
    assert brow['acquire_before_ns'] < arow['release_before_ns'] <= brow['acquire_after_ns']
    assert [name for name, _ in sink.events] == ['A', 'B']
    assert probe.report() == probe.report()


def test_holder_probe_overflow_and_traced_producer():
    probe = runner.BoundedQueueHolderProbe(capacity=2)
    sink = Sink()
    queue = runner.QueuedRunEvidence(sink, holder_probe=probe)
    probe.open()
    old = queue.begin_producer_timing()
    for i in range(4):
        queue.record('event', {'n': i})
    trace = queue.end_producer_timing(old)
    probe.close()
    queue.close(deadline_ns=time.monotonic_ns() + 1_000_000_000)
    report = probe.report()
    assert len(trace['records']) == 4
    assert len(report['records']) == 2 and report['dropped'] == 2
    assert [row['id'] for row in report['records']] == [2, 3]
    assert [facts['n'] for _, facts in sink.events] == list(range(4))


def test_holder_probe_full_closed_and_metadata_failure_preserve_errors(monkeypatch):
    with pytest.raises(ValueError):
        runner.BoundedQueueHolderProbe(0)
    probe = runner.BoundedQueueHolderProbe()
    sink = Sink()
    queue = runner.QueuedRunEvidence(sink, holder_probe=probe)
    probe.open()
    original = runner.time.thread_time_ns
    def broken():
        raise RuntimeError('clock error')
    monkeypatch.setattr(runner.time, 'thread_time_ns', broken)
    queue.record('one', {})
    monkeypatch.setattr(runner.time, 'thread_time_ns', original)
    assert probe.report()['metadata_errors'] > 0
    assert probe.report()['records'][0]['incomplete']
    probe.close()
    queue.close(deadline_ns=time.monotonic_ns() + 1_000_000_000)
    with pytest.raises(RuntimeError, match='closed'):
        queue.record('late', {})


def test_holder_probe_full_and_nested_gate_do_not_hide_original_error():
    entered = threading.Event()
    release = threading.Event()
    class BlockingSink(Sink):
        def record(self, event, facts, **kwargs):
            entered.set()
            assert release.wait(1)
            super().record(event, facts, **kwargs)
    probe = runner.BoundedQueueHolderProbe()
    queue = runner.QueuedRunEvidence(BlockingSink(), capacity=1, holder_probe=probe)
    probe.open()
    with probe.guard(queue._condition, 'outer', 1):
        with probe.guard(queue._condition, 'inner', 2):
            pass
    queue.record('first', {})
    assert entered.wait(1)
    queue.record('second', {})
    with pytest.raises(RuntimeError, match='capacity exceeded'):
        queue.record('third', {})
    probe.close()
    release.set()
    with pytest.raises(RuntimeError, match='writer failed'):
        queue.close(deadline_ns=time.monotonic_ns() + 1_000_000_000)
    rows = {row['event']: row for row in probe.report()['records']}
    assert {'outer', 'inner', 'third'} <= rows.keys()
    assert rows['outer']['acquire_after_ns'] <= rows['inner']['acquire_after_ns']
    assert rows['inner']['release_before_ns'] <= rows['outer']['release_before_ns']
    assert rows['third']['put_after_ns'] <= rows['third']['release_before_ns']
