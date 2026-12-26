"""Kiểm độc lập trên callback, đồng hồ tổng hợp, không tạo context."""
import os,sys,hashlib,inspect,ctypes,json,threading,traceback
from pathlib import Path as P
from concurrent.futures import ThreadPoolExecutor
lib=ctypes.CDLL(None,use_errno=True)
assert lib.syscall(444,0,0,1)>=3
mask=ctypes.c_uint64(2+sum(1<<b for b in range(4,15)))
fd=lib.syscall(444,ctypes.byref(mask),8,0)
assert fd>=0 and lib.prctl(38,1,0,0,0)==0 and lib.syscall(446,fd,0)==0
os.close(fd)
def audit(event,args):
 if event in ('socket.connect','socket.bind','os.system','subprocess.Popen','os.exec','os.fork','os.posix_spawn'):raise PermissionError(event)
sys.addaudithook(audit)
import mecanum_nav_rl.runtime_simulation as pkg
C=R=P.cwd()
k=P('ros2_ws/src/mecanum_nav_rl/mecanum_nav_rl/runtime_simulation/b23_runner.py')
old=False
rec={'new_source_sha256':'4ebe1bb805b4e718cfaa341b58294e8bd2a59ae5cec6e27ffb7abfb1b508a6cb'}
import test_r3 as t
import pytest
for fn in [t.setup_io,t.Msg,t.decode,t.runner.TrainingWorkerIO.observed_callback,t.runner.TrainingWorkerIO._deliver_future_receipts_after_clock,t.ig.LocalTrainingIngress._on_receipt_wire,t.ig.LocalTrainingIngress._accept_receipt,t.ig.LocalTrainingIngress._resolve_application]:
 p=P(inspect.getfile(fn)).resolve()
 h=hashlib.sha256(p.read_bytes()).hexdigest()
 print(fn.__qualname__,p,h)
 if p.name=='b23_runner.py':
  assert p==(R if old else C)/k and h==rec[('base' if old else 'new')+'_source_sha256']
 if p.name=='local_training_ingress.py':assert p==R/k.parent/p.name and h=='665ff42614a0a2d5edc0613b922d25f065bfcc7eda3c28790426dbaad18d8f43'
def sample(patch,hold=True):
 f,w,s,b,a=t.setup_io(patch)
 w._r06c_held_receipts=[]
 if hold:
  w.fault_hooks=('hold_observation0_adjacent_receipt_until_reset_deadline',)
  w._r06c_hold_after_sequence=33
  w._r06c_reset_deadline_ns=15000*t.MS
  w._r01a_smoke=w._r01a_standstill_receipt_yield=False
 w.emit=lambda k,v:f.events.append((k,v))
 n=[]
 f.ingress.application_ready_callback=lambda key,ns:n.append((key,ns))
 return f,w,s,b,a,f.ingress,n,w._pending_future_receipts
def status(f,i):
 f.ingress.on_ground_truth(f.gt())
 f.ingress.on_backend(t.t.applied_status(f) if i==97 else f.backend(iteration=i,sequence=i),received_steady_ns=f.clock.steady)
def snapshot(q,w):
 return (tuple(q._receipt_bytes.items()),tuple(q._receipt_views.items()),tuple(q.receipts),tuple(q._receive_ros_by_steady.items()),q._last_receipt_sequence,q._last_receipt_stamp_ns,q.admission_state,tuple(q._application_bytes.items()),tuple(q._unresolved_applications.items()),repr(w._r06c_held_receipts))
def check(path,first,probe):
 with pytest.MonkeyPatch.context() as patch:
  pump=t.t.Pump(patch)
  f,w,s,b,a,q,n,fifo=sample(patch)
  def send(payload,seq):
   if path:w.ros_now=lambda:0
   buf=bytearray(payload)
   s(memoryview(buf),dict(t.INFO,publication_sequence_number=seq))
   buf[:]=bytes(len(buf))
   if path:
    assert fifo[-1][-1]==payload and type(fifo[-1][-1]) is bytes
    w.ros_now=lambda:f.clock.ros
    w._deliver_future_receipts_after_clock()
  if first:send(b,10)
  def dispatch(i):
   if i:f.advance()
   status(f,97+i)
  pump.deliver=dispatch
  pump.run(probe=probe)
  assert pump.done==[0,1] and pump.probes.count('backend_ready_dispatch')==2*probe
  if not first:send(b,10)
  view=q._receipt_views[34]
  snap=snapshot(q,w)
  saved=q._receipt_bytes[34]
  assert saved==b and view.received_steady_ns==(1999 if first else 2009)*t.MS
  if old:
   with pytest.raises(RuntimeError,match='could not isolate') as e:send(b,11)
   assert any(x.lineno==7529 for x in traceback.extract_tb(e.value.__traceback__))
   assert len(fifo)==int(path)
  else:
   for i in range(11,15):
    f.advance(t.MS)
    send(b,i)
    assert not fifo and not q.fault
  assert snapshot(q,w)==snap and q._receipt_views[34] is view and q._receipt_bytes[34] is saved
  fact=q.application_for_receipt(view)
  assert fact['received_ns']==2000000000 and fact['state'].applied_physics_iteration==97 and n==[(34,2000000000)]
  assert len(w._r06c_held_receipts)==1 and not q.receipts
  print(sys.argv[1],path,first,probe,'lỗi 7529' if old else 'bỏ qua','giữ',len(w._r06c_held_receipts),'FIFO',len(fifo),n,'chẩn đoán DDS',w._last_dds_publication_sequences[t.TOPIC])
  if old:return
  c,d=[t.encode(f.receipt(i)) for i in [35,36]]
  if path:w.ros_now=lambda:0
  for v in [b,c,b,c,b,d,c]:s(v,t.INFO)
  if path:
   assert [x[3].final_publish_sequence for x in fifo]==[34,35,34,35,34,36,35]
   w.ros_now=lambda:f.clock.ros
   w._deliver_future_receipts_after_clock()
  assert not fifo and not q.fault and list(q._receipt_views)==[34,35,36] and not q.receipts
  assert [x['final_publish_sequence'] for x in w._r06c_held_receipts]==[34,35,36]
  assert n==[(34,2000000000)] and q._receipt_views[34] is view
  assert [sum(a==k for a,_ in f.events) for k in ('RECEIPT_RECEIVED','B23_R06C_OBSERVATION0_RECEIPT_WITHHELD_FROM_B1','NATIVE_APPLICATION_JOINED')]==[3,3,1]
