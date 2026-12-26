"""Owner tự báo endpoint cục bộ, Collector không suy ra chủ từ graph đầu."""
import os,select,time,threading
from pathlib import Path
import manager as m
from channel import now,Channel
from guards import Observer,WORLD,MS,SEC
from wire import require

def identity(pid):
 p=Path('/proc',str(pid))
 fields=(p/'stat').read_text().rsplit(')',1)[1].split()
 uids=next(s for s in (p/'status').read_text().splitlines() if s.startswith('Uid:'))
 require(set(map(int,uids.split()[1:]))=={os.getuid()} and p.stat().st_uid==os.getuid(),'uid')
 return int(fields[1]),int(fields[19]),fields[0]

def endpoint(role,info,partition,domain):
 uid,part,d,rows,*extra=info
 require(uid and part==partition and d==(None if role=='server' else domain),'identity/domain')
 expect={'server':{('P','scan'),('P','clock')},'bridge':{('S','scan'),('S','clock'),('R','scan'),('R','clock')},
         'collector':{('S','scan')}}[role].copy()
 transport,ros={},{}
 for k,topic,*tail in rows:
  ch={'/b2/scan':'scan','/clock':'clock','/scan':'scan'}[topic]
  require((k,ch) in expect,'owner/extra')
  expect.remove((k,ch))
  if k=='R':
   ns,name,gid=tail
   require(topic=='/'+ch and ns=='/' and name=='dp17_bridge','bridge/name')
   ros[ch]=(ns,name,gid)
  else:
   owner,node,typ,addr=tail
   require(owner==uid and (topic,typ)==(('/b2/scan','gz.msgs.LaserScan') if ch=='scan' else
          ('/clock','gz.msgs.Clock')),'owner/transport')
   transport[ch,role]=(node,addr)
 if role=='server':
  scene,entities=extra
  require(tuple(scene)==WORLD and len(entities)==2,'scene')
 return None if expect else (uid,transport,ros)

def serve(b,channel,limit):
 def post(data):channel.send('P',data)
 if b.role=='server':b.handoff.bind(post)
 while True:
  key,value=channel.recv(limit)
  if key=='stop':
   b.close()
   channel.send('closed',b.handoff.stop() if b.role=='server' else True)
   return
  require(key=='attest','request')
  info=b.info()
  if value:b.pump()
  channel.send('info',[info,getattr(b,'binding',None)])

def remember(owner,e):
 with owner.error_lock:
  if owner.error is None:owner.error=e
  else:owner.error.add_note(str(e) or type(e).__name__)

class Relay:
 def __init__(self):
  self.error_lock=threading.Lock()
  self.cap=self.error=None
  self.graph=None
  self.early=[]
 def fail(self,e):
  if self.cap:self.cap.fail(e)
  else:remember(self,e)
 def event(self,k,t,epoch,body,source=''):
  if self.cap:self.cap.event(k,t,epoch,body,source)
  elif k=='O':self.graph=body
  elif k in ('G','R'):
   if len(self.early)>=256 or len(body)>m.LIMIT:self.fail(ValueError('early/overflow'))
   else:self.early.append(dict(side=k,source=source,rx=t,epoch=epoch,size=len(body),sha256=m.sha(body),raw=body.hex()))

