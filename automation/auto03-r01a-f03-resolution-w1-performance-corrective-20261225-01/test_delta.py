"""Hồi quy receipt R06c với message sinh sẵn, không khởi tạo graph."""
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import pytest
import test_r3 as r

MS, INFO = r.MS, r.INFO
HOOK = 'hold_observation0_adjacent_receipt_until_reset_deadline'


def arm(patch):
    f, io, send, wire, raw = r.setup_io(patch)
    io._r01a_smoke = io._r01a_standstill_receipt_yield = False
    io.fault_hooks = (HOOK,)
    io._r06c_hold_after_sequence = 33
    io._r06c_reset_deadline_ns = 15_000*MS
    io._r06c_held_receipts = []
    io.emit = lambda k, v: f.events.append((k, v))
    notices = []
    f.ingress.application_ready_callback = lambda seq, ts: notices.append((seq, ts))
    return f, io, send, wire, raw, notices


def status(f):
    f.ingress.on_ground_truth(f.gt())
    f.ingress.on_backend(r.t.applied_status(f), received_steady_ns=f.clock.steady)


@pytest.mark.parametrize('route', ['direct', 'deferred', 'contended'])
@pytest.mark.parametrize('first', ['receipt', 'status'])
@pytest.mark.parametrize('probe', [False, True])
def test_matrix(monkeypatch, route, first, probe):
    p = r.t.Pump(monkeypatch)
    f, io, send, wire, _, notices = arm(monkeypatch)
    q = f.ingress
    fifo = io._pending_future_receipts
    expected = f.clock.steady - MS + (10*MS if first == 'status' else 0)
    def arrive():
        buf = bytearray(wire)
        if route != 'direct':
            io.ros_now = lambda: f.clock.ros - 20*MS
        send(memoryview(buf), INFO)
        buf[26] ^= 1
        if route != 'direct':
            send(wire, INFO)
            assert [(x[1], x[4]) for x in fifo] == [(expected, wire)]*2
            io.ros_now = lambda: f.clock.ros
            if route == 'contended':
                # R06c chờ khóa. Đầu FIFO phải còn nguyên cho tới khi giao xong.
                entered = threading.Event()
                original = q._accept_receipt
                def observe(*args, **kw):
                    assert not kw['nonblocking']
                    entered.set()
                    return original(*args, **kw)
                monkeypatch.setattr(q, '_accept_receipt', observe)
                with ThreadPoolExecutor(max_workers=1) as pool:
                    with q.lock:
                        head = fifo[0]
                        future = pool.submit(io._deliver_future_receipts_after_clock)
                        assert entered.wait(2) and not future.done()
                        assert fifo[0] is head and io._future_receipt_dispatch_active
                    assert future.result(timeout=3) is None
            else:
                assert io._deliver_future_receipts_after_clock() is None
        else:
            assert send(wire, INFO) is None
        assert not fifo and not io._future_receipt_dispatch_active
        view = q._receipt_views[34]
        saved = q._receipt_bytes[34]
        held, = io._r06c_held_receipts
        assert held['wire_cdr_hex'] == wire.hex() and type(saved) is bytes and saved == wire
        assert view.received_steady_ns == expected
        assert notices == ([] if first == 'receipt' else [(34, 2_000_000_000)])
        return view, saved, held
    if first == 'receipt':
        original = arrive()
    def deliver(index):
        if not index:
            status(f)
        else:
            f.advance()
            q.on_ground_truth(f.gt())
            q.on_backend(f.backend(iteration=98, sequence=98), received_steady_ns=f.clock.steady)
    p.deliver = deliver
    p.run(probe=probe)
    assert p.done == [0,1] and p.probes.count('backend_ready_dispatch') == 2*probe
    if first == 'status':
        original = arrive()
    view, saved, held = original
    assert [(s.iteration,s.backend_received_steady_ns) for s in q.physics_pairs] == [
        (97,2_000_000_000),(98,2_010_000_000)]
    clocks = tuple(q._receive_ros_by_steady.items())
    for _ in range(3):
        f.clock.steady += MS
        assert send(wire, INFO) is None
    assert clocks == tuple(q._receive_ros_by_steady.items())
    second = r.encode(f.receipt(35))
    third = r.encode(f.receipt(36))
    if route != 'direct':
        io.ros_now = lambda: 0
    for payload in (second, wire, second, wire, third):
        send(payload, INFO)
    if route != 'direct':
        assert [e[4] for e in fifo] == [second, wire, second, wire, third]
        io.ros_now = lambda: f.clock.ros
        assert io._deliver_future_receipts_after_clock() is None
    assert not fifo and not q.receipts and not q.fault and not q._unresolved_applications
    assert list(q._receipt_views) == [34,35,36] and q._receipt_views[34] is view
    assert q._receipt_bytes[34] is saved and list(q._receipt_bytes.values()) == [wire,second,third]
    assert io._r06c_held_receipts[0] is held
    assert [e['final_publish_sequence'] for e in io._r06c_held_receipts] == [34,35,36]
    assert [v['received_ns'] for k,v in f.events if k=='RECEIPT_RECEIVED'][0] == expected
    for event, count in [('RECEIPT_RECEIVED',3),('B23_R06C_OBSERVATION0_RECEIPT_WITHHELD_FROM_B1',3),
                         ('NATIVE_APPLICATION_JOINED',1)]:
        assert sum(k==event for k,v in f.events) == count
    for obj in (view,r.decode(wire,r.Msg)):
        fact = q.application_for_receipt(obj)
        assert fact['received_ns']==2_000_000_000 and fact['state'].applied_physics_iteration==97
    assert notices == [(34,2_000_000_000)]
    print(route, first, probe, expected, notices, list(q._receipt_views), len(fifo))


