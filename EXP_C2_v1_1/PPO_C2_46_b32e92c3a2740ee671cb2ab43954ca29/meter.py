import os,time,json,hashlib,sys
from pathlib import Path as P
W=P(__file__).resolve().parent
X=W.parent
J='b32e92c3a2740ee671cb2ab43954ca29'
F=X/'evidence'/('PPO-C2-46-'+J)
q=P('/proc/137556')
M=1048576
def enc(x):return json.dumps(x,separators=(',',':'),ensure_ascii=False,allow_nan=False)
def save(n,x):
 with (F/n).open('x') as f:f.write(enc(x)+'\n')
def sample():
 rss={};todo=[q]
 while todo:
  t=todo.pop()
  if t.name in rss:continue
  try:
   rss[t.name]=int((t/'statm').read_text().split()[1])*4096
   for k in t.glob('task/*/children'):todo.extend(P('/proc')/i for i in k.read_text().split())
  except OSError:pass
 v=os.statvfs(F);fs=[k.stat() for d in [F,W] for k in [d,*d.rglob('*')]]
 app=sum(i.st_size for i in fs);alloc=sum(i.st_blocks*512 for i in fs)
 a=dict(s.split(': ') for s in (q/'io').read_text().splitlines());log=(q/'fd/2').stat()
 b,c,l=int(a['write_bytes']),int(a['wchar']),max(log.st_size,512*log.st_blocks)
 return [round(time.clock_gettime(7)-263674.20,3),v.f_bavail*v.f_frsize,v.f_favail,sum(rss.values()),app,alloc,b,c,l,max(b,c)+max(app,alloc)+l+4*M,rss]
def safe():
 s=sample()
 assert s[0]<3530 and s[1]>=1100*M and s[2]>=10000 and s[3]<1480*M and s[9]<91*M and not (F/'STOP').exists(),s
 return s
if __name__=='__main__':
 with (F/'meter.jsonl').open('x',buffering=1) as f:
  while not (F/'end').exists():
   try:f.write(enc(safe())+'\n')
   except:save('STOP',sample());raise
   time.sleep(1)
