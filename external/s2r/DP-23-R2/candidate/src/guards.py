"""Đồng hồ ns. Các ngưỡng dưới đây chỉ là giả thuyết thử ngoại tuyến."""
import math,re
from wire import require
from session import integer
MS=10**6
SEC=1000*MS
WORLD=('b2_training_arena','mecanum_b2','base_link','B2_GENERIC_2D_V1')
class Clock:
 def __init__(self,epoch,now):
  self.epoch=integer(epoch)
  self.start=self.last=self.progress=integer(now)
  self.value=None
  self.moving=False
 def check(self,t,epoch):
  require(integer(t)>=self.last,'rollback/mono')
  require(integer(epoch)==self.epoch,'epoch')
  self.last=t
  age=t-self.progress
  require(age<SEC,'clock/abort')
  return self.moving and age<200*MS
 def update(self,t,epoch,stamp):
  self.check(t,epoch)
  integer(stamp)
  if self.value is not None:
   require(stamp>=self.value,'rollback/sim')
   if stamp==self.value:return
   self.moving=True
  self.value=stamp
  self.progress=t
 def witness(self,t,epoch):
  require(self.check(t,epoch),'stall')
  return self.value,self.progress

class Stability:
 def __init__(self,world,link):
  require(integer(world)>0 and integer(link)>0 and world!=link,'entity')
  self.ids=(world,link)
  self.last=self.base=self.initial=None
  self.count=0
 def add(self,ids,i,stamp,data):
  require(ids==self.ids and len(data)==12 and all(math.isfinite(x) for x in data),'state')
  integer(i);integer(stamp)
  if self.last:
   n,s=self.last
   require(i==n+1 and stamp==s+10*MS,'iteration')
  self.last=(i,stamp)
  x,y,z,r,p,a,*v=data
  slow=math.hypot(*v[:3])<=.01 and math.hypot(*v[3:])<=.02
  upright=max(abs(r),abs(p))<=.05
  if not self.initial:
   if not (slow and upright):return
   self.initial=(x,y,z,a,r,p,stamp)
  X,Y,Z,A,R,P,_=self.base or self.initial
  t0=self.initial[-1]
  require(slow and upright and math.hypot(x-X,y-Y)<=.01 and abs(z-Z)<=.02
          and max(abs(r-R),abs(p-P))<=.05 and abs(math.remainder(a-A,2*math.pi))<=.02,'drift')
  self.count+=1
  if self.count==21:self.base=(x,y,z,a,r,p,stamp)
  require(stamp-t0==(self.count-1)*10*MS,'continuity')
 @property
 def stable(self):return self.count>=21

class Observer:
 """Bảng ràng buộc do biên giám sát độc lập cung cấp, không học từ ảnh đầu."""
 def __init__(self,proof,session,domain,partition):
  require(proof['session']==session and partition=='dp15_'+session.replace('-','')
          and domain==integer(proof['domain'],232) and partition==proof['partition']
          and tuple(proof['scene'])==WORLD and proof['isolated'] is True,'isolation')
  self.partition=partition
  self.ids=proof['world'],proof['link']
  self.gids={}
  self.expected=[]
  owners=proof['owners']
  require(set(owners)=={'server','bridge','collector'} and len(set(owners.values()))==3
          and all(x and isinstance(x,str) for x in owners.values()),'owners')
  for channel,topic,typ in [('scan','/b2/scan','gz.msgs.LaserScan'),('clock','/clock','gz.msgs.Clock')]:
   for kind,owner in [('P','server'),('S','bridge')]+([('S','collector')] if channel=='scan' else []):
    node,addr=proof['transport'][channel,owner]
    require(node and addr,'uuid')
    self.expected.append((kind,topic,owners[owner],node,typ,addr))
   ns,name,gid=proof['ros'][channel]
   require(ns and name and re.fullmatch('[0-9a-f]{32}',gid) and int(gid,16)>0,'gid')
   self.gids[channel]=gid
   self.expected.append(('R','/'+channel,ns,name,
       'sensor_msgs/msg/LaserScan' if channel=='scan' else 'rosgraph_msgs/msg/Clock',gid))
  require(self.gids['scan']!=self.gids['clock'] and proof['ros']['scan'][:2]==proof['ros']['clock'][:2],'gid/collision')
  self.last=None
  self.samples=0
 def graph(self,t,lines):
  self.fresh(t,initial=True)
  require(sorted(lines)==sorted(self.expected),'endpoint')
  self.last=t
  self.samples+=1
 def fresh(self,t,initial=False):
  integer(t)
  require((initial and self.last is None) or (self.last is not None and 0<=t-self.last<=40*MS),'observer/gap')
 def source(self,k,meta):
  if k=='G':require(meta=='/b2/scan\tgz.msgs.LaserScan\t/'+self.partition,'G')
  elif k in ('R','C'):require(meta==self.gids['scan' if k=='R' else 'clock'],'GID')
  else:raise ValueError('source')
