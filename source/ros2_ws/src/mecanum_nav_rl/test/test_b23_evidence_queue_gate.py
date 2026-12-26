"""Kiểm tiến độ writer và ranh giới flush của evidence queue thật."""
import threading
import time

from mecanum_nav_rl.runtime_simulation.b23_runner import QueuedRunEvidence


def test_writer_continues_draining_while_producer_gate_is_held():
    entered = threading.Event()
    allow_first = threading.Event()
    second_done = threading.Event()
    holding = threading.Event()
    release_gate = threading.Event()
    rows = []

    class Sink:
        def record(self, event, facts, *, collected_ns):
            rows.append((event, facts))
            if event == 'first':
                entered.set()
                assert allow_first.wait(2)
            elif event == 'second':
                second_done.set()
        def sync(self):
            pass
        def close(self):
            pass

    queue = QueuedRunEvidence(Sink())
    queue.record('first', {'sequence': 1})
    assert entered.wait(1)
    queue.record('second', {'sequence': 2})

    def hold_gate():
        with queue._condition:
            holding.set()
            assert release_gate.wait(2)

    holder = threading.Thread(target=hold_gate)
    holder.start()
    assert holding.wait(1)
    try:
        allow_first.set()
        assert second_done.wait(.2), 'writer không lấy item thứ hai khi producer gate được giữ'
        assert not release_gate.is_set()
    finally:
        release_gate.set()
        holder.join(1)
        queue.close(deadline_ns=time.monotonic_ns() + 2_000_000_000)
    assert not holder.is_alive()
    assert rows == [('first', {'sequence': 1}), ('second', {'sequence': 2})]


def test_sync_waits_for_producer_already_in_gate_before_put():
    entered, allow_put = threading.Event(), threading.Event()
    sink_entered, allow_sink, sync_done = threading.Event(), threading.Event(), threading.Event()
    results = []

    class Sink:
        def record(self, event, facts, *, collected_ns):
            sink_entered.set()
            assert allow_sink.wait(2)
            results.append((event, facts))
        def sync(self):
            results.append(('sync', None))
        def close(self):
            pass

    queue = QueuedRunEvidence(Sink())
    original = queue._queue.put_nowait

    def delayed_put(item):
        entered.set()
        assert allow_put.wait(2)
        return original(item)

    queue._queue.put_nowait = delayed_put
    producer = threading.Thread(target=lambda: queue.record('first', {'sequence': 1}))
    producer.start()
    assert entered.wait(1)
    sync = threading.Thread(target=lambda: (queue.sync(
        deadline_ns=time.monotonic_ns() + 2_000_000_000), sync_done.set()))
    sync.start()
    try:
        assert not sync_done.wait(.05)
        allow_put.set()
        assert sink_entered.wait(1)
        assert not sync_done.wait(.05)
        allow_sink.set()
        assert sync_done.wait(1)
    finally:
        allow_put.set()
        allow_sink.set()
        producer.join(1)
        sync.join(1)
        queue.close(deadline_ns=time.monotonic_ns() + 2_000_000_000)
    assert not producer.is_alive() and not sync.is_alive()
    assert results == [('first', {'sequence': 1}), ('sync', None)]


def test_close_waits_for_inflight_producer_and_sink():
    entered, allow_put = threading.Event(), threading.Event()
    sink_entered, allow_sink, close_done = threading.Event(), threading.Event(), threading.Event()
    rows, errors = [], []

    class Sink:
        def record(self, event, facts, *, collected_ns):
            sink_entered.set()
            assert allow_sink.wait(2)
            rows.append((event, facts))
        def close(self):
            pass

    queue = QueuedRunEvidence(Sink())
    original = queue._queue.put_nowait

    def delayed_put(item):
        entered.set()
        assert allow_put.wait(2)
        return original(item)

    queue._queue.put_nowait = delayed_put
    producer = threading.Thread(target=lambda: queue.record('first', {'sequence': 1}))
    producer.start()
    assert entered.wait(1)

    def close():
        try:
            queue.close(deadline_ns=time.monotonic_ns() + 2_000_000_000)
        except BaseException as error:
            errors.append(error)
        finally:
            close_done.set()

    closer = threading.Thread(target=close)
    closer.start()
    try:
        assert not close_done.wait(.05)
        allow_put.set()
        assert sink_entered.wait(1)
        assert not close_done.wait(.05)
        allow_sink.set()
        assert close_done.wait(1)
    finally:
        allow_put.set()
        allow_sink.set()
        producer.join(1)
        closer.join(1)
    assert not errors and not producer.is_alive() and not closer.is_alive()
    assert rows == [('first', {'sequence': 1})]
    assert not queue._thread.is_alive()


def test_sync_gate_wait_obeys_deadline():
    import pytest
    queue = QueuedRunEvidence(type('Sink', (), {'record': lambda *_a, **_k: None,
                                                'close': lambda *_a: None})())
    held, release = threading.Event(), threading.Event()

    def hold():
        with queue._condition:
            held.set()
            assert release.wait(1)

    thread = threading.Thread(target=hold)
    thread.start()
    assert held.wait(1)
    try:
        with pytest.raises(TimeoutError, match='drain exceeded'):
            queue._wait_drained(deadline_ns=time.monotonic_ns() + 20_000_000)
    finally:
        release.set()
        thread.join(1)
        queue.close(deadline_ns=time.monotonic_ns() + 1_000_000_000)
    assert not thread.is_alive()


def test_full_queue_latches_error_and_still_joins_writer():
    import pytest
    entered, release = threading.Event(), threading.Event()

    class Sink:
        def record(self, event, facts, *, collected_ns):
            entered.set()
            assert release.wait(2)
        def close(self):
            pass

    queue = QueuedRunEvidence(Sink(), capacity=1)
    try:
        queue.record('first', {})
        assert entered.wait(1)
        queue.record('second', {})
        with pytest.raises(RuntimeError, match='capacity exceeded'):
            queue.record('third', {})
    finally:
        release.set()
        with pytest.raises(RuntimeError, match='writer failed') as error:
            queue.close(deadline_ns=time.monotonic_ns() + 2_000_000_000)
    assert 'capacity exceeded' in str(error.value.__cause__)
    assert not queue._thread.is_alive()


def test_writer_failure_is_not_masked_and_shutdown_joins():
    import pytest

    class Sink:
        def record(self, event, facts, *, collected_ns):
            raise ValueError('sink failure')
        def close(self):
            pass

    queue = QueuedRunEvidence(Sink())
    queue.record('first', {})
    with pytest.raises(RuntimeError, match='writer failed') as error:
        queue.close(deadline_ns=time.monotonic_ns() + 2_000_000_000)
    assert isinstance(error.value.__cause__, ValueError)
    assert str(error.value.__cause__) == 'sink failure'
    assert not queue._thread.is_alive()


def test_final_child_queue_flush_and_close(tmp_path):
    import json
    from mecanum_nav_rl.runtime_simulation.b23_runner import final_child_evidence_sink

    queue = final_child_evidence_sink(tmp_path, role='final', run_id='run', invocation_id='inv')
    queue.record('FINAL_TEST', {'sequence': 1})
    queue.sync(deadline_ns=time.monotonic_ns() + 2_000_000_000)
    queue.close(deadline_ns=time.monotonic_ns() + 2_000_000_000)
    rows = [json.loads(line) for line in (tmp_path / 'final-events.jsonl').read_text().splitlines()]
    assert [(row['event'], row['facts']) for row in rows] == [('FINAL_TEST', {'sequence': 1})]
    assert not queue._thread.is_alive()
