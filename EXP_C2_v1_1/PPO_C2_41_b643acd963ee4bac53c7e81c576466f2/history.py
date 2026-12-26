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
X,F,K,R,S,W,T,G=[P(os.environ[k]) for k in 'XFKRSWTG']
J=os.environ['J']
def guard():
 need(not (F/'STOP').exists() and time.clock_gettime(7)-194771.76<2570)
def rand(k,n,t):
 return np.random.Generator(np.random.PCG64([t,*k.encode(),n])).normal(0,[.002,.002,.005])
def stream(k,n):
 return sha(np.array([rand(k,n,10*j) for j in range(1,301)],dtype='<f8').tobytes())
def validate():
 plan=read(F/'plan.json')
 need(plan['pins']==digest(F/'before.json') and plan['protocol']==digest(W/'protocol.md') and plan['job']==J)
 refs=read(S/'config.json')['validation']
 other=read(K/'plan.json')['validation']+refs[10:12]
 cases=[];schedule=[];streams={};matches=[]
 for j,(v,c) in enumerate(zip(plan['validation'],plan['cases'],strict=True)):
  m,i=divmod(j,10);s=1-2*(i%2);g=['C1_top','C1_bottom'][i%2]
  r=(other if m==1 else refs)[i]
  k,n=v['key'],v['seed'];a,b=v['start'],v['goal'];box=v['boxes'][g]
  need(c['group']=='G'+str(m+1) and c['scene']==g and c['id']==k+'_'+g and c['key']==k and c['ref']==r['key'])
  need(c['clean_applicable']==(m<3) and v['noise']==['tick',*k.encode(),n])
  if m<2:need((k,n)==(r['key'],r['seed']))
  else:
   need(k=='v41_G%d_%02d'%(m+1,i) and n==int.from_bytes(hashlib.sha256(('PPO-C2-41/noise/'+J+'/'+k).encode()).digest()[:4],'big'))
  if m in (1,2):need([a,b]==[r['start'],r['goal']])
  else:
   sign=s*(1 if m==0 else -1)
   need([a,b]==[[-.95,sign*(51+i*3)/1000,math.radians(sign*(6+i))],[.95,-sign*(11+2*i)/1000]])
  if m in (0,2):need(box==r['boxes'][g] and v['x']==r['x'])
  else:
   x=(160+15*i)*(-1 if i//2%2==0 else 1) if m==1 else 580+i*2
   need(box[:2]==[(x-100)/1000,(x+100)/1000] and v['x']==x/1000)
   if m==1:need(box[2:]==r['boxes'][g][2:])
   else:need(box[2+i%2]==s*(227+4*i)/1000 and box[3-i%2]==s*3.8)
  need(-4<=box[0]<box[1]<=4 and -4<=box[2]<box[3]<=4 and box[1]+.23<b[0] and (b[0]-box[1]-.23>=.25)==(m<3))
  y=round(b[1]-s/2,3)
  need(c['route']==[a[:2],[a[0],y],[b[0],y],b])
  for (p,q),d in zip([*itertools.pairwise(c['route']),(a,a),(b,b),(a,b)],c['gaps']+c['ends']+[c['direct']],strict=True):
   need(abs(gap(p,q,box)-d)<2e-12)
  need(min(c['gaps']+c['ends'])>=.1)
  sh=[a,b,box,4,.23];z=stream(k,n)
  need(z==c['stream'] and stream(r['key'],r['seed'])==c['reference_stream'] and (z==c['reference_stream'])==(m<2))
  need(H(sh)==c['geo'] and H([sh,z])==c['signature'])
  cases.append((v,g,c));schedule.extend([[l,k,g] for l in 'BH'])
  streams[k,n]=z
  matches.append(Counter())
 need(plan['schedule']==schedule and len(cases)==len(streams)==len(set(c['signature'] for v,g,c in cases))==40)
 iv=read(K/'inventory.json');hist={};known=set();poses=set();goals=set();obstacles=set();bygeo=defaultdict(set);ids=set()
 for rel in list(iv['files'])+[str((K/'events.jsonl').relative_to(X)),'C40/plan.json']:
  guard()
  if rel=='C40/plan.json':
   src=((v['key'],v['start'],v['goal'],box,v['seed']) for v in read(K/'plan.json')['validation'] for box in v['boxes'].values())
  else:src=sources(X/rel)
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
   if rel in iv['files']:need(row==iv['records'][rel],rel)
   hist[rel]=row
 need(len(hist)==96 and iv['records'].items()<=hist.items() and H(sorted(ids))==iv['digest'])
 training=exposure_chain()
 need(training==read(R/'training.json'))
 combined={p for p,b in bygeo}
 for j,(v,g,c) in enumerate(cases):
  p=tuple(v['start']+v['goal']);box=tuple(v['boxes'][g])
  z=bygeo[p,box]
  seen=[]
  for k,n in sorted(z):
   need(k and n is not None)
   h=stream(k,n)
   need(c['stream']!=h)
   seen.append([k,n,h])
  matches[j]=dict(id=c['id'],start=tuple(v['start']) in poses,goal=tuple(v['goal']) in goals,pose_goal=p in combined or p in ids,box=box in obstacles,geometry=bool(z),stream_mapping=(v['key'],v['seed']) in known,same_geometry_history=seen,overlap=False)
  need(bool(z)==(j//10==2) and matches[j]['stream_mapping']==(j<20))
 return cases,dict(matches=matches,records=hist,training=training,unique_pre40=len(ids),coverage='INVENTORIED_ONLY')
if __name__=='__main__':
 _,z=validate()
 with (F/'history.json').open('xb') as f:f.write(enc(z))
 print(len(z['records']),z['unique_pre40'])
 for i in range(0,40,10):print({k:sum(v[k] for v in z['matches'][i:i+10]) for k in ['start','goal','pose_goal','box','geometry','stream_mapping','overlap']})
