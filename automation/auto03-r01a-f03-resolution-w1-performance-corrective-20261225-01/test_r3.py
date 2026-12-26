"""Kiểm đường callback DDS và điểm cuối trước wait, không tạo ROS context."""
import contextlib
import hashlib
import importlib.util
import inspect
from pathlib import Path
import sys
import threading

import pytest
from rclpy.serialization import serialize_message as encode, deserialize_message as decode
from mecanum_nav_rl_interfaces.msg import FinalIssuedCommandReceipt as Msg
from mecanum_nav_rl.runtime_simulation import b23_runner as runner, local_training_ingress as ig
import test_b23_backend_executor_r1 as t
import test_b23_receipt_yield as queue

MS = t.MS
PADDING = (26, 27, 58, 59)
TOPIC = '/mecanum/final_issued_command'
SYSTEM = 12_000_000_000
INFO = dict(received_timestamp=SYSTEM-MS, source_timestamp=SYSTEM-2*MS)


def control(module):
    base = Path.cwd().parent/'auto03-r01a-combined-candidate-offline-20261223-01'
    path = base/Path(module.__file__).relative_to(Path.cwd())
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    assert digest+'  '+str(path.relative_to(base)) in (base/'SHA256SUMS').read_text().splitlines()
    name = module.__package__+'.combined_'+path.stem
    spec = importlib.util.spec_from_file_location(name, path)
    old = importlib.util.module_from_spec(spec)
    sys.modules[name] = old
    spec.loader.exec_module(old)
    fn = (old.spin_ready_callback_batch if module is runner else old.LocalTrainingIngress.on_receipt)
    assert Path(fn.__code__.co_filename) == path
    print('đối chứng', path, digest)
    return old


@pytest.fixture(scope='module')
def combined():
    return control(runner), control(ig)


def setup_io(patch, module=runner):
    f = t.ingress.source.__wrapped__()
    io = object.__new__(module.TrainingWorkerIO)
    vars(io).update(vars(queue.receipt_worker()[0]))
    io.ingress = f.ingress
    io._receipt_max_age_ns = 500*MS
    io._r01a_smoke = io._r01a_standstill_receipt_yield = True
    io.now = lambda: f.clock.steady
    io.ros_now = lambda: f.clock.ros
    patch.setattr(module.time, 'time_ns', lambda: SYSTEM, raising=False)
    if not hasattr(module.time, 'process_time_ns'):
        patch.setattr(module.time, 'process_time_ns', lambda: 0, raising=False)
    receive = io.observed_callback(Msg, TOPIC, f.ingress.on_receipt)
    raw = encode(f.receipt(34))
    wire = bytes(b ^ 0xff if i in PADDING else b for i, b in enumerate(raw))
    assert len(wire) == 140 and decode(wire, Msg) == decode(raw, Msg)
    return f, io, receive, wire, raw


def offsets(a, b):
    assert len(a) == len(b)
    return tuple(i for i, pair in enumerate(zip(a, b)) if pair[0] != pair[1])


def test_combined_reserializes(monkeypatch, combined):
    old, old_ig = combined
    monkeypatch.setattr(t.ingress, 'LocalTrainingIngress', old_ig.LocalTrainingIngress)
    f, _, receive, wire, raw = setup_io(monkeypatch, old)
    observed = []
    def observe(msg):
        observed.append(encode(msg))
        return observed[-1]
    monkeypatch.setattr(old_ig, 'serialize_message', observe)
    receive(wire, INFO)
    assert len(observed) == 1 and f.ingress._receipt_bytes[34] == observed[0]
    assert decode(observed[0], Msg) == decode(wire, Msg)
    print('combined serialize', offsets(wire, observed[0]), 'padding fixture', offsets(raw, wire))


def busy_once(io):
    head, = io._pending_future_receipts
    locked, release = threading.Event(), threading.Event()
    def hold():
        with io.ingress.lock:
            locked.set()
            assert release.wait(4)
    thread = threading.Thread(target=hold)
    thread.start()
    try:
        assert locked.wait(2)
        assert io._deliver_future_receipts_after_clock(yield_after_safe_stop=True) is False
        assert io._pending_future_receipts[0] is head
        assert not io.ingress.receipts and not io._future_receipt_dispatch_active
    finally:
        release.set()
        thread.join(5)
    assert not thread.is_alive()


