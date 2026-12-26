import sys,time
from pathlib import Path
sys.path.insert(0,str(Path('checks').resolve()))
from common import *
class Port(Channel):
 def attest(self,*a):
  if self.case=='preflight':raise ValueError('attest')
  return super().attest(*a)
 def bind(self,*a):
  super().bind(*a)
  if self.case in ('delivery','multi'):raise ValueError('origin')
 def emit(self,code,data):
  if self.case=='delivery':return False
  if code=='stage' and self.case=='stage'+str(data):raise ValueError(self.case)
  return super().emit(code,data)
 def poll(self,end):
  if self.case=='rollback' and self.step==10:
   self.t-=1
   return
  if self.case=='timeout':
   self.t=end
   return
  if self.case=='window-timeout' and self.step==22:
   assert end==30210*MS
   self.t=end
   return
  super().poll(end)
  if self.case=='callback' and self.step==1:
   self.cap.event('R',self.t,E,b'',K)
   raise ValueError('poll')
  if self.case in ('stable','anchor','warmup','capture') and self.step==dict(stable=22,anchor=101,warmup=201,capture=1201)[self.case]:
   raise ValueError(self.case)
 def detach(self):
  if self.case=='multi':raise ValueError('unwind')
  if self.case=='drain':return False
  return True
 def cleanup(self,end):
  if self.case in ('overrun','multi'):self.t=end
  return self.case not in ('multi','clean')
def stages():
 for k,err in [('preflight','attest'),('callback','GID'),('multi','origin'),('drain','detach'),('clean','cleanup'),('overrun','timeout'),*[(n,n) for n in ('stable','anchor','warmup','capture','stage1','stage2','stage3','stage4')]]:
  f=Port(k)
  rr=check_parent(f,k,err)
  assert [e[1] for e in f.mail]==['stage']*(len(f.mail)-1)+['failure']
  assert [e[2] for e in f.mail[:-1]]==list(range(1,len(f.mail)))
  if k=='callback':assert 'poll' in rr['errors']
  if k=='multi':assert {'unwind','detach','timeout','cleanup'}<=set(rr['errors'])
 f=Port('flush')
 with patch('os.fsync',side_effect=OSError('fsync')):
  check_parent(f,'flush','fsync')
 f=Port('delivery')
 res=session(f,'delivery',SessionLink(f,0))
 assert res['first']=='origin' and 'notify/failure' in res['errors'] and not f.mail
 for events,first in [([(1,'stage',2),(2,'failure','later')],'stage'),([(1,'stage',1),(2,'stage',1)],'stage'),([(1,'failure','origin'),(2,'stage',3)],'origin')]:
  parent=Channel('ok')
  parent.mail=list(events)
  result=external_entry(parent,0,10,1000)
  print('giao thức',events,result['errors'])
  assert result['first']==first and not result['ok']
def times():
 for i,(limit,duration) in enumerate(zip((35,65,70,75,90),(35,30,5,5,15))):
  d=Deadline(0)
  d.enter(i,1)
  assert d.ends[i]==min(limit*SEC,duration*SEC+1)
  d.check(i,d.ends[i]-1)
  reject('timeout',d.check,i,d.ends[i])
  reject('timeout',d.check,i,d.ends[i]-2)
  d=Deadline(0)
  reject('timeout',d.enter,i,limit*SEC)
 for case in ('rollback','timeout','window-timeout'):
  f=Port(case)
  result=session(f,case)
  assert not result['ok'] and result['first']=='timeout'
  print('thời gian',case,f.t)
 # Chờ hết đúng trần 35 s tính từ gốc đặt sớm hơn, không đổi ngưỡng.
 t=time.monotonic_ns()
 d=Deadline(t-35*SEC+20*MS)
 d.check(0,time.monotonic_ns())
 time.sleep(.025)
 reject('timeout',d.check,0,time.monotonic_ns())
 print('timeout monotonic',time.monotonic_ns()-t)
times()
stages()
print('PASS F1 F2 mở rộng')
