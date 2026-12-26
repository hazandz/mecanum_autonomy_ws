"""Đối chứng offline. Các ca F03 xác nhận phản ví dụ, không chứng minh quyền."""
import time, copy, threading, contextlib
from types import SimpleNamespace as NS
import pytest
from rclpy.executors import Executor
from rclpy.callback_groups import MutuallyExclusiveCallbackGroup
from mecanum_nav_rl.runtime_simulation import b23_runner as r
from test_b23_backend_executor_r1 import Pump

@pytest.mark.parametrize('trace',[True,False])
@pytest.mark.parametrize('event',sorted(r._W1_EVENTS))
def test_copy(event,trace):
    seen=[]
    q=r.QueuedRunEvidence(NS(record=lambda k,x,**kw:seen.append((k,x)),close=lambda:None))
    if trace:q.begin_producer_timing()
    a=[True,23,3.0,None,'x']
    b={'iteration':8,'stamp_ns':3,'x':a,'z':a}
    c={'t':[{'v':[8]}]}
    both=copy.deepcopy([(event,b),(event,c)])
    try:
        q.record(event,b)
        q.record(event,c)
        a.append(4)
        b.clear()
        c['t'][0]['v'].append(3)
        if trace:assert len(q.end_producer_timing()['records'])==2
    finally:q.close(deadline_ns=time.monotonic_ns()+2_000_000_000)
    assert seen==both and seen[0][1]['x'] is seen[0][1]['z']

def test_fallback():
    class Fail(int):
        def __deepcopy__(self,memo):raise ValueError('giữ lỗi')
    for x in [Fail(4),[Fail(4)],{'v':Fail(4)}]:
        with pytest.raises(ValueError,match='giữ lỗi'):r._w1_snapshot('PHYSICS_PAIR',{'x':x})
    x={}
    x['self']=x
    y=r._w1_snapshot('RESET_MEASUREMENT',x)
    assert y is not x and y['self'] is y

def test_log_failure():
    def fail(*a,**kw):raise OSError('lỗi ghi')
    q=r.QueuedRunEvidence(NS(record=fail,close=lambda:None))
    q.record('PHYSICS_PAIR',{'x':1})
    with pytest.raises(RuntimeError) as e:q.close(deadline_ns=time.monotonic_ns()+2_000_000_000)
    assert isinstance(e.value.__cause__,OSError) and not q._thread.is_alive()

@pytest.mark.parametrize('cost,per',[(0,64),(2_000_000,1),(3_000_000,1),(9_999_999,1),(10_000_000,1)])
def test_one_batch(monkeypatch,cost,per):
    p=Pump(monkeypatch,cost)
    p.run(limit=4,allow_join=False)
    assert p.yields==[per*i for i in range(1,5)]
    assert p.done==list(range(per*4))

def test_worker_uses_one_batch(monkeypatch):
    p=Pump(monkeypatch,3_000_000)
    io=object.__new__(r.TrainingWorkerIO)
    io.backend_status_executor=p
    io.backend_status_executor_stop=p.stop
    io._backend_reset_scope=p.scope
    io.emit=lambda *args:None
    real=r.spin_backend_status_executor_until_stopped
    def run(*args,**kwargs):
        def release(delay):
            p.release(delay)
            if len(p.yields)==3:p.stop.set()
        real(*args,**kwargs,yield_fn=release)
    monkeypatch.setattr(r,'spin_backend_status_executor_until_stopped',run)
    with p.scope.measurement():io._spin_backend_status_executor()
    assert not hasattr(io,'backend_status_executor_error')
    assert p.yields==[1,2,3] and p.done==[0,1,2]

@pytest.mark.parametrize('point',['source','wait','selected','metadata','take','lost_guard','normal'])
def test_f03_witness(point):
    # Task, nhóm callback và phương thức gốc, handle thử không tạo context hay đọc DDS.
    class Item:pass
    calls=[]
    stop=threading.Event()
    owner=Item()
    owner.stop_requested=point=='source'
    def trigger():
        calls.append('guard')
        if point=='lost_guard':raise RuntimeError('guard đã hủy')
    owner._guard=NS(trigger=trigger)
    owner._is_shutdown=False
    owner._work_tracker=contextlib.nullcontext()
    owner._pending_tasks={}
    owner._tasks_lock=threading.Lock()
    group=MutuallyExclusiveCallbackGroup()
    item=Item()
    item.callback_group=group
    group.add_entity(item)
    def take(entity):
        calls.append('take')
        if point in ('take','lost_guard'):owner.stop_requested=True
        async def dispatch():calls.append('callback')
        return dispatch
    def metadata():
        if point=='metadata':raise ValueError('metadata')
        return 'đối chứng'
    def wait(**kw):
        calls.append('wait')
        if point=='wait':owner.stop_requested=True
        task=Executor._make_handler(owner,item,None,take)
        assert item._executor_event and task in owner._pending_tasks and calls==['wait']
        calls.append('selected')
        if point=='selected':owner.stop_requested=True
        return task,item,NS(get_name=metadata)
    owner.wait_for_ready_callbacks=wait
    def drive():
        return r.spin_ready_callback_batch(owner,wait_timeout_s=.01,budget_ns=2_000_000,
            max_callbacks=1,allow_wait=lambda count:not stop.is_set())
    if point=='metadata':
        with pytest.raises(ValueError):drive()
        assert item._executor_event and 'take' not in calls
        # Chỉ đóng coroutine giả để giải phóng fixture kiểm thử.
        next(iter(owner._pending_tasks))._handler.close()
    elif point=='lost_guard':
        with pytest.raises(RuntimeError,match='guard đã hủy'):drive()
        assert 'take' in calls and 'callback' not in calls and not group.can_execute(item)
    else:
        assert drive()==1 and calls==['wait','selected','take','guard','callback','guard']
        assert group.can_execute(item) and not item._executor_event
    print(point,calls,owner.stop_requested,stop.is_set())
