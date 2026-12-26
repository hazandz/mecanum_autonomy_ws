"""Chạy đồng bộ từng vòng từ W, không chọn T11 vì vượt quyền."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

def elapsed():
    return max(time.monotonic()-127546,time.clock_gettime(time.CLOCK_BOOTTIME)-130238)

W=Path(__file__).resolve().parent
F=Path(os.environ['F'])
n=int(sys.argv[1])
assert 0<=n<=2 and elapsed()<1870 and shutil.disk_usage(W).free>250_000_000
run=F/f'run{n}'
run.mkdir()
for d in ['tmp','cache','home','mpl']:
    (run/d).mkdir()
src=W/f'round{n}'
with (run/'inputs.sha256').open('x') as out:
    for p in sorted([*src.iterdir(),*W.glob('*.json'),*(W/'r1').iterdir(),Path(__file__)]):
        assert p.resolve()==p and p.stat().st_nlink==1 and p.is_file()
        print(hashlib.sha256(p.read_bytes()).hexdigest(),p,file=out)
env=dict(os.environ,HOME=str(run/'home'),TMPDIR=str(run/'tmp'),XDG_CACHE_HOME=str(run/'cache'),
         MPLCONFIGDIR=str(run/'mpl'),PYTEST_DISABLE_PLUGIN_AUTOLOAD='1',
         OMP_NUM_THREADS='1',OPENBLAS_NUM_THREADS='1',MKL_NUM_THREADS='1')
for group,tests in [('r1',['test_proxy.py','test_r1.py','--deselect=test_proxy.py::test_T11']),
                    ('c2',['test_c2.py'])]:
    cmd=[sys.executable,'-IB','-m','pytest','-c','/dev/null','--rootdir=.', '-p','no:cacheprovider',
         '-s','-v','--tb=short',*tests]
    start=elapsed()
    limit=min(150,int(2090-start))
    assert limit>0
    with (run/(group+'.log')).open('x') as out:
        try:
            rc=subprocess.run(cmd,cwd=src,env=env,timeout=limit,stdout=out,stderr=subprocess.STDOUT).returncode
        except subprocess.TimeoutExpired:
            rc=124
    record=dict(elapsed_start=start,elapsed_end=elapsed(),start_epoch=time.time()-elapsed()+start,
                cwd=str(src),cmd=cmd,timeout=limit,exit=rc)
    print(record,flush=True)
    with (run/(group+'.json')).open('x') as out:
        json.dump(record,out,indent=2)
    if rc==124:
        sys.exit(rc)