def negative(case):
 with pytest.MonkeyPatch.context() as patch:
  f,w,s,b,a,q,n,fifo=sample(patch)
  status(f,97)
  v=s(b,t.INFO)
  info=t.INFO
  data=b
  err=RuntimeError
  if case in ('time','key','clone','padding','exception','semantic'):
   w.ros_now=lambda:0
   s(a if case=='padding' else b,info)
   s(t.encode(f.receipt(35)),info)
   w.ros_now=lambda:f.clock.ros
   entry=list(fifo[0])
   err=ValueError
   if case=='time':entry[1]+=1
   if case=='key':entry[3].final_publish_sequence+=1
   if case=='semantic':entry[3].header.stamp.nanosec+=1
   if case=='clone':entry[4]=bytes(bytearray(b))
   if case=='exception':
    def fail(*args,**kw):raise ArithmeticError('lỗi kiểm soát')
    patch.setattr(q,'_on_receipt_wire',fail)
    err=ArithmeticError
   fifo[0]=tuple(entry)
   kept=tuple(fifo)
   with pytest.raises(err):w._deliver_future_receipts_after_clock()
   assert len(fifo)==2 and all(x is y for x,y in zip(kept,fifo)) and not w._future_receipt_dispatch_active
  else:
   if case=='older':f.clock.steady+=499*t.MS+1
   if case=='stale':info=dict(info,received_timestamp=t.SYSTEM-500*t.MS-1)
   if case=='future':info=dict(info,received_timestamp=t.SYSTEM+1);err=ValueError
   if case=='stamp':f.clock.ros+=500*t.MS+1
   if case=='owner':q.safe_stop_source_id+=1
   if case=='generation':q.lifecycle.runtime_generation+=1
   if case=='deadline':w._r06c_reset_deadline_ns+=1
   if case=='anchor':w._r06c_hold_after_sequence-=1
   if case=='override':
    f.advance()
    m=f.backend(iteration=98,sequence=98)
    m.local_zero_override=True
    m.applied_receipt_valid=True
    with pytest.raises(ValueError):q.on_backend(m)
    assert q.fault
   if case=='bad':data=b[:8];err=(RuntimeError,ValueError)
   if case=='empty_view':q._receipt_views.clear()
   if case=='padding_direct':data=a;err=ValueError
   with pytest.raises(err):s(data,info)
  assert n==[(34,2000000000)] and len(w._r06c_held_receipts)==1 and q._receipt_bytes[34]==b
  print('từ chối',case,'FIFO',len(fifo),'fault',bool(q.fault))
def extra():
 with pytest.MonkeyPatch.context() as patch:
  f,w,s,b,a,q,n,fifo=sample(patch)
  v=s(b,t.INFO)
  f.clock.steady+=499*t.MS
  f.clock.ros+=500*t.MS
  assert s(b,dict(t.INFO,received_timestamp=t.SYSTEM-500*t.MS)) is None and q._receipt_views[34] is v
  print('biên 500 ms')
 with pytest.MonkeyPatch.context() as patch:
  f,w,s,b,a,q,n,fifo=sample(patch,False)
  obj=t.decode(b,t.Msg)
  v=q.on_receipt(obj,received_ns=f.clock.steady)
  assert v is q.receipts[0] and len(q._receipt_bytes)==1 and q._receipt_bytes[34]!=b
  print('API object riêng',t.offsets(b,q._receipt_bytes[34]))
 with pytest.MonkeyPatch.context() as patch:
  f,w,s,b,a,q,n,fifo=sample(patch,False)
  status(f,97)
  w.ros_now=lambda:0
  for x in [b,b,t.encode(f.receipt(35))]:s(x,t.INFO)
  w.ros_now=lambda:f.clock.ros
  def drain():return w._deliver_future_receipts_after_clock(yield_after_safe_stop=True)
  with ThreadPoolExecutor(max_workers=1) as pool:
   for i in [3,2]:
    old_head=fifo[0]
    with q.lock:assert pool.submit(drain).result(timeout=2) is False
    assert fifo[0] is old_head and len(fifo)==i and not w._future_receipt_dispatch_active
    assert drain() is True and len(fifo)==i-1
  assert drain() is None and not fifo and [v.final_publish_sequence for v in q.receipts]==[34,35]
  assert w._r01a_receipt_ingress_busy_count==2 and n==[(34,2000000000)]
  print('BUSY 2 lần, giữ thứ tự 34/35',n)
for path in (False,True):
 for first in ((False,) if old else (False,True)):
  for probe in ((False,) if old else (False,True)):check(path,first,probe)
if not old:
 for c in 'time key clone padding exception semantic older stale future stamp owner generation deadline anchor override bad empty_view padding_direct'.split():negative(c)
 extra()
print('OK',sys.argv[1])
