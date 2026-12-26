from pathlib import Path
import sys,subprocess,os
sys.path.insert(0,str(Path(__file__).resolve().parent))
from pins import *
stage,v=sys.argv[1:]
assert stage in ['test','run'] and v in ['v0','v1','v2']
assert elapsed()<420 and verify()==json.loads((A/'pins.json').read_text()) and dbread()==(A/'brief.txt').read_text()
assert all((A/q).resolve(strict=True)==A/q for q in ('home','tmp','cache','mpl','v0'))
assert all(sha(A/'round1'/f)==sha(W/f) for f in ('proxy.py','geometry.py','metrics.py','fixtures.json'))
assert sha(A/'scenes.json')==sha(W.parent/'scenes.json')
tag=stage+'_'+v
lock=B/(tag+'.lock')
p0=pre()
cmd=[str(py),'-IB',str(A/'v0'/'experiment.py'),stage]
cfg={str(f):sha(f) for f in A.rglob('*') if f.is_file() and f.relative_to(A).parts[0] not in ('tmp','home','cache','mpl')}
if stage=='run':
 assert v=='v1' and not list(B.glob('run_v1*')) and not (B/'events.jsonl').exists() and read(B/'run_v0.json')['stop']=='RAM' and read(B/'run_v0.json')['duration']<.01
 assert json.loads((B/('test_'+v+'.json')).read_text())['exit']==0
 assert cfg==json.loads((B/('test_'+v+'.lock')).read_text())
 for f in cfg:Path(f).chmod(0o400)
with lock.open('x') as fp:fp.write(encode(cfg))
lock.chmod(0o400)
env=dict(PATH='/usr/bin:/bin',LANG='C.UTF-8',HOME=str(A/'home'),TMPDIR=str(A/'tmp'),TMP=str(A/'tmp'),TEMP=str(A/'tmp'),XDG_CACHE_HOME=str(A/'cache'),MPLCONFIGDIR=str(A/'mpl'),TORCH_HOME=str(A/'cache'),OPENBLAS_NUM_THREADS='1',OMP_NUM_THREADS='1',MKL_NUM_THREADS='1',NUMEXPR_NUM_THREADS='1',BLIS_NUM_THREADS='1',LOCK=str(lock))
cpu=next((x for x in [4,2,0] if x in os.sched_getaffinity(0)))
os.sched_setaffinity(0,{cpu})
forecast=51200*2150+24000*1900+774*1800+40*2500+8000*650+41*M
assert stage!='run' or elapsed()<410
assert forecast-41*M+max(usage())+31*M<200*M
assert forecast<=200*M and max(usage())<=10*M
with (B/(tag+'.log')).open('x') as log,(B/(tag+'.monitor')).open('x',buffering=1) as mon:
 snap=pre()
 print(encode(dict(pre=p0,immediate=snap,forecast=forecast,lock=sha(lock),cmd=cmd,cpu=cpu)),file=mon)
 start=elapsed()
 env['ORIGIN']=str(start)
 env['LOCK_SHA']=sha(lock)
 deadline=min(1340,start+(1040 if stage=='run' else 120))
 assert deadline>start
 combined=0;peak=[0,0,0];low=[10**15,10**10];stop=None
 child=subprocess.Popen(cmd,cwd=A/'v0',env=env,stdout=log,stderr=subprocess.STDOUT)
 last=-100
 try:
  while True:
   t=elapsed()
   rss=int(Path('/proc/self/status').read_text().split('VmHWM:')[1].split()[0])
   try:
    for line in Path('/proc',str(child.pid),'status').read_text().splitlines():
     if line.startswith('VmHWM:'):rss+=int(line.split()[1])
   except (FileNotFoundError,ProcessLookupError):pass
   worker=int(Path('/proc/53794/status').read_text().split('VmRSS:')[1].split()[0])
   combined=max(combined,rss+worker)
   u=usage()
   free,ino,_=disk(A)
   peak=list(map(max,peak,[*u,rss]));low=list(map(min,low,[free,ino]))
   if t-last>=3:
    print(encode([t,u,rss,free,ino,worker,lanes()]),file=mon)
    last=t
   if t>=deadline-2:stop='time'
   if rss+worker>=1470*1024:stop='RAM'
   if free<1024*M+30*M or ino<10000 or max(u)+30*M>200*M:stop='disk'
   if stop:
    child.kill()
    break
   try:child.wait(timeout=min(.25,deadline-t-.5));break
   except subprocess.TimeoutExpired:pass
 finally:
  if child.poll() is None:child.kill()
  code=child.wait(timeout=1)
  peak[2]=max(peak[2],resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss+int(Path('/proc/self/status').read_text().split('VmHWM:')[1].split()[0]))
  end=elapsed()
  outcome=dict(combined=combined,exit=code,stop=stop,peak=peak,low=low,start=start,end=end,duration=end-start,deadline=deadline,cmd=cmd,final=usage(),free=disk(A))
  with (B/(tag+'.json')).open('x') as f:f.write(encode(outcome))
  print(outcome,flush=True)
assert code==0 and stop is None and elapsed()<=deadline and peak[2]<=1500*1024