@pytest.mark.parametrize('deferred',[False,True])
@pytest.mark.parametrize('change',['padding','publisher','source','epoch','generation','episode',
                                   'transition','step','sequence','frame','twist'])
def test_conflict(monkeypatch, deferred, change):
    f, io, send, wire, raw, notices = arm(monkeypatch)
    status(f)
    original = send(wire,INFO)
    msg = r.decode(wire,r.Msg)
    if change=='padding':
        assert r.offsets(raw,wire)==r.PADDING
    elif change=='transition':
        msg.transition_id='invalid'
    elif change=='twist':
        msg.final_command.linear.y=0.1
    elif change=='frame':
        msg.header.frame_id='odom'
    else:
        key = dict(publisher='final_publisher_instance_id',source='source_instance_id',
                   epoch='reset_epoch',generation='runtime_generation',episode='episode_generation',
                   step='step_index',sequence='sequence')[change]
        setattr(msg,key,getattr(msg,key)+1)
    other = raw if change=='padding' else r.encode(msg)
    fifo = io._pending_future_receipts
    if deferred:
        io.ros_now=lambda:0
        send(other,INFO)
        send(r.encode(f.receipt(35)),INFO)
        entries=tuple(fifo)
        io.ros_now=lambda:f.clock.ros
    with pytest.raises(ValueError,match='same publication key changed bytes'):
        if deferred:
            io._deliver_future_receipts_after_clock()
        else:
            send(other,INFO)
    if deferred:
        assert len(fifo)==2 and all(a is b for a,b in zip(fifo,entries))
    assert not io._future_receipt_dispatch_active and f.ingress.fault
    assert f.ingress._receipt_views[34] is original and f.ingress._receipt_bytes[34]==wire
    assert notices==[(34,2_000_000_000)] and len(io._r06c_held_receipts)==1


@pytest.mark.parametrize('case',['short','future_dds','missing','future_ros','expired_fifo',
    'stale_dds','stale_ros','old_original','epoch','session','config','owner','lost_view',
    'missing_hold','b1_visible','unbound','mismatch','invalid_new','false_none','previous_fault'])
