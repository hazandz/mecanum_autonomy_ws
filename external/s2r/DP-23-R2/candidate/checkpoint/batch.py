import os,sys,time,subprocess,json
from pathlib import Path as P
root=P(os.environ['D'])
M=2**20
name,cap,*cmd=sys.argv[1:]
cap=int(cap)*M
log=root/'candidate/log'
def sample():
 total=root.stat().st_blocks
 for p,ds,fs in os.walk(root):
  for n in ds+fs:
   try:total+=(P(p)/n).lstat().st_blocks
   except FileNotFoundError:pass
 s=os.statvfs(root)
 return [time.monotonic_ns(),total*512,s.f_bavail*s.f_frsize,s.f_favail]
t,n,b,i=sample()
print(name,t,n,b,i,flush=True)
assert n+cap+16*M<384*M and b>1024*M+cap+16*M and i>5000 and t+300*10**9<int(os.environ['DEADLINE_NS'])
with (log/(name+'.time')).open('x') as rec,(log/(name+'.out')).open('xb') as f:
 def emit(v):print(json.dumps(v),file=rec,flush=True)
 emit([str(P.cwd()),cmd,cap,t,n,b,i])
 env={k:os.environ[k] for k in 'D C P O LIB B DEADLINE DEADLINE_NS TMPDIR HOME XDG_CACHE_HOME LC_ALL GIT_OPTIONAL_LOCKS'.split()}
 env.update(PATH='/usr/bin:/bin')
 p=subprocess.Popen(cmd,env=env,stdout=f,stderr=f)
 peak=n;low=b;last=0
 while True:
  code=p.poll()
  row=sample()
  now,size,free,ino=row
  if now-last>10**9 or size>peak or code!=None:emit(row);last=now
  peak=max(peak,size);low=min(low,free)
  if code!=None:break
  time.sleep(.12)
 os.fsync(f.fileno())
 end=dict(exit=code,peak=peak,low=low,end=row)
 print(end);emit(end)
 assert peak<384*M and low>=1024*M
 sys.exit(code)
