from pathlib import Path
import sys,itertools,math
sys.path.insert(0,str(Path(__file__).parent))
from verify import *
def save(name,value):
 with (D/name).open('x') as f:f.write(encode(value)+'\n')
def check():
 pre=usage()
 assert pre['free']>=1224*1048576 and pre['inodes']>=10000 and pre['available_kib']>1500*1024
 assert len(os.sched_getaffinity(0))==1 and verify()==read(S/'pins.json')
 assert not (D/'manifest.sha256').exists()
 lock={str(f):sha(f) for f in sorted(S.iterdir())}
 save('preflight.lock',lock)
 sys.path.insert(0,str(W))
 import geometry as geo
 assert P(geo.__file__)==W/'geometry.py'
 assert geo.R==geo.D('.23')
 order=['empty','C1_top','C1_bottom','top','bottom']
 old=set()
 for d in [V,U,H]:
  cfg=read(d/'config.json')
  assert cfg['order']==order
  val=cfg['validation']
  assert {(r['x'],r['y'],r['deg']) for r in val}==set(itertools.product([-.018,.018],[-.03,.03],[-7.5,7.5]))
  for r in val:
   old.add(r['key'])
   assert r['seed']!=3516
   for scene in order[1:]:
    sign=1 if scene.endswith('top') else -1
    assert round((r['boxes'][scene][2 if sign==1 else 3]-r['y'])*sign,3)==(.2 if scene.startswith('C1') else .28)
 rows=[]; keys=[]
 for name,x,y,a in [('i',.009,.015,3.75),('o',.027,.045,11.25)]:
  for index,(dx,dy,deg) in enumerate(itertools.product([-x,x],[-y,y],[-a,a])):
   key=f'v35_{name}{index}'
   assert key not in old and (dx,dy,deg) not in set(itertools.product([-.018,.018],[-.03,.03],[-7.5,7.5]))
   start=(-.95,dy,math.radians(deg));goal=(.95,dy)
   keys.append(dict(key=key,dx=dx,dy=dy,deg=deg,start=start,goal=goal,noise=['tick',*key.encode(),3516]))
   for scene in order:
    bounds=None
    if scene!='empty':
     h=-.20 if scene.startswith('C1') else -.28
     bounds=[round(dx-.10,3),round(dx+.10,3)]+([round(dy-h,3),3.8] if scene.endswith('top') else [-3.8,round(dy+h,3)])
    box=geo.Box(*bounds) if bounds else None
    geo.validate(start,goal,box)
    gaps=[geo.segment(p,p,box)[1] for p in (start,goal)]
    assert min(gaps)>0
    t,g=geo.segment(start,goal,box)
    rows.append(dict(key=key,scene=scene,box=bounds,endpoint_gaps=list(map(str,gaps)),first=None if t is None else str(t),direct_gap=str(g),blocked=t is not None,clean_margin_ok=g>=geo.D('.10')))
 assert len(rows)==80 and len(keys)==16
 misses=[r['key']+'_'+r['scene'] for r in rows if r['blocked']!=(r['scene']!='empty')]
 save('geometry.json',dict(keys=keys,rows=rows,misses=misses))
 for scene in order:
  rr=[r for r in rows if r['scene']==scene]
  print(scene,len(rr),sum(r['blocked'] for r in rr),set(r['direct_gap'] for r in rr),min(geo.D(g) for r in rr for g in r['endpoint_gaps']))
 assert lock=={str(f):sha(f) for f in sorted(S.iterdir())}
 end=usage()
 save('preflight.json',dict(pre=pre,end=end,job=J,request='PPO-C2-35-20261223-a0bc2c66-01',job_sha256='25b95af1bc34e912cf65f0f2b82fcffb52803846679b5c65bdfd30c90a617005',pid=58121,cpu=list(os.sched_getaffinity(0)),status='STOPPED_GEOMETRY' if misses else 'REVIEW',miss_count=len(misses),decision='INCONCLUSIVE',episodes=0,actions=0,ticks=0,resets=0,optimizer=0,training=0,rollout=0,new_checkpoints=0,corrections=0))
 print(pre,end)
 if misses:sys.exit(35)
check()
