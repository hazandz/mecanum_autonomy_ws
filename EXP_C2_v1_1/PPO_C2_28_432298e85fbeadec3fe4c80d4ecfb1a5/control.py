from pathlib import Path
import sys,os
sys.path.insert(0,str(Path(__file__).parent))
from pins import *
stage,v=sys.argv[1:]
assert stage in ['prep','eval'] and v in ['v0','v1','v2'] and sys.executable==str(py)
assert os.sched_getaffinity(0)=={3}
audit_pins()
assert not (O/'eval.lock').exists()
tag=stage+'_'+v
path=O/(('eval' if stage=='eval' else tag)+'.lock')
paths=[R,R/'evidence',O,H,H/'tmp',H/'cache',H/'home',H/'mpl']
start=elapsed()
limit=min(350 if stage=='eval' else 75,920-start)
assert limit>40
env={k:os.environ[k] for k in ('J','R','H','O','S','D','M','W','TMPDIR','MPLCONFIGDIR','HOME','XDG_CACHE_HOME','OMP_NUM_THREADS','MKL_NUM_THREADS','OPENBLAS_NUM_THREADS','NUMEXPR_NUM_THREADS','BLIS_NUM_THREADS')}
env.update(TMP=env['TMPDIR'],TEMP=env['TMPDIR'],PATH='/usr/bin:/bin',LANG='C.UTF-8',MPLBACKEND='Agg')
files={str(f):sha(f) for f in sorted(H.rglob('*')) if f.is_file() and f.relative_to(H).parts[0] not in ('home','cache','tmp','mpl')}
cfg=dict(files=files,env=env,interpreter=str(py),flags='-IB',cpu=3,version=v)
if stage=='eval':
 assert json.loads((O/('prep_'+v+'.json')).read_text())['exit']==0
 assert cfg==json.loads((O/('prep_'+v+'.lock')).read_text())
 for f in files:Path(f).chmod(0o400)
 cfg.update(prep={str(f):sha(f) for f in O.glob('prep*') if f.is_file()})
print(stage,'trước',room(paths),usage(),flush=True)
put(path,cfg)
path.chmod(0o400)
env.update(LOCK=str(path),LOCK_SHA=sha(path),ORIGIN=str(start),LIMIT=str(limit))
cmd=[str(py),'-IB',str(H/v/'eval.py'),stage]
mon=O/(tag+'.monitor')
with mon.open('x',buffering=1) as m,(O/(tag+'.log')).open('x') as log:
 def emit(**kw):m.write(encode(kw)+'\n')
 emit(pre=system(),disk=room(paths),usage=usage(),cmd=cmd,limit=limit,lock=sha(path))
 proc=subprocess.Popen(cmd,cwd=H,env=env,stdout=log,stderr=subprocess.STDOUT)
 peak=0
 stop=None
 last=-1
 try:
  while proc.poll() is None:
   t=elapsed()-start
   try:
    status=Path('/proc',str(proc.pid),'status').read_text().splitlines()
    rss=max([int(line.split()[1]) for line in status if line.startswith(('VmHWM:','VmRSS:'))]+[0])
   except (FileNotFoundError,ProcessLookupError):rss=0
   peak=max(peak,rss+resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
   a=usage()
   free,ino,_=disk(O)
   reserve=60*Mi
   if t-last>=.95 or free<1250*Mi or max(a)>125*Mi:
    emit(t=t,peak_kib=peak,usage=a,free=free,ino=ino)
    last=t
   if t>=limit or peak>1400*1024 or free<1024*Mi+reserve or max(a)+reserve>200*Mi or ino<10000:
    stop=[t,peak,free,a,ino]
    break
   time.sleep(.10 if free>=1250*Mi else .025)
 finally:
  if proc.poll() is None:
   proc.terminate()
   try:proc.wait(timeout=1)
   except subprocess.TimeoutExpired:proc.kill();proc.wait()
 peak=max(peak,resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss+resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
 data=dict(exit=proc.returncode,stop=stop,peak_kib=peak,seconds=elapsed()-start,usage=usage(),disk=disk(O),system=system())
 put(O/(tag+'.json'),data)
 print(encode(data),flush=True)
assert not stop and peak<1500*1024 and proc.returncode==0
assert all(sha(Path(f))==h for f,h in files.items())
