"""Chỉ chạy tuần tự trong một tiến trình cha, không thử lại."""
from pathlib import Path
import os,time,sys,subprocess,hashlib,json
R=Path('/home/hazan/ppo_experiments/EXP_C2_v1_1')
J='bf3b240d44ffdfbd3fcfb55b130c52b3'
W=R/('PPO_C2_04_R2_'+J)
F=R/'evidence'/('PPO-C2-04-R2-'+J)
assert Path(__file__)==W/'launch.py' and sys.flags.isolated and sys.dont_write_bytecode
os.umask(0o077)
def left(cap):
    b=time.clock_gettime(time.CLOCK_BOOTTIME)-44312
    m=time.monotonic()-41620.24
    assert abs(b-m)<1 and max(b,m)+3<cap
    assert Path('/sys/class/power_supply/AC0/online').read_text().strip()=='1'
    return cap-max(b,m)-2
def digest(p):
    assert p==p.resolve()
    return hashlib.sha256(p.read_bytes()).hexdigest()
def verify():
    left(2050)
    for p in (W,F):
        assert p.resolve()==p and not any(x.is_symlink() for x in p.rglob('*'))
    lock=F/'lock.sha256'
    assert digest(lock)==sys.argv[1]
    for f in (lock,R/'evidence/PPO-C2-02-R1-81528369be870674863bba561f4bd04d/manifest.sha256'):
        for l in f.read_text().splitlines():
            h,n=l.split('  ')
            assert (R/n).is_relative_to(R) and digest(R/n)==h
verify()
assert left(1800)>600 and not (F/'counts.jsonl').exists()
env=dict(PATH='/usr/bin:/bin',HOME=str(F/'home'),TMPDIR=str(F/'tmp'),XDG_CACHE_HOME=str(F/'cache'),MPLCONFIGDIR=str(F/'cache/mpl'),LOCK=sys.argv[1],OPENBLAS_NUM_THREADS='1',MKL_NUM_THREADS='1',OMP_NUM_THREADS='1',NUMEXPR_NUM_THREADS='1',BLIS_NUM_THREADS='1',CUDA_VISIBLE_DEVICES='',LANG='C.UTF-8')
for name,cap in [('run',1800),('metrics',2000)]:
    verify()
    log=F/(name+'.exit.json')
    assert not log.exists() and not log.is_symlink()
    start=time.time()
    r=subprocess.run([str(R/'.venv/bin/python'),'-IBu',str(W/(name+'.py'))],env=env,capture_output=True,timeout=left(cap))
    print(name,r.returncode,r.stdout.decode()[-850:],r.stderr.decode()[-650:],flush=True)
    data=json.dumps(dict(name=name,code=r.returncode,start=start,end=time.time(),stdout=r.stdout.decode(),stderr=r.stderr.decode()),ensure_ascii=False).encode()
    left(2050)
    with log.open('xb',buffering=0) as stream:
        left(2050)
        assert stream.write(data)==len(data)
    assert r.returncode==0
    verify()