def test_reject(monkeypatch,case):
    f, io, send, wire, _, notices = arm(monkeypatch)
    q=f.ingress
    status(f)
    original=send(wire,INFO)
    info=INFO
    payload=wire
    check=RuntimeError
    if case=='short':
        payload=wire[:12]
        check=(RuntimeError,ValueError)
    elif case=='future_dds':
        info={'received_timestamp':r.SYSTEM+1}
        check=ValueError
    elif case=='missing':
        info={}
    elif case in ('future_ros','expired_fifo','mismatch'):
        io.ros_now=lambda:0
        send(wire,INFO)
        head,=io._pending_future_receipts
        assert io._deliver_future_receipts_after_clock() is None
        assert io._pending_future_receipts[0] is head
        io.ros_now=lambda:f.clock.ros
        if case=='future_ros':
            io._deliver_future_receipts_after_clock()
            assert not io._pending_future_receipts and q._receipt_views[34] is original
            assert notices==[(34,2_000_000_000)]
            return
        if case=='mismatch':
            head[3].sequence+=1
            check=ValueError
        else:
            f.clock.steady+=499*MS+1
            check=TimeoutError
        with pytest.raises(check):
            io._deliver_future_receipts_after_clock()
        assert io._pending_future_receipts[0] is head and not io._future_receipt_dispatch_active
        assert q._receipt_bytes[34]==wire and len(io._r06c_held_receipts)==1
        assert notices==[(34,2_000_000_000)]
        return
    elif case=='stale_dds':
        info={'received_timestamp':r.SYSTEM-500*MS-1}
    elif case=='stale_ros':
        f.clock.ros+=500*MS+1
    elif case=='old_original':
        f.clock.steady+=499*MS+1
    elif case=='epoch':
        q.lifecycle.reset_epoch+=1
    elif case=='session':
        q.identity=replace(q.identity,session_id='other')
    elif case=='config':
        q.identity=replace(q.identity,config_hash='c'*64)
    elif case=='owner':
        q.final_publisher_id+=1
    elif case=='lost_view':
        q._receipt_views.clear()
    elif case=='missing_hold':
        io._r06c_held_receipts.clear()
    elif case=='b1_visible':
        q.receipts.append(original)
    elif case=='unbound':
        send=io.observed_callback(r.Msg,r.TOPIC,lambda *a,**kw:None)
    elif case=='invalid_new':
        msg=f.receipt(35)
        msg.step_index=1
        payload=r.encode(msg)
        check=ValueError
    elif case=='false_none':
        payload=r.encode(f.receipt(35))
        monkeypatch.setattr(q,'_on_receipt_wire',lambda *a,**kw:None)
    elif case=='previous_fault':
        q.fault='lỗi trước'
    with pytest.raises(check):
        send(payload,info)
    assert notices==[(34,2_000_000_000)] and q._receipt_bytes[34]==wire
    assert len(io._r06c_held_receipts)==(0 if case=='missing_hold' else 1)


def test_busy_fifo(monkeypatch):
    # Nhánh R01a duy nhất có BUSY thực. Thử lại cả đầu gốc lẫn bản trùng.
    f, io, send, wire, _ = r.setup_io(monkeypatch)
    notices=[]
    f.ingress.application_ready_callback=lambda k,t:notices.append((k,t))
    status(f)
    io.ros_now=lambda:0
    second=r.encode(f.receipt(35))
    for data in (wire,wire,second):
        send(data,INFO)
    io.ros_now=lambda:f.clock.ros
    fifo=io._pending_future_receipts
    for i in range(2):
        entries=tuple(fifo)
        with ThreadPoolExecutor(max_workers=1) as pool:
            with f.ingress.lock:
                assert pool.submit(io._deliver_future_receipts_after_clock,yield_after_safe_stop=True).result(2) is False
        assert not io._future_receipt_dispatch_active and len(fifo)==len(entries)
        assert all(a is b for a,b in zip(fifo,entries))
        assert io._deliver_future_receipts_after_clock(yield_after_safe_stop=True) is True
        assert len(fifo)==2-i and len(f.ingress.receipts)==1
    assert io._deliver_future_receipts_after_clock(yield_after_safe_stop=True) is None
    assert not fifo and io._r01a_receipt_ingress_busy_count==2
    assert [x.final_publish_sequence for x in f.ingress.receipts]==[34,35]
    assert f.ingress.receipts[0].received_steady_ns==1_999_000_000
    assert notices==[(34,2_000_000_000)] and f.ingress._receipt_bytes[34]==wire
