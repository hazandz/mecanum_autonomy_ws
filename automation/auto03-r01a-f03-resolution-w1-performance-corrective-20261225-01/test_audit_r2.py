"""Đối chứng audit R2 trên cùng CDR, dùng bản HEAD cục bộ đã ghim."""
import sys
import time
import threading
from pathlib import Path
from hashlib import sha256
import pytest
import test_b23_receipt_yield as queue_test
from mecanum_nav_rl.runtime_simulation import b23_runner as runner, local_training_ingress as ig
from mecanum_nav_rl_interfaces.msg import FinalIssuedCommandReceipt as Msg
from rclpy.serialization import deserialize_message as decode, serialize_message as encode

root=Path.cwd()
assert sha256((root/'baseline/b23_runner.py').read_bytes()).hexdigest() == '5bf7dc0f66aa1d79936706555c6471b7b6ba286e8cbd641addf1016746c1ddf4'
import test_b23_backend_executor_r1 as t
import importlib.util, functools
bp=root/'baseline/b23_runner.py'
spec=importlib.util.spec_from_file_location('mecanum_nav_rl.runtime_simulation.baseline_runner',bp)
old=importlib.util.module_from_spec(spec)
sys.modules[spec.name]=old
spec.loader.exec_module(old)
assert Path(old.spin_backend_status_executor_until_stopped.__code__.co_filename)==bp
print('HEAD',sha256(bp.read_bytes()).hexdigest())
wire=encode(t.ingress.source.__wrapped__().receipt(34))
assert type(wire) is bytes and len(wire)==140
other=wire[:26]+bytes([wire[26]^1])+wire[27:]
assert decode(other,Msg)==decode(wire,Msg)
assert [i for i, (a,b) in enumerate(zip(wire,other)) if a!=b] == [26]
@pytest.mark.parametrize('head', [True, False], ids=['HEAD','R2'])
@pytest.mark.parametrize('first', [True, False], ids=['receipt','status'])
@pytest.mark.parametrize('probe', [True, False], ids=['probe','plain'])
def test_r2_cdr_matrix(head,first,probe):
    print('CDR',sha256(wire).hexdigest(),sha256(other).hexdigest())
    with pytest.MonkeyPatch.context() as patch:
        p=t.Pump(patch)
        f=t.ingress.source.__wrapped__()
        received=f.clock.steady
        q=f.ingress
        notified=[];views=[];inputs=[]
        q.application_ready_callback=lambda key,ns:notified.append((key,ns))
        def send(b, ns=None):
            inputs.append(b)
            msg = decode(b, Msg)
            assert decode(inputs[0], Msg) == msg
            return q._on_receipt_wire(msg, inputs.pop(0),
                received_ns=f.clock.steady if ns is None else ns)
        if first:views.append(send(wire))
        def deliver(i):
            if i:f.advance()
            q.on_ground_truth(f.gt())
            q.on_backend(f.backend(iteration=98,sequence=98) if i else t.applied_status(f),received_steady_ns=f.clock.steady)
            if i and not first:views.append(send(wire,received+1))
        p.deliver=deliver
        if head:
            patch.setattr(old,'time',runner.time)
            patch.setattr(old,'spin_ready_callback_batch',functools.partial(old.spin_ready_callback_batch,now_ns=runner.time.monotonic_ns))
            def release(delay):
                p.release(delay)
                if len(p.done)==2:p.stop.set()
            trace=t.NS(active=lambda:True,record=lambda event,**kw:p.probes.append(event))
            old.spin_backend_status_executor_until_stopped(p,p.stop,yield_fn=release,dispatch_probe=trace if probe else None)
        else:p.run(probe=probe)
        assert p.done==[0,1] and p.yields==([1,2] if head else [2])
        assert p.probes.count('backend_batch_yield')==(len(p.yields) if probe else 0)
        assert p.probes.count('backend_ready_dispatch')==(2 if probe else 0)
        assert q._receipt_bytes[34]==wire and send(wire) is None
        fact=q.application_for_receipt(views[0])
        assert fact['received_ns']==received and fact['state'].applied_physics_iteration==97 and fact['state'].applied_final_publish_sequence==34
        assert views[0].received_steady_ns==received+(0 if first else 1)
        pairs=[(s.iteration,s.backend_received_steady_ns) for s in q.physics_pairs]
        assert pairs==[(97,received),(98,received+10*t.MS)]
        assert notified==[(34,received)]
        with pytest.raises(ValueError,match='receipt same publication key changed bytes'):
            send(other)
        assert notified==[(34,received)] and q._receipt_bytes[34]==wire and not inputs
        print('HEAD' if head else 'R2','receipt_first',first,'probe',probe,'yields',p.yields,'pairs',pairs,'notification',notified,'bỏ qua bản trùng, từ chối khác byte')


