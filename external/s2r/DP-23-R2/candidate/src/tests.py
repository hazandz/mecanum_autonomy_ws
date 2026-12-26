"""Chỉ mô phỏng biên. Không nạp thư viện live hoặc dùng PID hệ thống."""
import sys,io,signal,os,re,ast,copy
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parent))
def offline(event,args):
 if event.startswith(('socket.','subprocess.','os.kill','os.system','ctypes.dlopen')):raise RuntimeError(event)
import manager as m
sys.addaudithook(offline)
from guards import Clock,Stability,Observer,MS,SEC,WORLD
from watchdog import Watchdog,Deadline,SessionLink,external_entry
from engine import Window,reconstruct
from contracts import dump,parse,sha
from assets import C,verify
RUN=sys.argv[1]
FIX=(m.assets.REF if RUN=='fixture' else C)/RUN/'SYNTHETIC'
SID='95b58b76-6b34-43e9-94fb-15d09cc26ec4'
E=75
DIGEST=verify()
PART='dp15_'+SID.replace('-','')
G='/b2/scan\tgz.msgs.LaserScan\t/'+PART
R='31'*16
K='42'*16
ZERO=(0.,)*12
def reject(label,fn,*args):
 try:fn(*args)
 except (ValueError,RuntimeError) as e:
  assert str(e)==label,(e,label)
  print('Bác',label)
  return
 raise AssertionError(label)
def T10():
 c=Clock(E,0)
 c.update(0,E,0)
 reject('stall',c.witness,1,E)
 c.update(10,E,100)
 assert c.witness(10+200*MS-1,E)==(100,10)
 reject('stall',c.witness,10+200*MS,E)
 c.update(10+200*MS,E,100)
 reject('clock/abort',c.check,10+SEC,E)
 c=Clock(E,0)
 c.update(1,E,500)
 reject('rollback/mono',c.check,0,E)
 reject('epoch',c.check,1,E+1)
 reject('rollback/sim',c.update,2,E,499)
def T11():
 p=Stability(1,2)
 for i in range(20):p.add((1,2),i,i*10*MS,ZERO)
 assert not p.stable
 p.add((1,2),20,200*MS,ZERO)
 assert p.stable
 for j,x in [(0,.010001),(1,-.011),(2,.020001),(3,.050001),(4,-.050001),(5,.020001),(6,.011),(11,.021),(8,float('nan'))]:
  v=list(ZERO)
  v[j]=x
  reject('state' if j==8 else 'drift',copy.deepcopy(p).add,(1,2),21,210*MS,v)
 reject('iteration',copy.deepcopy(p).add,(1,2),22,220*MS,ZERO)
 reject('state',copy.deepcopy(p).add,(1,3),21,210*MS,ZERO)
 p.add((1,2),21,210*MS,(.009,)+ZERO[1:])
 reject('drift',p.add,(1,2),22,220*MS,(.012,)+ZERO[1:])
def proof():
 return dict(session=SID,scene=WORLD,partition=PART,domain=91,world=1,link=2,isolated=True,
   epoch=E,manifest=DIGEST,processes={'sv':(11,101,51),'br':(12,102,52),'co':(13,103,53)},owners=dict(server='sv',bridge='br',collector='co'),
   transport={(ch,o):(o+ch,'ipc-'+o) for ch in ('scan','clock') for o in ('server','bridge','collector')},
   ros=dict(scan=('/','bridge',R),clock=('/','bridge',K)))
GRAPH=[('P','/b2/scan','sv','serverscan','gz.msgs.LaserScan','ipc-server'),
 ('S','/b2/scan','br','bridgescan','gz.msgs.LaserScan','ipc-bridge'),
 ('S','/b2/scan','co','collectorscan','gz.msgs.LaserScan','ipc-collector'),
 ('R','/scan','/','bridge','sensor_msgs/msg/LaserScan',R),
 ('P','/clock','sv','serverclock','gz.msgs.Clock','ipc-server'),
 ('S','/clock','br','bridgeclock','gz.msgs.Clock','ipc-bridge'),
 ('R','/clock','/','bridge','rosgraph_msgs/msg/Clock',K)]
