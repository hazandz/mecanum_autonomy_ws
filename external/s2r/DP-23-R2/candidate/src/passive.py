"""Observer sở hữu đầu đọc riêng. Ghi một lần, không quay vòng, không bỏ ảnh."""
import os,mmap,select,struct,socket
from channel import now,pair
from guards import MS,SEC
from contracts import dump,parse
from wire import require

def interval(a,b):
 require(0<b-a<200*MS,'observer/continuous')

def inventory(s):
 if 'nodes' not in s:return
 # Thiếu nguồn PID và thực thể ở biên native thì phải bác.
 require(all(k in s for k in ('members','actual','scene','owned','processes')),'observer/inventory')
 members=s['members']
 require(members==s['actual'] and set(members)<={'server','bridge','collector'},'observer/pid')
 require(sorted(s['processes'])==sorted(x[0] for x in members.values()),'observer/membership')
 require(sorted(x[1:] for x in s['owned'])==sorted(s['rows']),'endpoint')
 require(all(x[0] in s['processes'] for x in s['owned']),'endpoint')
 if 'server' in members:
  from guards import WORLD
  require(len(s['scene'])==2 and tuple(s['scene'][0])==WORLD and len(s['scene'][1])==2,'observer/entity')
 else:require(not s['scene'],'observer/entity')

def shape(s):
 # Dữ liệu G và ROS được đối chiếu theo từng thuộc tính, cả khi chuyển pha.
 inventory(s)
 rows=[tuple(x) for x in s.get('owned',s['rows'])]
 rows.extend(('pid',k,*v) for k,v in s.get('members',{}).items())
 if s.get('scene'):rows.append(('scene',dump(s['scene'])))
 nodes=s.get('nodes',[])
 require(len(rows)==len(set(rows)) and len(nodes)==len(set(nodes)),'endpoint')
 return set(rows)|{('N',x) for x in nodes}

def validate(series,spec):
 require(series and series[0]['phase']=='empty' and series[-1]['phase']=='residue','observer/span')
 last=None
 prev=set()
 between=[]
 for shot in series:
  require(shot and (shot['session'],shot['partition'],shot['domain'])==(spec[0],spec[3],spec[4]),'identity/domain')
  if last is not None:interval(last,shot['at'])
  last=shot['at']
  cur=shape(shot)
  phase=shot['phase']
  if phase=='tick':
   between.append(cur)
   continue
  if phase in ('empty','residue'):require(not cur,'phase/isolation')
  for step in between+[cur]:
   if phase.startswith('added/'):require(prev<=step<=cur,'observer/add')
   elif phase.startswith('removed/'):require(cur<=step<=prev,'observer/remove')
   else:require(step==prev==cur,'observer/change')
   prev=step
  between=[]
 return max(b['at']-a['at'] for a,b in zip(series,series[1:]))

class Stream:
 def __init__(self,source,spec):
  self.source,self.spec=source,spec
  self.client,self.server=pair()
  self.log=mmap.mmap(-1,32*1024**2)
  self.peer=None
 def run(self):
  self.client.close()
  src=self.source
  if hasattr(src,'start'):src.start()
  self.server.send(b'ready')
  previous=None
  offset=8
  limit=self.spec[5]+90*SEC
  while now()<limit:
   ask=select.select([self.server],[],[],.025 if previous else .1)[0]
   if not ask and not previous:continue
   key=self.server.recv(64).decode() if ask else 'tick'
   if key=='abort':
    if hasattr(src,'close'):src.close()
    return
   if not key:break
   first=now()
   row=src.snapshot(key)
   t=now()
   if row:
    row.update(phase=key,started=first,finished=t)
    if key=='empty' and hasattr(src,'binding'):row['observer']=src.binding
   data=dump(row)
   n=len(data)
   require(n<=65500 and offset+n+4<len(self.log),'observer/quota')
   self.log[offset:offset+n+4]=struct.pack('!I',n)+data
   offset+=4+n
   self.log[:8]=struct.pack('!Q',offset)
   if ask:self.server.send(data)
   require(row and first<=row['at']<=t and t-first<=40*MS,'phase/fresh')
   if previous:interval(previous,row['at'])
   previous=row['at']
   if key=='residue':
    if hasattr(src,'close'):src.close()
    return
  raise TimeoutError('observer/timeout')
 def receive(self,end):
  require(select.select([self.client],[],[],max(0,(end-now())/SEC))[0],'observer/timeout')
  raw,anc,flags,_=self.client.recvmsg(65536,socket.CMSG_SPACE(12))
  require(raw and not flags and len(anc)==1 and anc[0][:2]==(socket.SOL_SOCKET,socket.SCM_CREDENTIALS)
          and struct.unpack('3i',anc[0][2])[:2]==(self.peer,os.getuid()),'observer/credentials')
  return raw
 def snapshot(self,phase):
  self.client.send(phase.encode())
  return parse(self.receive(now()+200*MS))
 def records(self):
  end=struct.unpack('!Q',self.log[:8])[0]
  rows=[]
  i=8
  while i<end:
   n=struct.unpack('!I',self.log[i:i+4])[0]
   i+=4
   rows.append(parse(self.log[i:i+n]))
   i+=n
  return rows

def attest(shot,expected,owners,roles,scene):
 if 'nodes' in shot:
  inventory(shot)
  require(shot['scene']==scene and set(shot['members'])==set(roles) and
          sorted(shot['processes'])==sorted(owners.values()),'phase/isolation')
  require(sorted(shot['owned'])==sorted(expected),'endpoint')
  require(sorted(shot['nodes'])==sorted('/dp17_'+r for r in roles if r!='server'),'phase/isolation')
  require(sorted(shot['rows'])==sorted(x[1:] for x in expected),'endpoint')
 else:
  require(shot['scene']==scene and sorted(shot['processes'])==sorted(owners.values()),'phase/isolation')
  require(sorted(shot['rows'])==sorted(expected),'endpoint')
