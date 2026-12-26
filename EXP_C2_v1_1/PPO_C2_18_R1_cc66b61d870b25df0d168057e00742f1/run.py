"""Mỗi vòng thu thập rồi xác minh danh sách trước khi cho chạy."""
import sys,os,time,subprocess,json,hashlib
from pathlib import Path
def elapsed():
    return max(time.clock_gettime(7)-133500,time.monotonic()-130808)
def sha(p):
    assert p.resolve()==p and p.stat().st_nlink==1 and p.is_file()
    return hashlib.sha256(p.read_bytes()).hexdigest()
D,F,E=map(lambda k:Path(os.environ[k]),'DFE')
n=sys.argv[1]
assert n in ('1','2')
src=D/('round'+n)
run=F/('run'+n)
base=['-m','pytest','-c','/dev/null','--rootdir=.', '-p','no:cacheprovider']
skip='test_proxy.py::test_T11'
r1=['test_proxy.py','test_r1.py']
groups={'r1':r1+['--deselect='+skip],'c2':['test_c2.py'],'extra':['test_extra.py']}
def child(name,args):
    cmd=[sys.executable,'-IB',*args]
    env=dict(os.environ,**{k:str(run/v) for k,v in [('HOME','home'),('TMPDIR','tmp'),('XDG_CACHE_HOME','cache'),('MPLCONFIGDIR','mpl')]},
             OMP_NUM_THREADS='1',MKL_NUM_THREADS='1',OPENBLAS_NUM_THREADS='1',PYTEST_DISABLE_PLUGIN_AUTOLOAD='1')
    start=elapsed()
    limit=min(int(1150-start),240)
    assert limit>0
    out=run/(name+'.log')
    with out.open('x') as f:
        try:rc=subprocess.run(cmd,cwd=src,env=env,stdout=f,stderr=subprocess.STDOUT,timeout=limit).returncode
        except subprocess.TimeoutExpired:rc=124
    with (run/(name+'.json')).open('x') as f:
        json.dump(dict(cmd=cmd,cwd=str(src),epoch_end=time.time(),start=start,end=elapsed(),timeout=limit,exit=rc),f,indent=2)
    print(name,rc,elapsed(),out.read_text().splitlines()[-1:] ,flush=True)
    return rc

def inputs():
    return {str(p):sha(p) for p in sorted([*src.iterdir(),*(D/'r1').iterdir(),*D.glob('*.json'),*D.glob('*.py')])}
def nodes(k):
    return [s for s in (run/(k+'.log')).read_text().splitlines() if s.startswith('test_') and '::' in s]
if sys.argv[2]=='collect':
    run.mkdir()
    for d in ['home','tmp','cache','mpl']:(run/d).mkdir()
    for p in (D/'before').iterdir():
        if p.name not in ('geometry.py','metrics.py','oracle.py'):assert sha(p)==sha(src/p.name)
    with (run/'inputs.json').open('x') as f:json.dump(inputs(),f,indent=2)
    for name,args in dict(all=r1,**groups).items():
        assert child('collect_'+name,base+['--collect-only','-q']+args)==0
    assert nodes('collect_all').count(skip)==1
    assert [x for x in nodes('collect_all') if x!=skip]==nodes('collect_r1')
    assert [len(nodes('collect_'+k)) for k in groups]==[39,45,11]
else:
    assert sys.argv[2]=='execute' and inputs()==json.loads((run/'inputs.json').read_text())
    codes=[child('repro',[str(D/'repro.py')])]
    for name,args in groups.items():
        codes.append(child(name,base+['-s','-v','--tb=short']+args))
    assert inputs()==json.loads((run/'inputs.json').read_text())
    rows=[json.loads(line.split('C2_PATH ')[1]) for line in (run/'c2.log').read_text().splitlines() if 'C2_PATH ' in line]
    old=json.loads((F/'prior/results.json').read_text())['paths']
    diff=[(i,k,a[k],b[k]) for i,(a,b) in enumerate(zip(old,rows)) for k in a if a[k]!=b[k]]
    summary=dict(paths=rows,differences=diff,actions=sum(m['actions'] for m in rows),ticks=sum(m['ticks'] for m in rows),
                 t06_equal=sha(run/'t06.jsonl')==sha(E/'run1/t06.jsonl'),exits=codes)
    with (run/'results.json').open('x') as f:json.dump(summary,f,indent=2)
    print({k:v for k,v in summary.items() if k!='paths'})
    sys.exit(int(any(codes) or len(rows)!=20 or not summary['t06_equal']))