def T12():
 o=Observer(proof(),SID,91,PART)
 o.graph(0,GRAPH)
 o.graph(40*MS,GRAPH)
 reject('observer/gap',o.fresh,80*MS+1)
 for i,row in enumerate(GRAPH):
  reject('endpoint',o.graph,40*MS,GRAPH[:i]+GRAPH[i+1:])
  reject('endpoint',o.graph,40*MS,GRAPH[:i]+[row[:-1]+('foreign',)]+GRAPH[i+1:])
 reject('endpoint',o.graph,40*MS,GRAPH+[GRAPH[1]])
 reject('endpoint',o.graph,40*MS,[GRAPH[0],GRAPH[2]]+GRAPH[2:])
 reject('GID',o.source,'R',K)
 reject('GID',o.source,'C',R)
 reject('G',o.source,'G',G+'x')
 reject('isolation',Observer,proof(),SID,90,PART)
 reject('isolation',Observer,proof(),SID,91,PART+'a')
 reject('isolation',Observer,dict(proof(),scene=WORLD[:-1]+('other',)),SID,91,PART)
class Fake:
 kind='SYNTHETIC'
 def __init__(self,case='ok'):
  self.case=case
  self.t=0
  self.rows={11:(10,1000,101,51,11),12:(11,1000,102,52,12),13:(12,1000,103,53,13)}
  self.wd=Watchdog(self,0,10,1000)
 def now(self):return self.t
 def attest(self,*args):
  assert args==(SID,E,DIGEST)
  return proof(),91,PART
 def subreaper(self):return self.case!='nosub'
 def census(self):return self.rows.copy()
 def send(self,fd,sig):
  if self.case=='gone':raise ProcessLookupError('gone')
  if self.case=='denied':raise PermissionError('denied')
  return self.case!='send'
 def exit_reap(self,fd,start,end):
  assert self.t<end<=90*SEC and start==fd+50
  return (int(self.case) if self.case in ('81','82','-9') else 0,self.case!='reap')
 def ack(self,r,end):return self.case!='ack'
 def bind(self,cap,epoch):
  self.cap=cap
  self.step=0
 def poll(self,end):
  self.step+=1
  n=self.step
  self.t=n*10*MS
  cap=self.cap
  if n%2:cap.event('O',self.t,E,GRAPH)
  if n==10 and self.case=='prior':cap.event('G',self.t,E,(FIX/'0.G').read_bytes(),G)
  if n<=1200:
   cap.event('P',self.t,E,((1,2),n,self.t,ZERO))
   cap.event('C',self.t,E,self.t,K)
  if 100<=n<=1200 and n%10==0:
   i=n//10-10
   for side in ('G','R'):
    cap.event(side,self.t,E,(FIX/f'{i}.{side}').read_bytes(),G if side=='G' else R)
   cap.jobs.join()
 def detach(self):return self.case!='detach'
 def cleanup(self,end):
  if self.case!='residue':self.rows={}
  return self.case!='cleanup'
def T14():
 for case in ('ok','denied','gone','send','nosub','reuse','foreign','pidfd'):
  f=Fake(case)
  w=f.wd
  if case!='nosub':w.scan()
  if case=='reuse':f.rows[12]=(11,1000,999,52,12)
  if case=='foreign':f.rows[12]=(80,1000,102,52,12)
  if case=='pidfd':f.rows[12]=(11,1000,102,52,15)
  w.stop(12,signal.SIGINT)
  assert (w.history[-1][0]=='DISPATCHED')==(case=='ok') and bool(w.failures)==(case!='ok')
  print(case,w.history[-1],w.failures)
ACK=dict.fromkeys(('drain','flush','fsync','readback','detached','clean','window','observed'),True)
def T15():
 for stage,limit in enumerate((35,65,70,75,90)):
  d=Deadline(0)
  d.check(stage,limit*SEC-1)
  reject('timeout',d.check,stage,limit*SEC)
 for case in ('81','82','-9','escalation','timeout'):
  f=Fake(case)
  w=f.wd
  w.scan()
  if case=='escalation':
   for sig in (signal.SIGINT,signal.SIGTERM,signal.SIGKILL):w.stop(12,sig)
  if case=='timeout':f.t=90*SEC
  f.cleanup(None)
  assert not w.finish(ACK)
  print(case,w.failures)