@pytest.mark.parametrize('route', ['direct', 'deferred', 'busy'])
@pytest.mark.parametrize('first', ['receipt', 'status'])
@pytest.mark.parametrize('probe', [False, True])
def test_raw_join(monkeypatch, route, first, probe):
    p = t.Pump(monkeypatch)
    f, io, receive, wire, raw = setup_io(monkeypatch)
    q = f.ingress
    notices = []
    q.application_ready_callback = lambda k, ns: notices.append((k, ns))
    def no_receipt_encode(msg):
        assert not isinstance(msg, Msg)
        return encode(msg)
    monkeypatch.setattr(ig, 'serialize_message', no_receipt_encode)
    start = f.clock.steady
    expected = start-MS+(0 if first == 'receipt' else 10*MS)
    def arrival():
        original = bytearray(wire)
        if route != 'direct':
            # Chỉ đồng hồ quan sát của runner trễ. Giữ nguyên stamp của wire.
            io.ros_now = lambda: 999_000_000
        receive(memoryview(original), INFO)
        original[26] ^= 1
        if route != 'direct':
            entry, = io._pending_future_receipts
            assert entry[1] == expected and type(entry[-1]) is bytes and entry[-1] == wire
            io.ros_now = lambda: f.clock.ros
            if route == 'busy':
                busy_once(io)
            assert io._deliver_future_receipts_after_clock(yield_after_safe_stop=True) is None
        assert not io._pending_future_receipts
    if first == 'receipt':
        arrival()
    def deliver(i):
        if i:
            f.advance()
        q.on_ground_truth(f.gt())
        q.on_backend(f.backend(iteration=98, sequence=98) if i else t.applied_status(f),
                     received_steady_ns=f.clock.steady)
        if i and first == 'status':
            arrival()
    p.deliver = deliver
    p.run(probe=probe)
    assert p.done == [0, 1] and p.yields == [2]
    assert p.probes.count('backend_ready_dispatch') == 2*probe
    view, = q.receipts
    assert view.received_steady_ns == expected and view.receipt_key == '55:34'
    assert q._receipt_bytes[34] == wire
    assert [(s.iteration, s.backend_received_steady_ns) for s in q.physics_pairs] == [
        (97, start), (98, start+10*MS)]
    for receipt in (view, decode(wire, Msg)):
        fact = q.application_for_receipt(receipt)
        assert fact['received_ns'] == start and fact['state'].applied_physics_iteration == 97
    wrong = decode(wire, Msg)
    wrong.final_publish_sequence = 35
    assert q.application_for_receipt(wrong) is None
    assert receive(wire, INFO) is None
    assert len(q.receipts) == 1 and q.receipts[0] is view and not q.fault
    with pytest.raises(ValueError, match='same publication key changed bytes'):
        receive(raw, INFO)
    assert q.fault and q._receipt_bytes[34] == wire and notices == [(34, start)]
    event, = [v for k, v in f.events if k == 'RECEIPT_RECEIVED']
    assert event['message_cdr_hex'] == wire.hex() and event['received_ns'] == expected
    assert offsets(raw, wire) == PADDING
    print(route, first, probe, offsets(raw, wire), expected, notices, hashlib.sha256(wire).hexdigest())


@pytest.mark.parametrize('field', ['key','source','wire','missing','time','swap'])
def test_deferred_mismatch(monkeypatch, field):
    f, io, receive, wire, raw = setup_io(monkeypatch)
    f.clock.ros -= MS
    receive(wire, INFO)
    f.clock.ros += MS
    entry = list(io._pending_future_receipts[0])
    if field == 'key':
        entry[3].final_publish_sequence += 1
    elif field == 'source':
        entry[3].sequence += 1
    elif field == 'wire':
        entry[4] = raw
    elif field == 'missing':
        entry[4] = None
    elif field == 'time':
        entry[1] += 1
    else:
        entry[3] = decode(wire, Msg)
    io._pending_future_receipts[0] = tuple(entry)
    with pytest.raises(ValueError, match='receipt DDS'):
        io._deliver_future_receipts_after_clock(yield_after_safe_stop=True)
    assert f.ingress.fault and not f.ingress.receipts and not f.ingress._receipt_bytes
    assert not io._future_receipt_dispatch_active and len(io._pending_future_receipts) == 1


@pytest.mark.parametrize('fault', ['type','short','empty','no_stamp','future_dds',
                                   'future_ros','expired','owner','epoch','frame','override'])
