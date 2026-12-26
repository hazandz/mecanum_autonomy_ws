from pathlib import Path as P
import time,hashlib,json,sys,os
R=P('/home/hazan/ppo_experiments/EXP_C2_v1_1')
J='bc51eb36958fec208984f2e53337469a'
S=R/('PPO_C2_35_'+J)
D=R/'evidence'/('PPO-C2-35-'+J)
reports=[["a0bc2c66190552c3c72df3cbbd2f6d57","975d6318d8b23e706dc91f93a57327b200e11e94c2309ea01adc33693075ff86"],["0ff08dd3ff3bc381996327b86b6d647c","958b119931c1669068481c34391509e7c12ab1a40a6a8b68fced6e2dfd9c188b"],["bb370284b971d862f12dd825e655b9cf","db7c02e125c889ac4bf1952038018acebf14e4e91ebfe0c86d3293ac0dbf128a"],["7138c3d7f5f94f1ad35b8249275e8ad0","a88f03abfa0fc993179e7e5da1ea9c9322093cbbff11585cef8bf2125e0b9d9b"]]
H=R/('PPO_C2_34_'+reports[0][0])
E=R/'evidence'/H.name.replace('_','-')
U=R/('PPO_C2_32_'+reports[2][0])
V=R/('PPO_C2_30_'+reports[3][0])
W=R/'PPO_C2_18_R1_cc66b61d870b25df0d168057e00742f1/round1'
def sha(f):
 assert f.is_file() and f.resolve(strict=True)==f and f.stat().st_nlink==1 and 'final_test' not in str(f)
 with f.open('rb') as fd:return hashlib.file_digest(fd,'sha256').hexdigest()
def read(f):return json.loads(f.read_text())
def encode(v):return json.dumps(v,separators=(',',':'),ensure_ascii=False,allow_nan=False)
def usage():
 m=os.statvfs(R)
 rss={}
 for d in P('/proc').glob('[0-9]*'):
  try:
   if (d/'cwd').resolve() in [S,D,P('/home/hazan/codex-lanes/PPO')]:
    rss[d.name]=int((d/'status').read_text().split('VmRSS:')[1].split()[0])
  except (OSError,IndexError):pass
 files=[p.stat() for root in (S,D) for p in [root,*root.rglob('*')]]
 return dict(elapsed=time.clock_gettime(7)-36059.27,free=m.f_bavail*m.f_frsize,inodes=m.f_favail,available_kib=int(P('/proc/meminfo').read_text().split('MemAvailable:')[1].split()[0]),rss_kib=rss,allocated=sum(v.st_blocks*512 for v in files),apparent=sum(v.st_size for v in files))
def verify():
 b=(S/'brief.txt').read_text()
 job=['PPO','PPO-C2-35-20261223-a0bc2c66-01',b]
 assert hashlib.sha256(encode(job).encode()).hexdigest()=='25b95af1bc34e912cf65f0f2b82fcffb52803846679b5c65bdfd30c90a617005'
 assert sha(S/'brief.txt')=='df67afc2c43615553a7409a9fb2d2f4aa6d225c15d4eb6a8141511fb620f6cc2'
 assert sha(H/'pins.json')=='36fadc5e3e5f0e9079ffe551a4faedd1bd8e2a9e345026d01fc329123e84752a'
 old=read(H/'pins.json')
 pins=dict(old['pins'])
 assert old['requirements']==sha(R/'requirements.lock')
 for f in [E/'manifest.sha256',E/'A.zip',E/'B.zip',H/'config.json',H/'pins.json',H/'v0/experiment.py',H/'control1.py',E/'test_v1.lock',E/'run_v1.lock',E/'events.jsonl',E/'summary.json',W/'proxy.py',W/'metrics.py',W/'geometry.py',R/'evidence'/V.name.replace('_','-')/'E_CONT.zip',V/'config.json',*[R/'evidence'/d.name.replace('_','-')/'manifest.sha256' for d in (U,V)]]:
  h=sha(f)
  assert h in b and pins.setdefault(str(f),h)==h,f
 assert sha(E/'test_v1.lock')==sha(E/'run_v1.lock')
 more=read(U/'pins.json')
 assert more['pins']==sha(V/'pins.json') and more['manifest']==sha(R/'evidence'/V.name.replace('_','-')/'manifest.sha256')
 for k,h in read(V/'pins.json').items():assert pins[k]==h
 for k,h in more['runtime'].items():assert pins[str(R/'.venv/lib/python3.12/site-packages'/k)]==h
 counts={};locks={}
 for path,h in pins.items():
  f=P(path)
  assert sha(f)==h,f
  if f.name!='manifest.sha256':continue
  seen=set()
  for line in f.read_text().splitlines():
   v,k=line.split('  ',1)
   z=R/k
   assert R in z.parents and z not in seen and sha(z)==v,z
   seen.add(z)
   if z.suffix=='.lock':
    doc=read(z); files=doc.get('files',doc)
    for file,key in files.items():
     u=P(file)
     if z==R/'evidence'/U.name.replace('_','-')/'test.lock' and u==U/'diagnostic.py':u=U/'prep0/diagnostic.py'
     assert sha(u)==key,u
    locks[str(z)]=len(files)
  counts[f.parent.name.split('-')[2]]=len(seen)
 assert counts==dict(old['counts'],**{'34':40}) and sum(counts.values())==265
 assert all(locks[k]==v for k,v in old['locks'].items())
 for f in ('geometry.py','proxy.py','metrics.py','fixtures.json'):assert sha(W/f)==sha(H/'round1'/f)==sha(V/'round1'/f)
 assert sha(W.parent/'scenes.json')==sha(H/'scenes.json')==sha(V/'scenes.json')
 fp=[json.loads(l)['policy'] for l in (E/'events.jsonl').open() if l.startswith(('{"kind":"init"','{"kind":"eval_start"'))]
 assert len(fp)==4 and fp[0]==fp[1] and all(v in b for v in fp)
 return dict(job=J,brief=sha(S/'brief.txt'),reports=reports,counts=counts,locks=locks,pins=pins,requirements=old['requirements'],historical_fp=fp)
if __name__=='__main__':
 print(usage())
 v=verify()
 if len(sys.argv)==1:
  with (S/'pins.json').open('x') as f:f.write(encode(v))
 else:assert v==read(S/'pins.json')
 print(v['counts'],len(v['locks']),sum(v['locks'].values()),len(v['pins']),v['historical_fp'],usage())