def T16():
 for case in ('ok','reap','residue','ack',*ACK):
  f=Fake(case)
  w=f.wd
  w.scan()
  f.cleanup(None)
  assert w.finish({k:v for k,v in ACK.items() if k!=case})==(case=='ok')
  print(case,w.failures)
 for case in ('fsync','hash'):
  out=m.Output(C/(RUN+'-'+case))
  w=Window(SID,E,DIGEST,out.raw,pin_factory=lambda *a:m.measurement(*a,'SYNTHETIC'))
  rec={}
  with (patch('os.fsync',side_effect=OSError('fsync')) if case=='fsync' else patch('manager.assets.ct.read',return_value=b'corrupt')):
   try:out.seal(w,{},rec)
   except (OSError,ValueError) as e:assert str(e)==case
   else:raise AssertionError(case)
  assert not rec.get('readback')
  print(case,rec)
def T17():
 reject('RUNTIME_NOT_APPROVED',m.live_entry,None,None,None,None,None,None)
 src='\n'.join((C/'src'/n).read_text() for n in ('probe.cpp','ingress.cpp','manager.py','guards.py','watchdog.py'))
 symbols='\n'.join((C/'native'/n).read_text() for n in ('probe.symbols','ingress.symbols'))
 for bad in ('cmd_vel','ControlWorld','SetWorldPose','SetLinearVelocity','SetAngularVelocity',
             'SetComponentData','CreateComponent','WorldPoseCmd','VelocityCmd','Request\u0028','SetPaused','RunOnce','create_client','pidfd_send_signal','os.kill('):
  assert bad not in src+symbols,bad
 for name in ('Probe::PostUpdate','EnableVelocityChecks','worldPose','WorldLinearVelocity','WorldAngularVelocity','SubscribeRaw','TopicInfo',' T attach',' T detach',' T inspect_graph',' T configure_owner','SerializedMessage'):
  assert name in symbols,name
 for x in ('Manager().run','io.bind(','self.lib.attach(','cap.event(','self.jobs.put_nowait','self.w.receive(','out.seal(','wd.finish('):assert x in src
 e=(C/'src/engine.py').read_bytes()
 assert e.replace(b',pin_factory=identity',b'').replace(b'self.pin = pin_factory(',b'self.pin = identity(')==(m.assets.REF/'r1/src/session.py').read_bytes()
 print('T17 source, symbol, khóa, engine')
def integration():
 f=Fake()
 root=C/(RUN+'-session')
 result=m.Manager().run(f,f.wd,SID,E,root)
 (C/(RUN+'-receipt.json')).write_bytes(dump(result))
 print(result['phases'],result['first'],result['errors'][:4])
 assert result['ok'] and result['receipt']['callbacks']==222 and result['receipt']['before_stability']==0
 r=result['report']
 assert r['kind']=='SYNTHETIC' and r['callbacks']==r['persisted']==222 and r['ray_checks']==55000
 assert (r['warmup'],r['main'],r['complete'],r['common_loss_excluded'])==(10,100,False,False)
 for d in [root,FIX.parent]:
  rows=[parse(s) for s in (d/'comparison.ndjson').read_bytes().splitlines()]
  assert len(rows)==110 and sum(len(x['rays']) for x in rows)==55000
  assert not any(x['mapping_errors'] for x in rows) and sum(len(x['quality_changed']) for x in rows)==221
  print(d.name,222,55000,0,221)
 def window():return Window(SID,E,DIGEST,io.BytesIO(),pin_factory=lambda *a:m.measurement(*a,'SYNTHETIC'))
 trace=(root/'trace.json').read_bytes()
 with (root/'raw.ndjson').open('rb') as raw:
  assert reconstruct(raw,window(),trace,result['receipt']['files']['trace.json'])['original_verified']
 for delta in (-1,500*MS,500*MS+1):
  c=m.Capture(Observer(proof(),SID,91,PART),Clock(E,0),Stability(1,2),window(),lambda:5)
  c.event('O',1,E,GRAPH)
  c.event('C',2,E,1,K)
  c.event('C',3,E,SEC+delta,K)
  for i in range(21):c.event('P',4,E,((1,2),i,i*10*MS,ZERO))
  c.event('G',5,E,(FIX/'0.G').read_bytes(),G)
  assert (not c.errors)==(delta==500*MS)
  print('tuổi',delta,c.errors)


