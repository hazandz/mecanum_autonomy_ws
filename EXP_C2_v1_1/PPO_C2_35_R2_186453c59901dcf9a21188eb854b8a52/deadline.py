from base import M,save,F
# Chừa 15 giây để kết thúc ghi trước mốc 1360.
END=2100
LATEST=END-100-400-240
STOP=LATEST-15
class Meter:
 def __init__(self):
  self.samples=[]
  self.bad=0
 def point(self,u,n,start,completed):
  t=u['time']
  left=48000-n
  size=max(u['allocated'],u['apparent'])
  projected=size+left*max(2000,size/n if n>=5000 else 0)+12*M
  rate=n/(t-start) if start is not None and n else None
  # Chỉ dùng số bước còn lại khả thi sau các lần kết thúc đã quan sát.
  pending=left-sum(300-k for k in completed)
  assert 0<=pending<=left
  slow=fast=recent=None
  if rate:
   a,b=self.samples[-1] if self.samples else (start,0)
   if t-a>=20 and n>=b:
    recent=(n-b)/(t-a)
    self.samples.append((t,n))
    if n>=3000 and len(completed)>=10 and len(self.samples)>=3:
     self.bad=self.bad+1 if t+pending/(1.15*max(rate,recent))>STOP else 0
   w=self.samples[-5:]
   rates=[rate]+[(y-b)/(x-a) for (a,b),(x,y) in zip(w,w[1:])]
   fast=max(rates)*1.15
   slow=max(.001,min(rates)*.85)
  why=None
  if t>=STOP:why='deadline'
  elif u['kib']>=1450*1024 or u['ram']<=1600*1024:why='rss'
  elif u['inodes']<10000 or u['free']<=1024*M+projected-size or projected>=149*M:why='disk'
  elif pending and self.bad>=3:why='projection'
  return dict(u,actions=n,rate=rate,window_rate=recent,eta=left/rate if rate else None,quota_left=left,
              pending=pending,completed=len(completed),optimistic=pending/fast if fast else None,
              conservative=left/slow if slow else None,uncertainty=.15,consecutive=self.bad,
              deadline=LATEST,stop=STOP,reserve=END-STOP,remaining=STOP-t,projected=projected,reason=why)
def tests():
 u=dict(time=320.55352268,kib=799540,ram=8428636,allocated=2678784,apparent=2623616,free=2666356736,inodes=5642299)
 def sample(**kw):return Meter().point(dict(u,**kw),1610,296.74955,[232]*6)
 historical=sample()
 assert not historical['reason'] and abs(historical['rate']-67.636)<.01 and 980<historical['time']+historical['eta']<STOP
 assert sample(time=STOP)['reason']==sample(time=LATEST)['reason']=='deadline'
 assert sample(kib=1500*1024)['reason']=='rss'
 assert all(sample(**d)['reason']=='disk' for d in [dict(free=1024*M),dict(inodes=9999),dict(allocated=150*M),dict(apparent=150*M)])
 m=Meter()
 series=[m.point(dict(u,time=300+25*i),500*i,300,[250]*(2*i)) for i in range(1,9)]
 assert all(not x['reason'] for x in series[:-1]) and series[-1]['reason']=='projection'
 assert not Meter().point(dict(u,time=900),48000,300,[300]*160)['reason']
 save(F/'monitor_tests.json',dict(historical=historical,series=series,deadline=True,rss=True,disk=True,quota=True))
