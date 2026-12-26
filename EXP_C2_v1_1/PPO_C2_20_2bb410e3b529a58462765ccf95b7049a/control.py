import sys,os,resource,shutil,subprocess,time,json
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from pins import *
n,phase=sys.argv[1:]
assert n in ['0','1','2'] and phase in ['prep','run']
assert not (B/'run').exists()
src=D/('src'+n)
out=B/('prep'+n if phase=='prep' else 'run')
def put(p,x):
 with p.open('x') as f:json.dump(x,f,ensure_ascii=False,indent=1)
def files():
 return {str(p):sha(p) for p in sorted([*(p for p in D.rglob('*') if p.is_file()),B/'brief.txt',B/'initial.txt',F,P/'manifest.sha256',E/'manifest.sha256'])}
def usage():
 total=0
 for root in (D,B):
  for p in root.rglob('*'):
   assert not p.is_symlink()
   total+=p.stat().st_blocks*512
 return total,shutil.disk_usage(R).free
assert elapsed()<1800 and os.getcwd()=='/home/hazan/codex-lanes/PPO'
assert verify()==(B/'brief.txt').read_text()
for p in [*W.iterdir(),*(W.parent/'r1').iterdir(),*(W.parent/s for s in ['scenes.json','t06.json','cases.json'])]:
 assert sha(p)==sha(D/p.relative_to(W.parent))
inputs=files()
if phase=='run':
 assert inputs==json.loads((B/('prep'+n)/'passed.json').read_text())
 assert elapsed()<1410
out.mkdir()
for sub in ['home','tmp','cache','mpl']:(out/sub).mkdir()
put(out/'inputs.json',inputs)
env={k:'1' for k in ['MKL_NUM_THREADS','OMP_NUM_THREADS','OPENBLAS_NUM_THREADS','NUMEXPR_NUM_THREADS','VECLIB_MAXIMUM_THREADS','BLIS_NUM_THREADS','PYTEST_DISABLE_PLUGIN_AUTOLOAD']}
env.update(HOME=str(out/'home'),TMPDIR=str(out/'tmp'),XDG_CACHE_HOME=str(out/'cache'),MPLCONFIGDIR=str(out/'mpl'),ATTEMPT=n,OUT=str(out),PATH='/usr/bin:/bin',LANG='C.UTF-8',**{k:os.environ[k] for k in 'DBRWPEFJ'})
def limits():
 os.sched_setaffinity(0,{min(os.sched_getaffinity(0))})
 for k,x in [(resource.RLIMIT_CORE,0),(resource.RLIMIT_FSIZE,128<<20),(resource.RLIMIT_AS,1500<<20)]:
  resource.setrlimit(k,(x,x))
def child(label,args,limit):
 cmd=[str(R/'.venv/bin/python'),'-IB',*args]
 log=out/(label+'.log')
 peak=allocated=0
 space=usage()
 assert space[1]>300<<20 and space[0]<180<<20
 start=elapsed()
 deadline=min(2050 if phase=='run' else 1400,start+limit)
 assert start<deadline
 why=None
 with log.open('x') as f:
  p=subprocess.Popen(cmd,env=env,stdout=f,stderr=subprocess.STDOUT,cwd=D/'round1',preexec_fn=limits)
  try:
   while p.poll() is None:
    size,free=usage()
    space=(max(space[0],size),min(space[1],free))
    if size>220<<20 or free<180<<20 or elapsed()>=deadline:
     why='vượt ngưỡng giám sát'
     break
    time.sleep(.15)
  finally:
   if p.poll() is None:p.kill()
   rc=p.wait()
 end=elapsed()
 peak=resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
 put(out/(label+'.json'),dict(cmd=cmd,cwd=str(D/'round1'),start=start,end=end,deadline=deadline,exit=rc,stop=why,peak_KiB_cumulative=peak,allocated_max_free_min=space))
 print(label,rc,start,end,peak,space,log.read_text().splitlines()[-1:],flush=True)
 return not why and rc==0 and end<deadline
if phase=='prep':
 results=[]
 for k,args,count in [('r1',['test_proxy.py','test_r1.py','--deselect=test_proxy.py::test_T11'],39),('c2',['test_c2.py'],45),('extra',['test_extra.py'],11),('T11',['test_proxy.py::test_T11'],1),('integration',[str(src/'test_pilot.py')],None)]:
  ok=child(k,['-m','pytest','-c','/dev/null','--rootdir=.', '-p','no:cacheprovider','--tb=short','-sv',*args],180)
  log=(out/(k+'.log')).read_text()
  results.append(ok and (count is None or ' '+str(count)+' passed' in log) and ('warning' not in log.lower() or k=='extra'))
 assert all(results),results
 assert sha(out/'t06.jsonl')==sha(E/'run1/t06.jsonl')
 assert files()==inputs
 verify()
 put(out/'passed.json',inputs)
else:
 assert child('experiment',[str(src/'pilot.py')],598)
 assert files()==inputs
 verify()
