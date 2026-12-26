"""Đối chiếu hai nguồn độc lập ở biên. Không tự suy isolation từ danh sách PID."""
import os,re
from guards import MS,WORLD
from channel import now
from host import endpoint,identity
from wire import require

ORDER=['empty','added/server','added/bridge','added/collector','window','before/collector',
       'removed/collector','before/bridge','removed/bridge','before/server','removed/server']
ROLES=['server','bridge','collector']
COUNTS=[0,1,2,3,3,3,2,2,1,1,0]
class Phases:
 def __init__(self,spec,source):
  self.sid,_,_,self.part,self.domain,_,self.parent=spec
  self.source=source
  self.index=-1
  self.log=[]
  self.local={}
  self.pins={}
 def sample(self,phase,local=None,pins=None):
  i=ORDER.index(phase)
  require(i==self.index+1 or i==self.index==4,'phase/order')
  roles=ROLES[:COUNTS[i]]
  if local:
   for role,data in local.items():
    require(role in roles and data and endpoint(role,data,self.part,self.domain),'attestation/lost')
    require(self.local.setdefault(role,data)==data,'identity change')
  if pins:
   for role,pin in pins.items():require(self.pins.setdefault(role,tuple(pin))==tuple(pin),'phase/pin')
  owners={}
  expected=[]
  gids=set()
  for role in roles:
   pid,birth,_=self.pins[role]
   parent,start,state=identity(pid)
   require((parent,start)==(self.parent,birth) and state!='Z','owner/lost')
   data=self.local[role]
   uid,transport,ros=endpoint(role,data,self.part,self.domain)
   require(uid not in owners,'phase/owner')
   owners[uid]=pid
   for (ch,_),(node,addr) in transport.items():
    require(node and addr,'uuid')
    expected.append([pid,'P' if role=='server' else 'S','/b2/scan' if ch=='scan' else '/clock',
                     uid,node,'gz.msgs.LaserScan' if ch=='scan' else 'gz.msgs.Clock',addr])
   for ch,(ns,name,gid) in ros.items():
    require(re.fullmatch('[0-9a-f]{32}',gid) and int(gid,16) and gid not in gids,'gid/collision')
    gids.add(gid)
    expected.append([pid,'R','/'+ch,ns,name,'sensor_msgs/msg/LaserScan' if ch=='scan' else 'rosgraph_msgs/msg/Clock',gid])
   if role=='collector':
    subs,=data[4:]
    for topic,typ in [('/scan','sensor_msgs/msg/LaserScan'),('/clock','rosgraph_msgs/msg/Clock')]:
     row,=[x for x in subs if x[0]==topic]
     require(len(subs)==2 and row[1:4]==['/','dp17_collector',typ] and re.fullmatch('[0-9a-f]{32}',row[4])
             and int(row[4],16) and row[4] not in gids,'subscriber')
     gids.add(row[4])
     expected.append([pid,'D',*row])
  first=now()
  shot=self.source.snapshot(phase)
  end=now()
  require(shot and first<=shot['at']<=end and end-first<=40*MS,'phase/fresh')
  if i==self.index==4:require(0<shot['at']-self.log[-1]['at']<=40*MS,'observer/gap')
  require((shot['session'],shot['partition'],shot['domain'])==(self.sid,self.part,self.domain)
          and self.part=='dp15_'+self.sid.replace('-','') and 1<=self.domain<=100,'identity/domain')
  from passive import attest
  require(len(set(owners.values()))==len(roles),'phase/isolation')
  attest(shot,expected,owners,roles,self.local['server'][4:] if roles else [])
  if 'nodes' in shot:
   for role in roles:
    pid,birth,_=self.pins[role]
    require(shot['members'][role]==[pid,self.parent,birth],'observer/owner')
  self.index=i
  self.log.append(shot)
 def complete(self):
  require(self.index==len(ORDER)-1,'phase/incomplete')
  return self.log
