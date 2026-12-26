import time,resource,os,hashlib,sys,shutil,json
from pathlib import Path
R,S,E,P,W,O=map(lambda k:Path(os.environ[k]),'RSE PWO'.replace(' ',''))
def elapsed():return max(time.clock_gettime(time.CLOCK_BOOTTIME)-62200,time.monotonic()-59508)
def guard(reserve=600):
    assert 0<elapsed()<2700-reserve and resource.getrusage(resource.RUSAGE_SELF).ru_maxrss<2097152
    assert shutil.disk_usage(R).free>2**31
    for d in R,W,O:
        assert d.resolve()==d
def sha(p):
    assert p.resolve()==p and p.is_relative_to(R)
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def put(p,data):
    guard()
    assert p.resolve()==p and (p.is_relative_to(W) or p.is_relative_to(O))
    with p.open('xb') as f:f.write(data.encode() if isinstance(data,str) else data)
def verify():
    for f,d,n in [(E/'manifest.sha256','31a23317e4d72c9b2433f5f0fd0832b9fbf4b3cb9b58ebfaebcc2ba43dfa7948',148),(E/'round1/lock.sha256','3a84be86c38453a321dfedbe583fe6795e27cdc7ea1cc77fe9395a51e190b026',51),(P/'manifest.sha256','4589873f0dc0cbc187d22fe9ca58d217baeb238dc1d18625ebd1cf45b63db982',288)]:
        assert sha(f)==d
        rows=f.read_text().splitlines()
        assert len(rows)==n
        for row in rows:
            guard(180)
            h,p=row.split('  ',1)
            assert sha(R/p)==h,p
        print(n,d,elapsed())
    assert sha(E/'round1/ppo.json')=='fec04a00d946287e8c5e74b26b39f6010d4885b1d0e8ba661885a2e4e2092649'
    assert sha(S/'C/round2/proxy.py')=='b9812b94d72bc3dbbfbaa624f3ee80d632541f1c4726d9d4ad5a1464594b7835'
    assert sha(P/'P1_2/ck50/model.zip')=='4efea91ea66cba4df2dc291e95cb263acd9ed30ab2265053b6f4f8a36a29d4d1'
import subprocess
def manifest(p,files):
    out=''
    for t in sorted(set(files)):
        guard(900)
        out+=sha(t)+'  '+str(t)+'\n'
    put(p,out)
    print(p,len(out.splitlines()),sha(p),flush=True)
def check(p):
    for l in p.read_text().splitlines():
        guard()
        h,f=l.split('  ',1)
        assert sha(Path(f))==h,f
def execute(phase,reserve):
    guard(reserve)
    check(O/'inputs.sha256')
    args=[sys.executable,'-IB',str(W/('metrics.py' if phase=='metrics' else 'run10.py')),phase]
    if phase in ['run','metrics']:
        check(O/'lock.sha256')
        args.append(sha(O/'lock.sha256'))
    start=elapsed()
    print('Bắt đầu',phase,start,flush=True)
    with (O/(phase+'.log')).open('x') as f:
        guard(reserve)
        try:
            code=subprocess.run(args,stdout=f,stderr=subprocess.STDOUT,timeout=int(2700-690-elapsed()),cwd=O).returncode
        except subprocess.TimeoutExpired:code=124
    guard()
    put(O/(phase+'.exit'),str(code)+'\n')
    u=dict(phase=phase,start=start,end=elapsed(),exit=code,children_peak_kib=resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss)
    put(O/(phase+'.time.json'),json.dumps(u))
    print(u,flush=True)
    if code:sys.exit(code)
    check(O/'inputs.sha256')
guard(1250)
verify()
assert Path.cwd()==O
if sys.argv[1]=='prepare':
    files=[p for p in W.rglob('*') if p.is_file()]+[O/f for f in ('criteria.txt','schema.json','P0.json','ppo.json')]
    files+=[Path(l.split('  ',1)[1]) for l in (E/'round1/lock.sha256').read_text().splitlines() if '/.venv/' in l or '/PPO-C2-06-' in l or '/P1_2/' in l]
    files+=[E/'manifest.sha256',P/'manifest.sha256',E/'round1/lock.sha256']
    manifest(O/'inputs.sha256',files)
    execute('regression',1250)
    execute('checks',1250)
    verify()
    manifest(O/'lock.sha256',files+[p for p in O.rglob('*') if p.is_file()])
elif sys.argv[1]=='run':
    assert sha(O/'lock.sha256')==sys.argv[2]
    assert all((O/(f+'.exit')).read_text().strip()=='0' for f in ['regression','checks'])
    assert not (O/'start.json').exists()
    execute('run',1250)
    verify()
    execute('metrics',700)
    check(O/'lock.sha256')
    verify()
else:raise ValueError()