class Host:
 integrated=True
 def __init__(self,b,spec,channels,link,pins,err):
  self.b,self.spec,self.channels,self.link,self.pins,self.err=b,spec,channels,link,pins,err
  self.sid,self.epoch,self.digest,self.partition,self.domain,self.start,self.parent=spec
  self.ready=False
  self.phases=getattr(b,'phases',None)
  self.relay=Relay()
  self.fds={}
  self.last=None
  self.history=[]
  self.post_payload=[]
  for role,(pid,birth,_) in pins.items():
   first=identity(pid)
   fd=os.pidfd_open(pid)
   require(first[:2]==identity(pid)[:2]==(self.parent,birth) and first[2]!="Z" and not select.select([fd],[],[],0)[0],'identity/pid')
   self.fds[pid]=fd
 def physics(self,x):
  w,l,i,t,data=x
  if self.history:
   prev=self.history[-1]
   require([w,l,i-1,t-10*MS]==prev,'post/sequence')
  require(data is not None and len(self.history)<10000,'post/invalid')
  self.history.append([w,l,i,t])
  self.post_payload.append(data)
  self.last=x[:2]
 def snapshot(self):
  rows={}
  for pid,birth,fd in self.pins.values():
   par,start,state=identity(pid)
   require((par,start)==(self.parent,birth) and state!='Z' and
           not select.select([self.fds[pid]],[],[],0)[0],'owner/lost')
   rows[pid]=(par,os.getuid(),start,fd,pid)
  return rows
 def emit(self,k,value):
  if k=='failure':
   return self.link.failure(self.err,value,getattr(self.relay.error,'__notes__',()))
  return self.link.send(k,value)
 def bind_owner(self,configure,state):
  self.state=state
  return True
 def initialize_unpaused(self):
  # Sau khi tạo owner, chỉ coi khâu gắn thành công nếu danh tính còn khớp.
  return bool(self.snapshot()) and callable(self.state)
 def quiescent(self):
  self.b.close()
  self.phases.sample('removed/collector')
  return True
 def cleanup(self,end):
  for role in ('bridge','server'):
   ch=self.channels[role]
   self.phases.sample('before/'+role)
   ch.send('stop',None)
   while True:
    k,x=ch.recv(end)
    if k=='P':
     require(role=='server','post/source')
     self.physics(x)
     continue
    require(k=='closed' and (x==[len(self.history),self.history[-1]] if role=='server' else x is True),'close')
    break
   self.phases.sample('removed/'+role)
  return True
 def collect(self,end,active):
  for ch in self.channels.values():ch.send('attest',active)
  data={'collector':self.b.info()}
  effective={'collector':getattr(self.b,'binding',None)}
  for role,ch in self.channels.items():
   while True:
    k,x=ch.recv(end)
    if k=='P':
     require(role=='server' and x[4] is not None,'post/source')
     self.physics(x)
     if active:self.state(*x)
     continue
    require(k=='info','reply')
    data[role],effective[role]=x
    break
  if self.b.kind=='LIVE' and all(data.values()):
   for role,row in effective.items():
    require(row and row['pid']==self.pins[role][0] and row['role']==role,'owner/effective')
   self.effective=effective
  owners,transport,ros={},{},{}
  for role,info in data.items():
   result=endpoint(role,info,self.partition,self.domain) if info else None
   if result is None:
    require(not active,'attestation/lost')
    return None
   uid,local,gids=result
   owners[role]=uid
   transport.update(local)
   ros.update(gids)
  require(self.phases is not None,'phase/unavailable')
  if self.last is None and not active:return None
  self.phases.sample('window' if active else 'added/collector',data,self.pins)
  scene,(world,link)=data['server'][4:]
  if self.last is None and not active:return None
  require(self.last==[world,link],'post/identity')
  return dict(session=self.sid,epoch=self.epoch,manifest=self.digest,partition=self.partition,
   domain=self.domain,scene=scene,world=world,link=link,owners=owners,transport=transport,
   ros=ros,processes={owners[r]:pin for r,pin in self.pins.items()},
   isolated=(self.phases.index in (3,4) and len(set(owners.values()))==len(self.snapshot())==3 and
             len({v[0] for v in self.pins.values()})==3 and
             self.partition=='dp15_'+self.sid.replace('-','') and 1<=self.domain<=100))
 def prepare(self,io,epoch,sid,digest,end):
  require((sid,epoch,digest)==self.spec[:3],'session')
  io.relay=self.relay
  self.b.open(None)
  self.gz_node,self.ros_node=self.b.gz_node,self.b.ros_node
  self.b.attach(io,self.relay,epoch)
  while now()<end:
   self.snapshot()
   proof=self.collect(end,False)
   if self.relay.error:raise self.relay.error
   if proof:
    obs=Observer(proof,sid,self.domain,self.partition)
    require(io.lib.inspect_graph(io.handle,end),'graph')
    obs.graph(now(),self.relay.graph)
    self.proof=proof
    return
   time.sleep(.01)
  raise TimeoutError('readiness')
 def activate(self,io,cap,epoch):
  with io.ordered(self.start+35*SEC) as t:
   if self.relay.error is not None:raise self.relay.error
   require(t is not None,'attach')
   cap.binding=dict(self.proof,transport=sorted([*k,*v] for k,v in self.proof['transport'].items()))
   if hasattr(self,'proof'):cap.binding['before_activation']=self.relay.early
   self.relay.cap=cap
  require(io.lib.inspect_graph(io.handle,self.start+35*SEC) and cap.obs.last is not None,'graph')
  self.ready=True
 def attest(self,sid,epoch,digest):
  require((sid,epoch,digest)==self.spec[:3],'session')
  return self.proof,self.domain,self.partition
 def wait_until(self,end):
  require(self.ready and now()<end,'poll')
  require(self.collect(end,True)==self.proof,'identity change')
  self.b.pump()
  time.sleep(.001)
