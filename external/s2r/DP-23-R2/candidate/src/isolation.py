"""Đối chiếu ảnh graph với sổ Supervisor, SCM_CREDENTIALS và kiểm kê kernel."""
from pathlib import Path
import os,socket,struct
from channel import now,pair
from contracts import dump,parse
from host import identity,endpoint
from wire import require
from passive import inventory

ROLES=('server','bridge','collector')

def spaces(pid):
 return [os.stat('/proc/'+str(pid)+'/ns/'+n).st_ino for n in ('net','ipc')]

def group(expected,own,rows):
 # Không lấy danh sách quét từ các PID tự khai. Bác cả chia sẻ riêng IPC hoặc net.
 seen=set()
 for pid,ns in rows:
  if any(a==b for a,b in zip(own,ns)):
   require(ns==own and pid in expected,'observer/outside')
   seen.add(pid)
 require(seen==set(expected),'observer/missing')
 return sorted(seen)

def census(expected):
 ns=spaces('self')
 rows=[]
 # Chỉ metadata namespace. Nếu procfs bị giới hạn thì không thể kết luận isolation.
 require(not any('hidepid=' in line for line in Path('/proc/self/mountinfo').read_text().splitlines()
                 if ' /proc ' in line),'observer/proc')
 for p in Path('/proc').iterdir():
  if p.name.isdecimal():rows.append((int(p.name),spaces(p.name)))
 return dict(namespaces=ns,pids=group(expected,ns,rows))

def tagged(info,role,pid,part,domain):
 require(endpoint(role,info,part,domain),'observer/endpoint')
 out=[]
 for row in info[3]:
  if row[0]=='R':
   typ={'/scan':'sensor_msgs/msg/LaserScan','/clock':'rosgraph_msgs/msg/Clock'}[row[1]]
   row=row[:-1]+[typ,row[-1]]
  out.append([pid,*row])
 if role=='collector':
  require(len(info)==5 and len(info[4])==2,'observer/subscriptions')
  out.extend([pid,'D',*v] for v in info[4])
 return out

class Registry:
 def __init__(self,spec):
  self.rx,self.tx=pair()
  self.spec=spec
  self.registered={}
  self.active={}
  self.retired=set()
  self.sequence={}
  self.namespace=None
 def send(self,role,op,data):
  n=self.sequence.get(os.getpid(),0)
  raw=dump([self.spec[0],now(),n,role,op,data])
  require(len(raw)<8192 and self.tx.send(raw)==len(raw),'observer/send')
  self.sequence[os.getpid()]=n+1
 def drain(self):
  while True:
   try:raw,anc,flags,_=self.rx.recvmsg(8192,socket.CMSG_SPACE(12))
   except BlockingIOError:return
   require(raw and not flags and len(anc)==1 and anc[0][:2]==(socket.SOL_SOCKET,socket.SCM_CREDENTIALS),'observer/credentials')
   pid,uid,gid=struct.unpack('3i',anc[0][2])
   sid,t,n,role,op,data=parse(raw)
   require(uid==os.getuid() and gid==os.getgid() and sid==self.spec[0] and self.spec[5]<=t<=now()
           and n==self.sequence.get(pid,0),'observer/identity')
   self.sequence[pid]=n+1
   if op=='register':
    require(pid==self.spec[6] and role in (*ROLES,'verify') and role not in self.registered,'observer/register')
    require(data[1]==pid and data[0] not in [v[0] for v in self.registered.values()],'observer/pid')
    self.registered[role]=data
    continue
   require(role in ROLES and role not in self.retired and self.registered[role][0]==pid,'observer/source')
   if op=='close':
    require(role in self.active and data is None,'observer/close')
    del self.active[role]
    self.retired.add(role)
   else:
    require(op=='info' and self.active.setdefault(role,data)==data,'observer/change')
 def observe(self,shot,phase):
  self.drain()
  sid,_,_,part,domain,_,sv=self.spec
  require((shot['session'],shot['partition'],shot['domain'])==(sid,part,domain),'observer/domain')
  tx=identity(sv)[0]
  wd=identity(tx)[0]
  expected={os.getpid(),sv,tx,wd}
  actual={}
  members={}
  owned=[]
  for role,pin in self.registered.items():
   pid=pin[0]
   try:parent,birth,state=identity(pid)
   except FileNotFoundError:
    require(role in self.retired or role=='verify','observer/lost')
    continue
   require(pin==[pid,parent,birth] and parent==sv,'observer/birth')
   expected.add(pid)
   if role in self.active:
    require(state!='Z','observer/zombie')
    members[role]=pin
    actual[role]=[pid,parent,birth]
    owned.extend(tagged(self.active[role],role,pid,part,domain))
  require(set(members)==set(self.active),'observer/missing')
  proof=census(expected)
  if self.namespace is None:self.namespace=proof['namespaces']
  require(self.namespace==proof['namespaces'],'observer/namespace')
  if phase=='residue':
   require(len(expected)==4 and not self.active and self.retired==set(ROLES)
           and set(self.registered)==set((*ROLES,'verify')),'observer/residue')
  scene=self.active['server'][4:] if 'server' in self.active else []
  require(shot['nodes']==sorted('/dp17_'+r for r in members if r!='server'),'observer/nodes')
  shot.update(members=members,actual=actual,processes=sorted(x[0] for x in actual.values()),
              scene=scene,owned=owned,kernel=proof)
  inventory(shot)
  return shot
