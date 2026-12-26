import time,os,sys,hashlib,subprocess,resource,shutil
from pathlib import Path
def elapsed():return max(time.clock_gettime(7)-52356,time.monotonic()-49664)
def guard(reserve=530):
    assert elapsed()<1800-reserve and Path.cwd()==o
    assert all(d.resolve()==d and d.stat().st_uid==os.getuid() for d in (o,w))
    assert shutil.disk_usage(o).free>2**31
o,w=map(lambda k:Path(os.environ[k]),'OW')
def verify(f):
    for line in f.read_text().splitlines():
        guard()
        h,p=line.split('  ',1)
        path=Path(p)
        assert path.resolve()==path and hashlib.sha256(path.read_bytes()).hexdigest()==h,p
phase=sys.argv[1]
guard(940)
verify(o/'inputs.sha256')
args=[sys.executable,'-IB',str(w/'trainer.py'),phase]
if phase=='run':
    verify(o/'lock.sha256')
    assert all((o/(p+'.exit')).read_text().strip()=='0' for p in ('regression','checks'))
    assert not (o/'start.json').exists()
    args.append(hashlib.sha256((o/'lock.sha256').read_bytes()).hexdigest())
guard(940)
print(phase,elapsed(),flush=True)
with (o/(phase+'.log')).open('x') as log:
    guard(940)
    result=subprocess.run(args,stdout=log,stderr=subprocess.STDOUT,timeout=int(1800-540-elapsed()))
guard(490)
with (o/(phase+'.exit')).open('x') as out:print(result.returncode,file=out)
print('Exit',result.returncode,elapsed(),resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss)
sys.exit(result.returncode)
