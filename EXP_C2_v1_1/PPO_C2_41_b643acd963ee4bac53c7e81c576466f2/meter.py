import os,time,json,sys,hashlib
from pathlib import Path as P
W,F,X,D,S,E,T=[P(os.environ[k]) for k in 'WFXDSET']
M=1048576
def sec():return time.clock_gettime(7)-194771.76
def measure():
 todo=['109880'];rss={}
 while todo:
  i=todo.pop()
  if i in rss:continue
  p=P('/proc')/i
  try:
   rss[i]=int((p/'statm').read_text().split()[1])*4096
   for c in p.glob('task/*/children'):todo.extend(c.read_text().split())
  except (OSError,IndexError):pass
 a=os.statvfs(F)
 files=[f.stat() for d in (F,W) for f in [d,*d.rglob('*')]]
 return [sec(),a.f_bavail*a.f_frsize,a.f_favail,sum(rss.values()),sum(s.st_size for s in files),sum(s.st_blocks*512 for s in files),rss]
def checkres(m):
 t,b,i,r,x,y,z=m
 assert '109880' in z and b>=1184*M and i>=10000 and r<1450*M and max(x,y)<(70 if t<2130 else 77)*M and t<2695 and not (F/'STOP').exists(),m
def sha(f):
 with open(f,'rb') as h:return hashlib.file_digest(h,'sha256').hexdigest()
def read(f):return json.loads(P(f).read_text())
def encode(v):return json.dumps(v,ensure_ascii=False,allow_nan=False,separators=(',',':'))
def save(f,v):f.open('x').write(encode(v)+'\n')
if __name__=='__main__':
 with (F/'usage.jsonl').open('x',buffering=1) as f:
  while sec()<2690 and not (F/'end').exists():
   m=measure()
   f.write(encode(m+[int(P("/proc/109880/io").read_text().split("\nwrite_bytes: ")[1].split()[0])])+'\n')
   try:checkres(m)
   except:
    save(F/'STOP',m)
    raise
   time.sleep(4)
