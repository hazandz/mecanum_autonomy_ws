import sys,resource,subprocess,shutil
from pathlib import Path
sys.path.insert(0,str(Path(__file__).parent))
from pins import *
def guard():
 assert 0<elapsed()<1250 and shutil.disk_usage(R).free>2**30
 assert Path.cwd()==D and W.resolve()==W and D.resolve()==D
 assert all(not x.is_symlink() and (not x.is_file() or x.stat().st_nlink==1) for d in [W,D] for x in d.rglob('*'))
def put(p,s):
 with p.open('x') as f:f.write(s)
def lock(name,files):
 guard()
 put(D/name,''.join(sha(p)+'  '+str(p)+'\n' for p in sorted(set(files)) if p.is_file()))
 print(name,sha(D/name),flush=True)
def check(name):
 for line in (D/name).read_text().splitlines():
  h,x=line.split('  ',1)
  assert sha(Path(x))==h,x
def execute(phase):
 guard()
 check('inputs.sha256')
 args=[str(R/'.venv/bin/python'),'-IB',str(W/('metrics.py' if phase=='metrics' else 'run16.py')),phase]
 if phase in ('run','metrics'):
  assert sha(D/'lock.sha256')==sys.argv[2]
  check('lock.sha256')
  args.append(sys.argv[2])
 start=elapsed()
 assert start<1100
 print(phase,start,flush=True)
 with (D/(phase+'.log')).open('x') as f:
  try:code=subprocess.run(args,stdout=f,stderr=subprocess.STDOUT,timeout=int(1240-elapsed()),cwd=D).returncode
  except subprocess.TimeoutExpired:code=124
 rec=dict(phase=phase,start=start,end=elapsed(),exit=code,children_peak_kib=resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss)
 put(D/(phase+'.exit'),str(code)+'\n')
 put(D/(phase+'.time.json'),json.dumps(rec))
 print(rec,flush=True)
 if code:sys.exit(code)
 check('inputs.sha256')
guard()
resource.setrlimit(resource.RLIMIT_AS,(2**31,2**31))
os.environ.update(R=str(R),W=str(W),O=str(D),E=str(E),P=str(P),L=str(L/'round1'),ATTEMPT='16',HOME=str(W/'home'),MPLCONFIGDIR=str(W/'mpl'),XDG_CACHE_HOME=str(W/'cache'),TORCH_HOME=str(W/'cache'),TMPDIR=str(D/'tmp'),TMP=str(D/'tmp'),TEMP=str(D/'tmp'),PYTEST_DISABLE_PLUGIN_AUTOLOAD='1',CUDA_VISIBLE_DEVICES='')
for k in ('OMP','MKL','OPENBLAS','NUMEXPR','VECLIB','BLIS'):os.environ[k+'_NUM_THREADS']='1'
os.environ['VECLIB_MAXIMUM_THREADS']='1'
verify()
if sys.argv[1]=='prepare':
 files=list(W.rglob('*'))+list(D.glob('*'))+[E/'manifest.sha256',E/'round1/lock.sha256',L/'manifest.sha256',L/'round1/lock.sha256',P/'manifest.sha256',L/'round1/Bcases.jsonl',L/'round1/eval_steps.jsonl']
 files.extend(Path(l.split('  ',1)[1]) for l in (E/'round1/lock.sha256').read_text().splitlines() if '/.venv/' in l or '/P1_2/' in l)
 files.extend(E/'round1'/n for n in ['A/initial.json','A/steps.jsonl','A/minibatches.jsonl','A/episodes.jsonl','A/eval_steps.jsonl','A/results.jsonl','eval.json','Acases.jsonl'])
 lock('inputs.sha256',files)
 execute('regression')
 execute('checks')
 verify()
 lock('lock.sha256',files+list(D.rglob('*'))+list(W.rglob('*')))
elif sys.argv[1]=='run':
 assert not (D/'start.json').exists() and all((D/(f+'.exit')).read_text().strip()=='0' for f in ['regression','checks'])
 execute('run')
 verify()
 execute('metrics')
 check('lock.sha256')
 verify()
else:raise ValueError()