def test_raw_failure(monkeypatch, fault):
    f, io, receive, wire, _ = setup_io(monkeypatch)
    q = f.ingress
    if fault == 'type':
        with pytest.raises(TypeError):
            receive(None, INFO)
    elif fault in ('short', 'empty'):
        with pytest.raises((ValueError, RuntimeError)):
            receive(wire[:12] if fault == 'short' else b'', INFO)
    elif fault == 'no_stamp':
        with pytest.raises(RuntimeError, match='DDS receive timestamp'):
            receive(wire, {})
    elif fault == 'future_dds':
        with pytest.raises(ValueError, match='later than callback'):
            receive(wire, dict(received_timestamp=SYSTEM+1))
    elif fault in ('future_ros','expired'):
        f.clock.ros -= MS
        receive(wire, INFO)
        if fault == 'expired':
            f.clock.steady += 499*MS+1
            f.clock.ros += MS
            with pytest.raises(TimeoutError):
                io._deliver_future_receipts_after_clock()
        else:
            io._deliver_future_receipts_after_clock()
        assert len(io._pending_future_receipts) == 1
    elif fault == 'override':
        status = t.applied_status(f)
        status.local_zero_override = True
        with pytest.raises(ValueError):
            q.on_backend(status)
        assert q.fault and not q._application_bytes
    else:
        msg = decode(wire, Msg)
        if fault == 'owner':
            msg.final_publisher_instance_id += 1
        elif fault == 'epoch':
            msg.reset_epoch += 1
        else:
            msg.header.frame_id = 'odom'
        with pytest.raises(ValueError, match='publication source/order/context'):
            receive(encode(msg), INFO)
        assert q.fault
    assert not q.receipts and not q._receipt_bytes


def test_fifo_limit(monkeypatch):
    f, io, receive, wire, _ = setup_io(monkeypatch)
    f.clock.ros -= MS
    for _ in range(128):
        receive(wire, INFO)
    with pytest.raises(ValueError, match='capacity exceeded'):
        receive(wire, INFO)
    assert len(io._pending_future_receipts) == 128
    f.clock.ros += MS
    io._deliver_future_receipts_after_clock()
    assert len(f.ingress.receipts) == 1 and f.ingress._receipt_bytes[34] == wire


def test_r06c_wire(monkeypatch):
    f, io, receive, wire, _ = setup_io(monkeypatch)
    io.fault_hooks = ('hold_observation0_adjacent_receipt_until_reset_deadline',)
    io._r06c_hold_after_sequence = 33
    io._r06c_reset_deadline_ns = 15_000*MS
    io._r06c_held_receipts = []
    view = receive(wire, INFO)
    assert view is f.ingress._receipt_views[34] and not f.ingress.receipts
    assert f.ingress._receipt_bytes[34] == wire and io._r06c_held_receipts[0]['wire_cdr_hex'] == wire.hex()


@pytest.mark.parametrize('change', ['close','replace','stop','delay'])
@pytest.mark.parametrize('point', ['combined_lookup','r3_lookup','r3_after_check'])
def test_wait_boundary(monkeypatch, combined, change, point):
    module = combined[0] if point == 'combined_lookup' else runner
    monkeypatch.setattr(t, 'runner', module)
    batch = module.spin_ready_callback_batch
    lines, start = inspect.getsourcelines(batch)
    changed = []
    class Boundary(t.Pump):
        @property
        def wait_for_ready_callbacks(self):
            if self.done == [0] and point.endswith('_lookup'):
                interrupt()
            return super().wait_for_ready_callbacks
    p = Boundary(monkeypatch, 3*MS)
    def interrupt():
        assert not changed and p.now == 3*MS and not p.scope._lock.locked()
        changed.append(p.now)
        if change == 'delay':
            p.now += 11*MS
        elif change == 'stop':
            p.stop.set()
        else:
            stack.close()
            if change == 'replace':
                stack.enter_context(p.scope.measurement())
    def trace(frame, event, arg):
        if (event == 'line' and frame.f_code is batch.__code__ and p.done == [0]
                and ' = wait_ready(timeout_sec=timeout)' in lines[frame.f_lineno-start]):
            interrupt()
        return trace
    with contextlib.ExitStack() as stack:
        stack.enter_context(p.scope.measurement())
        prior = sys.gettrace()
        try:
            if point == 'r3_after_check':
                sys.settrace(trace)
            p.run(active=False, probe=True)
        finally:
            sys.settrace(prior)
    assert changed == [3*MS] and p.scope.current() is None
    blocked = point == 'r3_lookup'
    assert p.waits == ([0] if blocked else [0, (14 if change == 'delay' else 3)*MS])
    assert p.done == list(range(len(p.waits)))
    assert p.yields == ([] if change == 'stop' else [len(p.done)])
    assert p.probes.count('backend_ready_dispatch') == len(p.done)
    print('F03', point, change, p.waits, p.done, p.yields)


@pytest.mark.parametrize('probe', [False, True])
@pytest.mark.parametrize('wait_ms', [0, 9])
def test_yield_counterexample(monkeypatch, probe, wait_ms):
    p = t.Pump(monkeypatch)
    p.wait = lambda i: wait_ms*MS if i else 0
    p.deliver = lambda i: setattr(p, 'cost', (23 if i else 3)*MS)
    p.run(probe=probe)
    assert p.waits == [0, 3*MS] and p.done == [0, 1] and p.yields == [2]
    assert p.now == (26+wait_ms)*MS
    print('F03 yield', probe, p.now)
