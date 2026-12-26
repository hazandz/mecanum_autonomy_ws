"""Đối chứng nguồn trước sửa. Không init ROS, không có tiến trình robot."""
from types import SimpleNamespace as N
from pathlib import Path
import time,contextlib,threading,os,sys,hashlib,json,dis,sysconfig
def restrict(event,a):
 if event in ('socket.connect','socket.bind','subprocess.Popen','os.system','os.exec','os.fork','os.posix_spawn'):raise PermissionError(event)
sys.addaudithook(restrict)
import rclpy.executors as E, rclpy.callback_groups as G, rclpy.task as T
from rclpy.impl.implementation_singleton import rclpy_implementation as native
from mecanum_nav_rl.runtime_simulation import b23_runner as r
from mecanum_nav_rl.runtime_safety import final_twist_publisher_node as f
from mecanum_nav_rl_interfaces.msg import SafetyLifecycleState, CommandEnvelope
from builtin_interfaces.msg import Time
W=Path(sys.argv[1])
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
m={str(W/p):s for s,p in (l.split('  ',1) for l in (W/'SHA256SUMS').read_text().splitlines())}
m.update(json.loads((W/'pins.json').read_text())['pins'])
print('PID',os.getpid(),sys.version,sysconfig.get_config_var('SOABI'))
for mod in (r,f,E,G,T,native,sys.modules[CommandEnvelope.__module__],sys.modules[SafetyLifecycleState.__module__]):
 p=Path(mod.__file__).absolute()
 print(mod.__name__,p,sha(p),m.get(str(p))==sha(p))
 if mod in (r,f,E,G,T,native):assert m[str(p)]==sha(p)
assert W in Path(r.__file__).parents and W in Path(f.__file__).parents
print('821',[(i.opname,i.argrepr) for i in dis.get_instructions(E.Executor._wait_for_ready_callbacks) if i.positions.lineno==821])
print('Thư viện',[(s,sha(Path(s))) for s in sorted({l.split()[-1] for l in Path('/proc/self/maps').read_text().splitlines() if '/opt/ros/' in l and any(k in l for k in ('/librcl.so','/librmw.so','/_rclpy_'))})])
# Khung pulse trống và không có marker/result, sau khi quan sát lỗi worker.
# Không tạo worker hoặc file trạng thái giả. So sánh quyền Final tại cùng trạng thái local.
start=time.monotonic_ns()
w=r._WorkerCleanupWindow(Path('tmp'),'run','inv',start+180_000_000_000,start)
w.watch()
try:
 print('cận khi thiếu pulse',w.wait_end(start+120_000_000_000)-start)
 try:w.poll(final=True)
 except ValueError as err: print('không có receipt',err,w.inhibit_confirmed,w.deadline-start)
 else:raise AssertionError
 assert not w.inhibit_confirmed and w.bound and w.deadline==start+60_000_000_000
finally:w.close()
def dispatch(label,admitted=True,stale=False):
 calls=[]
 life=SafetyLifecycleState()
 life.episode_generation,life.reset_epoch,life.runtime_generation=1,2,3
 life.primary_state=life.PRIMARY_ACTIVE
 life.barrier_state=life.BARRIER_READY
 life.motion_permitted=True
 life.header.stamp=Time(sec=2,nanosec=10000000)
 envelope=CommandEnvelope()
 envelope.source=envelope.SOURCE_POLICY
 envelope.sequence=1
 envelope.source_instance_id=33
 envelope.episode_generation,envelope.reset_epoch,envelope.runtime_generation=1,2,3
 envelope.header.frame_id='base_link'
 envelope.header.stamp=Time(sec=2,nanosec=10000000)
 envelope.twist.linear.x=0.01
 n=N(_identity=life,_local_training=True,_local_admitted=admitted,_policy_source=33,_safe_stop_source=44,
   _session_id='run',_final_publish_sequence=52,_publisher_instance_id=55,_scan_period_ns=100000000,_physics_step_ns=10000000,
   _cmd_pub=N(publish=lambda v:calls.append(('cmd',v.linear.x))),
   _receipt_pub=N(publish=lambda v:calls.append(('receipt',v.final_publish_sequence))),
   _emit=lambda e,a:calls.append(e),get_logger=lambda:N(error=lambda msg:calls.append(msg)),
   get_clock=lambda:N(now=lambda:N(nanoseconds=2020000000,to_msg=lambda:Time(sec=2,nanosec=20000000))))
 n._identity_received_ns=time.monotonic_ns()-(500000001 if stale else 0)
 # Lỗi bên ngoài không phải đầu vào callback. Không gán hoặc xóa cờ khi mô hình hóa lỗi.
 f.FinalTwistPublisherNode._on_accepted(n,envelope)
 print(label,calls)
 return calls
normal=dispatch('đối chứng đủ điều kiện cục bộ')
assert normal[:2]==[('cmd',0.01),('receipt',53)]
assert normal==dispatch('giả thiết worker chết trước callback, Final chưa nhận dừng')
assert not dispatch('đã khóa cục bộ',False)
assert not any(type(x) is tuple for x in dispatch('lifecycle quá tuổi',stale=True))
print('Chỉ chứng minh hai trạng thái cùng đầu vào cho kết quả giống nhau. Không thực hiện Safety, DDS, crash, actuator.')
# Lịch STOP trên nguồn W1 và API Task thật, handle tổng hợp.
class Handle:
 def __enter__(self):return self
 def __exit__(self,*a):pass
 def take_message(self,*a):
  seq.append('take')
  return b'wire',{}
class Obj:pass
for phase in ('bình thường','trước chọn','sau chọn'):
 seq=[]
 owner=Obj()
 owner._guard=N(trigger=lambda:None)
 owner._is_shutdown=False
 owner._tasks_lock=threading.Lock()
 owner._pending_tasks={}
 owner._work_tracker=contextlib.nullcontext()
 owner.stop_requested=False
 sub=Obj()
 sub._callback_type=E.Subscription.CallbackType.MessageOnly
 sub.handle=Handle()
 sub.callback_group=G.MutuallyExclusiveCallbackGroup()
 sub.callback_group.add_entity(sub)
 sub.raw=True
 sub.msg_type=bytes
 sub.callback=seq.append
 def wait(**kw):
  seq.append('wait')
  if phase=='trước chọn':owner.stop_requested=True;seq.append('STOP')
  task=E.Executor._make_handler(owner,sub,None,lambda obj:E.Executor._take_subscription(owner,obj))
  assert task in owner._pending_tasks and sub._executor_event
  seq.append('Task')
  if phase=='sau chọn':owner.stop_requested=True;seq.append('STOP')
  return task,sub,N(get_name=lambda:'tổng hợp')
 owner.wait_for_ready_callbacks=wait
 n=r.spin_ready_callback_batch(owner,wait_timeout_s=.01,budget_ns=2000000,max_callbacks=1)
 print(phase,n,seq)
 assert n==1 and seq[-2:]==['take',b'wire']
