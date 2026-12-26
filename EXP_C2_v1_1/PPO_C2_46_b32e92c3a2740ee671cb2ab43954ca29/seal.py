import os,sys
sys.path.insert(0,os.path.dirname(os.path.abspath(__file__)))
from check import *
pre='before.json inputs.json forensic.json lock.json inventory.json plan.json smoke_inputs.json smoke.json prelock.json'.split()
post='freeze.sha256 load.json preflight.json cohort.jsonl trace.gz guard.gz extra.gz events.jsonl last.jsonl episodes.jsonl finish.json hold.gz rows.csv rows.json issues.json groups.json resources_pre.json'.split()
def manifest(files):
 return ''.join(f'{digest(f)}  {f}\n' for f in sorted(files))
def freeze():
 assert verify46()==raw(F/'before.json') and allowed==raw(F/'inputs.json')
 assert raw(F/'forensic.json')['go'] and len(verify_plan()['cases'])==40
 for p in W.glob('*.py'):compile(p.read_bytes(),str(p),'exec')
 assert not any((F/k).exists() for k in post+['stop.json','audit_started.json'])
 m=safe()
 assert m[1]>=1224*M and m[0]<1600 and m[9]<25*M
 save('prelock.json',dict(time=time.time_ns(),checks=static(),usage=m,order=digest(F/'plan.json'),algorithm_changes=0))
 (F/'freeze.sha256').open('x').write(manifest([*W.iterdir(),*(F/k for k in pre)]))
 print(digest(F/'freeze.sha256'))
def capture():
 data=[parse(v) for v in (F/'meter.jsonl').read_bytes().splitlines(True) if v.endswith(b'\n')]
 return dict(n=len(data),first=data[0][0],last=data[-1][0],gap=max(b[0]-a[0] for a,b in itertools.pairwise(data)),free=min(a[1] for a in data)/M,inodes=min(a[2] for a in data),maxima=[max(a[i] for a in data)/M for i in range(3,10)],sample=sample())
def seal():
 save('resources_pre.json',capture())
 files=[F/k for k in post]
 if any(not f.exists() for f in files):
  save('partial.json',dict(at=time.time_ns(),decision='INCONCLUSIVE'))
  files=[f for f in files+[F/'partial.json',F/'stop.json'] if f.exists()]
 (F/'manifest.sha256').open('x').write(manifest(files))
 print(digest(F/'manifest.sha256'))
if __name__=='__main__':(freeze if sys.argv[1]=='freeze' else seal)()