def test_r2_same_key_changed_semantics():
    f = t.ingress.source.__wrapped__()
    original = decode(wire, Msg)
    f.ingress.on_receipt(original)
    changed = decode(wire, Msg)
    changed.sequence += 1
    assert changed.final_publish_sequence == original.final_publish_sequence == 34
    assert changed != original
    with pytest.raises(ValueError, match='receipt same publication key changed bytes'):
        f.ingress.on_receipt(changed)
    assert f.ingress.fault and decode(f.ingress._receipt_bytes[34], Msg) == original


@pytest.mark.parametrize('busy', [False, True])
def test_r2_raw_and_deferred_serialization(monkeypatch, busy):
    f = t.ingress.source.__wrapped__()
    io, _ = queue_test.receipt_worker()
    io.ingress = f.ingress
    io._receipt_max_age_ns = 500_000_000
    io._r01a_smoke = io._r01a_standstill_receipt_yield = True
    io.now = lambda: f.clock.steady
    io.ros_now = lambda: f.clock.ros
    observed = []

    # Quan sát từng lần vào ingress, kể cả khi BUSY, không tái tạo CDR.
    accept = f.ingress._accept_receipt
    def record(msg, data, **kw):
        assert type(msg) is Msg and data == wire and decode(data, Msg) == msg
        observed.append(data)
        return accept(msg, data, **kw)

    monkeypatch.setattr(f.ingress, '_accept_receipt', record)
    monkeypatch.setattr(ig, 'serialize_message', lambda _: pytest.fail('serialize lại receipt'))
    callback = io.observed_callback(Msg, '/mecanum/final_issued_command', f.ingress.on_receipt)
    if busy:
        f.clock.ros -= t.MS
    stamp = time.time_ns()
    callback(wire, {'source_timestamp': stamp, 'received_timestamp': stamp})
    if busy:
        assert not observed
        entry, = io._pending_future_receipts
        assert entry[-1] == wire
        f.clock.ros += t.MS
        locked, release = threading.Event(), threading.Event()

        def hold():
            with f.ingress.lock:
                locked.set()
                assert release.wait(3)

        thread = threading.Thread(target=hold)
        thread.start()
        try:
            assert locked.wait(2)
            assert io._deliver_future_receipts_after_clock(yield_after_safe_stop=True) is False
            assert io._pending_future_receipts[0] is entry
            assert not f.ingress.receipts and not io._future_receipt_dispatch_active
        finally:
            release.set()
            thread.join(4)
        assert not thread.is_alive()
        f.clock.steady += t.MS
        assert io._deliver_future_receipts_after_clock(yield_after_safe_stop=True) is None
        assert f.ingress.receipts[0].received_steady_ns == entry[1]
    assert not io._pending_future_receipts
    assert len(observed) == 1+busy
    assert all(decode(data, Msg) == decode(wire, Msg) for data in observed)
    assert f.ingress._receipt_bytes[34] == observed[-1]
    print('raw', busy, 'offset khác', [[i for i,(a,b) in enumerate(zip(wire,d)) if a!=b]
                                       for d in observed])