class Channel(Fake):
 def __init__(self,case):
  super().__init__(case)
  self.mail=[]
  self.base=self.rows.copy()
 def emit(self,code,data):
  self.mail.append((self.t,code,data))
  return True
 def snapshot(self):return self.census()
 def wait_event(self,end):
  if self.mail and self.mail[0][0]<=end:
   self.t,code,data=self.mail.pop(0)
   if code=='receipt':self.rows={}
   return code,data
  self.t=end
 def wait_exit(self,end):self.t=end
 def verify_receipt(self,r,end):
  return (r['manifest']==DIGEST and r['session']==SID and r['epoch']==E
   and set(r['files'])=={'raw.ndjson','events.json','trace.json','comparison.ndjson'}
   and all(sha((C/(RUN+'-parent')/k).read_bytes())==v for k,v in r['files'].items()))

def supervisor():
 f=Channel('prior')
 submitted=m.Manager().run(f,SessionLink(f,0),SID,E,C/(RUN+'-parent'))
 assert not submitted['ok'] and not submitted['errors'] and submitted['receipt']['before_stability']==1
 assert [x[1] for x in f.mail]==['stage']*4+['receipt']
 for case in ('ok','tamper','silent','failed','premature','ack'):
  parent=Channel(case)
  parent.mail=copy.deepcopy(f.mail)
  if case=='tamper':parent.mail[-1][2]['files']['trace.json']='0'*64
  if case=='silent':parent.mail=[]
  if case=='failed':parent.mail=[(1,'failure','original')]
  if case=='premature':parent.mail=parent.mail[-1:]
  r=external_entry(parent,0,10,1000)
  assert r['ok']==(case=='ok'),r
  if case=='failed':assert r['first']=='original'
  if case=='silent':assert r['first']=='timeout' and parent.t<=50*SEC
  print('giám sát',case,r['first'],parent.t)
  (C/(RUN+'-supervisor-'+case+'.json')).write_bytes(dump(r))
def incidents():
 class Broken(Fake):
  def poll(self,end):
   super().poll(end)
   if self.step==101:
    self.cap.event('R',self.t,E,(FIX/'1.R').read_bytes(),K)
  def detach(self):return False
 b=Broken()
 res=m.Manager().run(b,b.wd,SID,E,C/(RUN+'-bad'))
 assert not res['ok'] and res['first']=='GID' and 'detach' in res['errors'] and res['receipt']['callbacks']==3,res
 (C/(RUN+'-bad.json')).write_bytes(dump(res))
 print(res['first'],res['errors'])
 # Giữ nguyên luồng ghi chưa chạy để kiểm biên hàng chờ độc lập.
 w=Window(SID,E,DIGEST,io.BytesIO(),pin_factory=lambda *a:m.measurement(*a,'SYNTHETIC'))
 c=m.Capture(Observer(proof(),SID,91,PART),Clock(E,0),Stability(1,2),w,lambda:5)
 c.event('O',1,E,GRAPH)
 c.event('C',2,E,0,K)
 c.event('C',3,E,SEC,K)
 for i in range(21):c.event('P',4,E,((1,2),i,i*10*MS,ZERO))
 raw=(FIX/'0.G').read_bytes()
 for i in range(257):
  c.event('G',5,E,raw,G)
  if i==63:assert not c.errors
 assert c.errors[0]=='writer/overflow' and c.total==257 and c.dropped==1 and len(c.scans)==256
 assert sum(row['status']=='admitted' for row in c.scans)==64
 print('hàng chờ',c.jobs.qsize(),len(c.scans),c.total,c.dropped)
for fn in (T10,T11,T12,T14,T15,T16,T17,integration,supervisor,incidents):
 fn()
 print('PASS',fn.__name__)
