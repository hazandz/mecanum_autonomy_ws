import os,time
from pathlib import Path as P
root=P('/proc/80128')
start=int((root/'stat').read_text().split()[21])/os.sysconf('SC_CLK_TCK')
def measure():
 todo=[root];rss={}
 while todo:
  p=todo.pop()
  if p in rss:continue
  try:
   rss[p]=int((p/'status').read_text().split('VmRSS:')[1].split()[0])
   for c in (p/'task').glob('*/children'):todo.extend(P('/proc')/v for v in c.read_text().split())
  except (OSError,IndexError):pass
 s=os.statvfs(os.environ['R'])
 files=[p.stat() for k in 'SD' for d in [P(os.environ[k])] for p in [d,*d.rglob('*')]]
 return [round(time.clock_gettime(7)-start,2),sum(rss.values()),s.f_bavail*s.f_frsize,s.f_favail,sum(f.st_size for f in files),sum(f.st_blocks*512 for f in files)]
if __name__=='__main__':
 while root.exists():
  a=measure();print(*a,flush=True)
  if a[0]>590 or a[1]>1536000 or a[2]<1150*1048576 or a[3]<10000 or max(a[4:])>11*1048576:break
  time.sleep(4)
