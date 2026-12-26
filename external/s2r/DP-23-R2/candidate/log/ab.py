"""Kịch bản chạy y hệt trên bản gốc và ứng viên, chỉ ở biên thử."""
import os,sys,time,ast,json,select,contextlib
from types import SimpleNamespace as NS
from pathlib import Path
C=Path.cwd()
sys.path[:0]=[str(C/'checks'),str(C/'src')]
from processes import Trial
from channel import now,Channel,report
from supervisor import supervise
from host import Host,Relay
from wire import require
import manager as m,threading,boundary
from guards import SEC
assert not m.RUNTIME and sys.flags.isolated and sys.dont_write_bytecode
dest=Path(sys.argv[1])
dest.mkdir()
def save(name,data):
 with (dest/(name+'.json')).open('x') as f:json.dump(data,f)
def guard():
 assert time.monotonic()+400<float(os.environ['DEADLINE'])
 assert not Path('/proc/self/task',str(os.getpid()),'children').read_text().strip()
def note(*args):os.write(w,(json.dumps([now(),os.getpid(),*args])+'\n').encode())
class Batch:
 kind='SYNTHETIC'
 def process(self,role,spec,channels,link,err):
  sys.setprofile(None)
  k,pins=link.recv(spec[5]+SEC)
  assert k=='bind'
  if role!='collector':
   assert select.select([channels[role]],[],[],1)[0]
   link.send('done',role)
   return
  h=Host(None,spec,{},link,{k:tuple(v) for k,v in pins.items()},err)
  def observe(frame,event,arg):
   if event=='return' and frame.f_code==report.__code__:
    note('pipe',str(frame.f_locals['err']))
    if case=='stage_throw':note('end')
  sys.setprofile(observe)
  for k,v in events:
   if k=='raise':raise ValueError(v)
   if k=='close':link.sock.close()
   else:
    try:h.emit(k,v)
    except OSError as e:
     note('send_error',k,str(e))
     assert case.endswith('loss')
     continue
   note('sent',k,v)
  sys.setprofile(None)
  note('end')
 def verify(self,*args):raise AssertionError('unexpected verifier')
steps=[('stage',i) for i in range(1,5)]
bad=('stage',2)
fail=('failure','later')
receipt=('receipt',{'test':True})
cases=[
 ('stage_first',[bad,fail],['stage','later']),
 ('failure_first',[fail,bad],['later','stage']),
 ('duplicate',steps+[receipt,receipt,fail],['receipt/ambiguous','later']),
 ('receipt_then_failure',steps+[receipt,fail],['later']),
 ('stage_loss',[bad,('close',None),fail],['stage','later']),
 ('loss',[('close',None),fail],['later']),
 ('stage_throw',[bad,('raise','exception')],['stage','exception']),
 ('two_failures',[bad,fail,('failure','last')],['stage','later','last']),
 ('stage_only',[bad],['stage']),
 ('ok',[],[]),('ipc',[],['timeout'])]
failed=[]
for case,events,want in cases:
 guard()
 r,w=os.pipe2(os.O_NONBLOCK)
 order=[]
 def barrier(frame,event,arg):
  if event!='return' or frame.f_code!=Channel.send.__code__ or frame.f_locals['k']!='bind':return
  if frame.f_locals['self'].peer!=frame.f_locals['data']['collector'][0]:return
  # Tạm nhường CPU tại điểm trả về bind cuối, không đổi poll hoặc logic xử lý.
  end=now()+SEC
  while now()<end and select.select([r],[],[],max(0,(end-now())/SEC))[0]:
   order.extend(map(json.loads,os.read(r,8192).splitlines()))
   if order[-1][2]=='end':break
  order.append([now(),os.getpid(),'resume'])
  sys.setprofile(None)
 if events:sys.setprofile(barrier)
 try:res=supervise(Batch() if events else Trial(case),4*SEC if case=='ipc' else 8*SEC)
 finally:
  sys.setprofile(None)
  os.close(w)
  os.close(r)
 res.update(expected=want,sender=order,script=events)
 save('A_'+case,res)
 guard()
 assert res['residue']=={} and res['end']<res['hard']
 assert set(res['exits'])=={e[2] for e in res['trace'] if e[1]=='reap' and e[3]}
 if events:
  assert order[-2][2]=='end' and order[-1][2]=='resume'
  assert all(t[1]==res['owners']['collector'] for t in order[:-1])
  assert all(e[0]>=order[-1][0] for e in res['trace'] if e[1] in ('collector','failure'))
  if fail in events:assert any(t[2]=='pipe' for t in order)
 ok=res['ACK']==(case=='ok') and res['first']==next(iter(want),None) and all(x in res['errors'] for x in want)
 if want and ok:ok &= [x for x in res['errors'] if x in want]==want
 if case=='ok':assert not res['errors'] and len(res['exits'])==5
 if not ok:failed.append(case)
 print('A',case,'PASS' if ok else 'FAIL',want,res['errors'],res['ACK'],flush=True)

