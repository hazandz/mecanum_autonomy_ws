"""Một lượt riêng, không sử dụng bộ thử hay hàm đo của ứng viên."""
from pathlib import Path as P
import ctypes,os,sys,time
lib=ctypes.CDLL(None,use_errno=True)
rights=ctypes.c_uint64(2+sum(1<<b for b in range(4,15)))
fd=lib.syscall(444,ctypes.byref(rights),8,0)
assert fd>=0 and lib.prctl(38,1,0,0,0)==0 and lib.syscall(446,fd,0)==0
os.close(fd)
import ast,hashlib,json,traceback,dis,threading,contextlib,copy,random,xml.etree.ElementTree as X
from collections import Counter
J=P.cwd()
A=J.parent
R=A/'auto03-r01a-r06c-duplicate-corrective-f03-stop-20261223-01'
B=A/'auto03-r01a-combined-candidate-offline-20261223-01'
C=A/'auto03-r01a-critical-path-recovery-20261225-01'
F=P('ros2_ws/src/mecanum_nav_rl/mecanum_nav_rl/runtime_simulation/b23_runner.py')
L=J/'logs'
def h(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def load(p):return json.loads(p.read_bytes())
print(os.getpid(),time.monotonic(),h(J/'FREEZE.sha256'),flush=True)
def verify():
 rows=(J/'FREEZE.sha256').read_text().splitlines()
 for row in rows:
  q,k=row.split('  ',1)
  assert (J/k).resolve()==J/k and h(J/k)==q,k
 return len(rows)
print('Bất biến đầu',verify())
from mecanum_nav_rl.runtime_simulation import b23_runner as mod
from rclpy import executors as e
from rclpy.subscription import Subscription
from rclpy.callback_groups import MutuallyExclusiveCallbackGroup as Group
assert h(P(e.__file__))=='f0d655bdd32d4cc735a37fc46f0147b339b28aaacaa0de0d1ca8b3512de97002'
assert P(mod.__file__)==J/F and h(R/F)=='f40655493adc352355461e1c9d45373fb30e940b3c8bedb70901ca4d13de1c96'
def functions(p):
 t=ast.parse(p.read_bytes())
 return {n.name+'.'+m.name:ast.dump(m) for n in t.body if isinstance(n,ast.ClassDef) for m in n.body if isinstance(m,(ast.FunctionDef,ast.AsyncFunctionDef))}|{m.name:ast.dump(m) for m in t.body if isinstance(m,(ast.FunctionDef,ast.AsyncFunctionDef))}
def delta():
 a,b=functions(R/F),functions(J/F)
 diff={k for k in a.keys()|b.keys() if a.get(k)!=b.get(k)}
 print('Hàm đổi',sorted(diff))
 assert diff=={'_w1_snapshot','QueuedRunEvidence.record','spin_backend_status_executor_until_stopped','TrainingWorkerIO._spin_backend_status_executor'}
 assert (J/F).read_bytes().splitlines()[7524:7550]==(R/F).read_bytes().splitlines()[7524:7550]
 for k,v in load(J/'pins.json')['sources'].items():
  if k!=str(F):assert h(J/k)==h(P(v)),k
 assert 'allow_join=False' in (J/F).read_text()
 print('Python, nguồn native và oracle không đổi ngoài diff nêu trên')
def randomized():
 rng=random.Random(231002)
 tested=0
 for _ in range(1200):
  a=[rng.choice([None,True,False,1.25,0,'α']) for j in range(4)]
  b=[a,{'k':a},[a],tuple(a),b'CDR',float('-inf'),-0.0,1<<70]
  x={str(i):rng.choice(b) for i in range(rng.randrange(1,18))}
  x['A']=x['B']=a
  y=mod._w1_snapshot(rng.choice(sorted(mod._W1_EVENTS)),x)
  z=copy.deepcopy(x)
  x.clear()
  a.clear()
  assert y==z and y['A'] is y['B']
  tested+=1
 print('Bản sao và tham chiếu',tested)
def check_logs():
 for k in ['combined','target','extra','f01','backend','focus','receipt']:
  p=L/k
  xml=list(X.parse(p/'result.xml').iter('testcase'))
  assert all(len(x)==0 for x in xml)
  if k=='combined':
   assert (p/'selected.ids').read_bytes()==(B/'logs/selected.ids').read_bytes()
   assert (p/'deselected.ids').read_bytes()==(B/'logs/deselected.ids').read_bytes()
   assert (p/'out.log').read_text().rstrip().endswith('exit pytest 0') and (p/'monitor.txt').exists()
   print('Thiếu wait status combined, monitor lỗi. Không suy exit hệ điều hành.')
  else:assert load(p/'exit.json')['exit']==0
  if k=='f01':
   cases=Counter(s.split('\t')[2].split('/',1)[1] for s in (R/'ids.tsv').read_text().splitlines() if s.startswith(('focused3\t','cdr\t')))
   assert cases==Counter((p/'selected.ids').read_text().splitlines())
  if k in ('backend','focus','receipt'):
   assert [x.get('classname')+'.'+x.get('name') for x in xml]==(B/'logs'/(k+'.ids')).read_text().splitlines()
   assert all(x.get('result')=='completed' for x in xml)
   path=P(load(p/'cmd.json')['argv'][0])
   assert h(path)==load(J/'pins.json')['pins'][str(path)]
  print(k,len(xml))
def replay():
 d=load(L/'bench/result.json')
 src=P(load(C/'PINS.json')['Rebound']).parent/'worker-events.jsonl'
 stream=list(map(json.loads,src.read_bytes().splitlines()))
 x=[[row['event'],row['facts']] for row in stream[469:1113]]
 cases=[r[1]['iteration'] for r in x if r[0]=='PHYSICS_PAIR']
 assert cases==list(range(53,99))
 proof=hashlib.sha256(json.dumps(x*3,separators=(',',':'),ensure_ascii=False).encode()).hexdigest()
 assert len(d['runs'])==8
 for r in d['runs']:
  assert r['checksum']==proof and r['final']==0 and len(r['ages'])==1932
 for burst in (1,10):
  for p in (R/F,J/F):
   ages=sorted(i for r in d['runs'] if r['burst']==burst and r['source']==h(p) for i in r['ages'])
   assert len(ages)==3864
   print('Độ trễ hàng đợi ns',burst,h(p)[:8],ages[3670],max(ages))
 print('Không có đồng hồ chứng minh deadline runtime.')
def race():
 # Chèn STOP bằng trace tại STORE_ATTR, dùng _take_subscription thật và handle giả.
 ins=list(dis.get_instructions(e.Executor._wait_for_ready_callbacks))
 assert any(i.positions.lineno==821 and i.opname=='LOAD_FAST_CHECK' and i.argval=='subs_ready' for i in ins)
 class Obj:pass
 owner=Obj()
 owner._guard=Obj()
 owner._guard.trigger=lambda:None
 owner._work_tracker=contextlib.nullcontext()
 owner._tasks_lock=threading.Lock()
 owner._pending_tasks={}
 owner._is_shutdown=False
 owner.stop_requested=False
 calls=[]
 class Handle:
  def __enter__(self):return self
  def __exit__(self,*args):pass
  def take_message(self,t,raw):
   assert raw
   calls.append('take')
   return (b'wire',{'seq':3})
 item=Obj()
 item.handle=Handle()
 item.msg_type=bytes
 item.raw=True
 item._executor_event=False
 item._callback_type=Subscription.CallbackType.MessageOnly
 item.callback=lambda msg:calls.append(msg)
 item.callback_group=Group()
 item.callback_group.add_entity(item)
 def tracer(frame,event,arg):
  if event=='line' and frame.f_code is e.Executor._make_handler.__code__ and frame.f_lineno==573:
   assert not item._executor_event
   owner.stop_requested=True
   calls.append('STOP')
  return tracer
 def wait(**args):
  try:
   sys.settrace(tracer)
   job=e.Executor._make_handler(owner,item,None,lambda obj:e.Executor._take_subscription(owner,obj))
  finally:sys.settrace(None)
  assert job in owner._pending_tasks and item._executor_event
  calls.append('Task')
  return job,item,None
 owner.wait_for_ready_callbacks=wait
 stop=threading.Event()
 mod.spin_ready_callback_batch(owner,max_callbacks=1,budget_ns=2000000,wait_timeout_s=.01,allow_wait=lambda n:not stop.is_set())
 print('Phản ví dụ STOP trước đổi cờ',calls)
 assert calls==['STOP','Task','take',b'wire']
 print('P0 F03 OPEN. Task thực, handle tổng hợp, không dùng DDS thật.')
errors=[]
for f in (delta,randomized,check_logs,replay,race):
 try:f()
 except BaseException:
  traceback.print_exc()
  errors.append(f.__name__)
print('Bất biến cuối',verify(),'lỗi kiểm tra',errors,'NO-GO')
sys.exit(1 if errors else 0)
