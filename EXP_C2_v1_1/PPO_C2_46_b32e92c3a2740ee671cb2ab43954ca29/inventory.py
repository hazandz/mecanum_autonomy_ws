import os,sys,hashlib,json,sqlite3,time,subprocess,gzip,math,struct,base64,statistics,itertools,re
from pathlib import Path as P
from collections import Counter,defaultdict
from decimal import Decimal as D
os.sched_setaffinity(0,{12})
def need(ok,*why):
 if not ok:raise ValueError(why)
def enc(x):return json.dumps(x,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode()
def sha(b):return hashlib.sha256(b).hexdigest()
def H(x):return sha(enc(x))
def read(p):return json.loads(p.read_bytes())
def digest(p):
 with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def gap(a,b,box):
 wall=3.77-max(map(abs,(*a[:2],*b[:2])))
 if box is None:return wall
 l,r,d,u=box
 x,y=a[:2];dx=b[0]-x;dy=b[1]-y
 low,high=0.,1.
 for c,v,lo,hi in [(x,dx,l,r),(y,dy,d,u)]:
  if v:
   s,t=sorted([(lo-c)/v,(hi-c)/v])
   low=max(s,low);high=min(t,high)
  elif c<lo or c>hi:high=-1
 if low<=high:return min(wall,-.23)
 def end(i,j):return math.hypot(max(l-i,0,i-r),max(d-j,0,j-u))
 best=min(end(x,y),end(*b[:2]))
 if dx or dy:
  for i in (l,r):
   for j in (d,u):
    z=((i-x)*dx+(j-y)*dy)/(dx*dx+dy*dy)
    if 0<z<1:best=min(best,math.hypot(x+z*dx-i,y+z*dy-j))
 return min(wall,best-.23)
def sources(f):
 n=f.name
 if n=='fixtures.json':
  for k,(p,g) in read(f).items():yield k,p,g,None,None
 elif n in ['config.json','scenes.json']:
  doc=read(f)
  for v in ([doc] if n=='scenes.json' else doc.get('validation',[])):
   for b in v['boxes'].values():yield v.get('key',v.get('pair')),v['start'],v['goal'],b,v['seed']
 elif n=='geometry.json':
  for v in read(f)['keys']:yield v['key'],v['start'],v['goal'],None,3516
 elif n=='events.jsonl':
  with f.open() as stream:
   for line in stream:
    if '"reset"' in line:
     r=json.loads(line)
     if isinstance(r,dict) and r.get('kind')=='reset':yield r['key'],r['pose'],r['goal'],r['bounds'],r['seed']
 elif n in ['eval.json','episodes.jsonl','Acases.jsonl','Bcases.jsonl','train.jsonl']:
  for row in (read(f) if n=='eval.json' else map(json.loads,f.open())):
   v=row.get('manifest') if n=='episodes.jsonl' else row
   if v:yield v['id'],v['pose'],v['goal'],None,v['noise']
def reader(f):
 with (gzip.open(f,'rb') if f.suffix=='.gz' else f.open('rb')) as stream:
  for line in stream:
   need(line.endswith(b'\n'))
   yield json.loads(line)
def take(stream):
 a=next(stream,None);need(a is not None,'thiếu dòng');return a
def exposure_chain():
 base=next(X.glob('evidence/PPO-C2-02-R1-*/P1_2'))
 ids=Counter();seeds={}
 for i,v in enumerate(reader(base/'train_steps.jsonl'),1):
  if i%5000==0:guard()
  ids[v['case']]+=1
  need(seeds.setdefault(v['case'],v['seed'])==v['seed'])
 schedule={r['id']:r['noise'] for r in reader(base/'train.jsonl') if r['id'] in ids}
 lengths=Counter()
 for v in reader(base/'episodes.jsonl'):lengths[v['case']]+=v['length']
 out={'C02-R1':dict(path=str(base),ids=len(ids),decisions=sum(ids.values()),matches=seeds==schedule and ids==lengths and sum(ids.values())==read(base/'ck50/COMPLETE.json')['timesteps'],digest=H(sorted(seeds.items())))}
 for tag,branch,seed in [('24-R1','E',11),('30','E_CONT',2915),('34','B',3415)]:
  f=next(X.glob('evidence/PPO-C2-'+tag+'-*/events.jsonl'))
  cfg=read(X/f.parent.name.replace('-','_')/'config.json')
  resets=[];bad=[]
  for l in f.open():
   if '"kind":"reset"' not in l:continue
   z=json.loads(l)
   if z.get('arm')!=branch or not z['key'].startswith('t'):continue
   name,g,i=z['key'].split('_')
   y=cfg['reset_y'][branch][g][int(i)] if tag=='34' else 0.
   h=cfg['heights'][branch] if tag=='24-R1' else -.2
   bounds={'empty':None,'mid':[-.1,.1,-.12,.12],'top':[-.1,.1,-h,3.8],'bottom':[-.1,.1,-3.8,h]}[g.rstrip('01')]
   if not (z['pose']==[-.95,y,math.radians(cfg['yaw'][g][int(i)])] and z['goal']==[.95,0.] and z['seed']==seed and z['bounds']==bounds):bad.append(z['key'])
   resets.append(z)
  out[tag]=dict(path=str(f),arm=branch,count=len(resets),unique=len(set(r['key'] for r in resets)),seed=seed,digest=H(resets),bad=bad)
 return out
import numpy as np
import pins
from pins import X,F,J,A
K=next(X.glob('evidence/PPO-C2-40-*'))
def guard():pins.safe()
def rand(k,n,t):
 return np.random.Generator(np.random.PCG64([t,*k.encode(),n])).normal(0,[.002,.002,.005])
def stream(k,n):
 return sha(np.array([rand(k,n,10*j) for j in range(1,301)],dtype='<f8').tobytes())
def collect():
 iv=read(A/'history.json')
 hist={};known=set();poses=set();goals=set();obstacles=set();bygeo=defaultdict(set);ids=set()
 records=list(iv['records'])
 for d in (A,pins.H,pins.D,pins.V):
  for k in ['plan.json','events.jsonl']:
   if (d/k).exists():records.append(str((d/k).relative_to(X)))
 for rel in records:
  guard()
  f=K/'plan.json' if rel=='C40/plan.json' else X/rel
  pins.get(f)
  if f.name=='plan.json':
   src=((v['key'],v['start'],v['goal'],box,v['seed']) for v in read(f)['validation'] for box in v['boxes'].values())
  else:src=sources(f)
  h1,h2=hashlib.sha256(),hashlib.sha256()
  seeds=set();num=0
  for k,a,b,box,n in src:
   if not num:first=k
   num+=1
   q=tuple(map(float,a+b))
   if n is not None:seeds.add(n)
   h1.update(enc([q,box]));h2.update(enc([k,q,box,n]))
   poses.add(tuple(a));goals.add(tuple(b));obstacles.add(tuple(box or []))
   if box:bygeo[q,tuple(box)].add((k,n))
   known.add((k,n))
   if len(hist)<94:ids.add(q)
  if num:
   row=[num,first,k,h1.hexdigest(),h2.hexdigest(),len(seeds),sorted(seeds)[:5]]
   if rel in iv['records']:need(row==iv['records'][rel],rel)
   hist[rel]=row
 assert len(hist)==103 and iv['records'].items()<=hist.items()
 training=exposure_chain()
 assert training==iv['training']
 return dict(records=hist,training=training,unique=len(bygeo),poses=len(poses),goals=len(goals)),(poses,goals,obstacles,bygeo,known)
def novelty(v,data):
 poses,goals,obstacles,bygeo,known=data
 a,b=v['start'],v['goal'];box,=v['boxes'].values();z=bygeo.get((tuple(a+b),tuple(box)),set())
 match=[[k,n,stream(k,n)] for k,n in sorted(z)]
 sig=stream(v['key'],v['seed'])
 assert all(s!=sig for k,n,s in match)
 return dict(start=tuple(a) in poses,goal=tuple(b) in goals,box=tuple(box) in obstacles,geometry=bool(z),prior=match,noise=(v['key'],v['seed']) in known,full=False)