# Chỉ trích hàm con PostUpdate và phương thức đọc/đóng, không tạo Live.
tree=ast.parse((C/'src/boundary.py').read_text())
cls=next(n for n in tree.body if isinstance(n,ast.ClassDef) and n.name=='Live')
send,=[n for n in ast.walk(cls) if isinstance(n,ast.FunctionDef) and n.name=='send']
shell=ast.parse('def callback(self,post):\n return send\nclass Stub:\n pass')
shell.body[0].body.insert(0,send)
shell.body[1].body=[n for n in cls.body if isinstance(n,ast.FunctionDef) and n.name in ('info','close')]
scope=vars(boundary).copy()
exec(compile(shell,'src/boundary.py','exec'),scope)
def describe(e):return str(e) if e is not None else None
def probe(case,actions,want):
 guard()
 trace=[]
 def log(*a):trace.append([now(),*a])
 def shutdown(obj):
  log('end_owner')
  if 'during' in case:call('ipc')
  if 'raise' in case:raise OSError('end/error')
  return 'shutdown' not in case
 def post(x):raise OSError('ipc/first')
 b=scope['Stub']()
 b.error_lock=threading.Lock()
 b.obj=1
 b.error=b.entities=None
 b.lib=NS(end_owner=shutdown,local_info=lambda obj:b'')
 cb=scope['callback'](b,post)
 def call(a):
  log('callback',a)
  cb(1,2,3,4,None if a=='invalid' else [1])
  log('stored',describe(b.error))
 def relay(a):
  e=ValueError(a)
  log('fail',a)
  h.relay.fail(e)
  log('stored',describe(h.relay.error))
 h=Host(NS(kind='SYNTHETIC',attach=lambda *args:None,open=lambda x:None,gz_node=1,ros_node=2,info=lambda:None),('sid',1,'hash','part',1,now(),os.getpid()),{},None,{},None)
 io=NS(attach=lambda *args:None,ordered=lambda end:contextlib.nullcontext(now()))
 actual=[]
 for action in actions:
  try:
   if action in ('ipc','invalid'):call(action)
   elif action in ('info','close'):
    log(action)
    getattr(b,action)()
    log('return',action)
   elif action=='prepare':h.prepare(io,1,'sid','hash',now()+SEC)
   elif action=='activate':h.activate(io,None,1)
   else:relay(action)
  except Exception as e:
   actual.append(str(e))
   log('raised',action,str(e),getattr(e,'__notes__',[]))
 data=dict(expected=want,actual=actual,trace=trace,stored=describe(b.error),relay=describe(h.relay.error),
           secondary=[str(x) for obj in (b,h.relay) for x in getattr(obj.error,'__notes__',[])])
 save('B_'+case,data)
 ok=actual==want
 later=dict(two=['postupdate'],reverse=['ipc/first'],near_shutdown=['shutdown'],during_shutdown=['shutdown'],
            near_raise=['end/error'],relay=['beta'],relay_reverse=['alpha'],activate=['beta']).get(case,[])
 ok &= data['secondary']==later
 if case=='late':ok &= data['stored']=='ipc/first'
 if not ok:failed.append(case)
 print('B',case,'PASS' if ok else 'FAIL',want,actual,data['secondary'])
for args in [
 ('two',['ipc','invalid','info'],['ipc/first']),
 ('reverse',['invalid','ipc','info'],['postupdate']),
 ('near',['info','ipc','close'],['ipc/first']),
 ('near_shutdown',['info','ipc','close'],['ipc/first']),
 ('during_shutdown',['info','close'],['ipc/first']),
 ('near_raise',['info','ipc','close'],['ipc/first']),
 ('raise',['close'],['end/error']),
 ('normal',['info','close'],[]),
 ('shutdown',['close'],['shutdown']),
 ('late',['close','ipc','info'],['ipc/first']),
 ('relay',['alpha','beta','prepare'],['alpha']),
 ('relay_reverse',['beta','alpha','prepare'],['beta']),
 ('activate',['alpha','beta','activate'],['alpha'])]:probe(*args)
guard()
print('Sai khác',failed)
sys.exit(int(bool(failed)))
