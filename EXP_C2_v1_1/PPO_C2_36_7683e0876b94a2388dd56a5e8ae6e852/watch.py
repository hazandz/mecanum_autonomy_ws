import time,os
from pathlib import Path as P
def measure():
 q=[67545];rss={}
 while q:
  n=q.pop()
  if n in rss:continue
  d=P('/proc')/str(n)
  try:
   rss[n]=int((d/'status').read_text().split('VmRSS:')[1].split()[0])
   for f in (d/'task').glob('*/children'):q+=list(map(int,f.read_text().split()))
  except (OSError,IndexError):pass
 fs=os.statvfs(os.environ['R']); files=[p.stat() for k in 'SD' for root in [P(os.environ[k])] for p in [root,*root.rglob('*')]]
 return (round(time.clock_gettime(7)-40718.96,2),sum(rss.values()),fs.f_bavail*fs.f_frsize,fs.f_favail,sum(s.st_size for s in files),sum(s.st_blocks*512 for s in files))
if __name__=='__main__':
 while P('/proc/67545').exists():
  a=measure(); print(*a,flush=True)
  if a[0]>880 or a[1]>1500*1024 or a[2]<1150*1048576 or a[3]<10000 or max(a[-2:])>29*1048576:break
  time.sleep(5)
