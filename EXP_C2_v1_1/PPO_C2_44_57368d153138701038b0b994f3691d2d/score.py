from meter import *
import csv,math,gzip,statistics
plan=read(F/'plan.json')
episodes=list(map(json.loads,(F/'episodes.jsonl').open()))
Q=map(json.loads,gzip.open(F/'trace.gz','rt'))
U=map(json.loads,gzip.open(F/'extra.gz','rt'))
assert len(episodes)==16
rows={};pairs=[];total=0
def score(e,arm,k,g):
 global total
 loc=r['start'];vel=[0.]*3;path=[];prefix=[];post=[];turn=[];count=longest=0
 zero=hold=t0=d0=where=stop_d=stop_m=first_good=obs=threshold=None
 rising=0;cost=0.;t=0
 for j in range(1,e['steps']+1):
  q=next(Q)
  i,epoch,n,s,x,d,first,active,choice,chosen,v,estimate,ticks,before,after,noise,valid=next(U)
  assert valid and i==q[0]==e['id']=='H_'+case['id'] and j==n and t==s and first==(n==e['trigger'])
  cost+=math.fsum(q[12])
  if first:
   t0=s;where=loc;d0=math.dist(loc[:2],r['goal']);obs=d;threshold=q[2]
  if t0 is not None and d>.10:rising+=1
  for (t,w,dist,hit,ok,st,f,gap),xy in zip(ticks,q[17],strict=True):
   count=t-st+1 if st is not None else 0
   longest=max(count,longest)
   if count>=101 and hold is None:hold=t
   if t0 is None:prefix.append(gap)
   else:
    post.append(gap)
    path.append(math.dist(loc[:2],xy))
    turn.append(.005*abs(vel[2]+w[2])*f)
    if count and first_good is None:first_good=t
    if zero is None and not any(w):zero=t;stop_d=dist;stop_m=sum(path)
   loc=xy;vel=w
  loc=q[10]
 assert max(0,longest-1)==e['hold']
 total+=t
 m=dict(ticks=t,samples=longest,hold_tick=hold,first_good=first_good,trigger_tick=t0,trigger_xyz=where,true_m=d0,obs_m=obs,obs_sha=threshold,zero_tick=zero,stop_d=stop_d,stop_m=stop_m,zero_s=None if zero is None else (zero-t0)/100,commit_s=None if t0 is None else e['seconds']-t0/100,post_path=sum(path),post_yaw=sum(turn),pre_gap=min(prefix,default=None),post_gap=min(post,default=None),rebound=rising,reward=cost)
 return {**{z:y for z,y in e.items() if z!='diag'},**m}
from math import dist,hypot,sin,cos
def clamp(v,l,h):return max(l,min(h,v))
def point(p):
 x,y=p
 return [clamp(x,a,b),clamp(y,c,d)]
def geometry(p,q):
 x,y=p;u,v=q[0]-x,q[1]-y
 lo,hi=0,1
 for z,w,l,h in [(x,u,a,b),(y,v,c,d)]:
  if w:
   m,n=sorted(((l-z)/w,(h-z)/w));lo=max(lo,m);hi=min(hi,n)
  elif not l<=z<=h:hi=-1
 assert lo>hi
 opts=[(dist(r,point(r)),t,r,point(r)) for t,r in enumerate((p,q))]
 if u or v:
  for i in (a,b):
   for j in (c,d):
    t=clamp(((i-x)*u+(j-y)*v)/(u*u+v*v),0,1)
    z=[x+t*u,y+t*v]
    opts.append((dist(z,[i,j]),t,z,[i,j]))
 g,t,z,w=min(opts)
 wall=4-max(map(abs,[*p,*q]))
 assert g<wall
 return g-.23,t,z,w
def proj(v,yaw,p,w):
 x,y=w[0]-p[0],w[1]-p[1]
 return ((v[0]*cos(yaw)-v[1]*sin(yaw))*x+(v[0]*sin(yaw)+v[1]*cos(yaw))*y)/hypot(x,y)
for j,(arm,k,g) in enumerate(plan['schedule']):
 checkres(measure())
 r=plan['validation'][j]
 case=plan['cases'][j]
 rows[case['id']]=score(episodes[j],arm,k,g)
assert next(Q,None)==next(U,None)==None and total==read(F/'finish.json')['ticks']
Q=map(json.loads,gzip.open(F/'trace.gz','rt'))
U=map(json.loads,gzip.open(F/'extra.gz','rt'))
for case,r in zip(plan['cases'],plan['validation']):
 z=rows[case['id']]
 a,b,c,d=r['boxes'][case['scene']]
 pose=r['start'];xy=pose[:2];bad=[];trace_min={};windows={}
 for _ in range(z['steps']):
  q,u=next(Q),next(U)
  for tick,pt in zip(u[12],q[17],strict=True):
   t,w,dd,hit,valid,st,frac,gap=tick
   phase='post' if u[7] else 'pre'
   if gap<.1:bad.append(t)
   if phase not in trace_min or gap<trace_min[phase]['gap']:
    calc=geometry(xy,pt)
    assert abs(calc[0]-gap)<2e-12
    px,py=calc[3]
    feature=('L' if px==a else 'R' if px==b else '')+('B' if py==c else 'T' if py==d else '')
    h=point(pose[:2])
    trace_min[phase]=dict(tick=t,gap=gap,feature=feature,closest=calc[3],xy=calc[2],decision=u[2],B=q[8],issued=w,proj_B=proj(q[8],pose[2],pose[:2],h),proj_issued_end=proj(q[9],pose[2],pose[:2],h))
   xy=pt
  pose=q[10]
 T=z['trigger_tick']
 m=min(trace_min.values(),key=lambda i:i['gap'])
 assert m['gap']==z['gap']
 z.update(minima=trace_min,min_tick=m['tick'],first_bad=bad[0] if bad else None,last_bad=bad[-1] if bad else None,bad=len(bad),bad_ms=len(bad)*10,bad_before=sum(T is None or j<=T for j in bad),bad_after=sum(T is not None and j>T for j in bad),precision=z['end_d']<=.05,clean_applicable=case['clean_applicable'])
old=P(os.environ['U'])
base=read(old/'conditions.json')
Q=map(json.loads,gzip.open(F/'trace.gz','rt'))
U=map(json.loads,gzip.open(F/'extra.gz','rt'))
B=map(json.loads,gzip.open(old/'extra.gz','rt'))
Z=map(json.loads,gzip.open(F/'guard.gz','rt'))
for name,z in rows.items():
 ref=base[name]
 before=[next(B) for _ in range(ref['steps'])]
 changed=[];blocked=[];first_diff=None;diffs=0;pre=[];post=[];margin=[];mins=[]
 modes={}
 for n in range(1,z['steps']+1):
  q,u=next(Q),next(U)
  i,j,prefix,l=next(Z)
  assert i==z['id'] and j==n and prefix==(not changed)
  modes[l['mode']]=modes.get(l['mode'],0)+1
  if l['change']:changed.append(u[3])
  if l['no_feasible']:blocked.append(u[3])
  pred=l['bounds'][l['index']]
  margin.append(q[13]-pred)
  mins.append(pred)
  (post if changed else pre).append(q[13])
  if n<=len(before):
   for row,other in zip(u[12],before[n-1][12]):
    if row[1]!=other[1]:
     diffs+=1
     if first_diff is None:first_diff=row[0]
 fields='gap path seconds end_d samples trigger_tick zero_s stop_m reward min_tick first_bad zone'.split()
 delta={k:z[k]-ref[k] if None not in (z[k],ref[k]) else None for k in fields}
 failures=[]
 if z['gap']<.10:failures.append('clearance')
 if not (z['goal'] and z['samples']>=101):failures.append('goal_hold')
 if z['reason']!='goal':failures.append(z['reason'])
 if ref['zone'] and not z['zone']:failures.append('zone')
 if z['clean_applicable'] and ref['clean_zone'] and not z['clean_zone']:failures.append('clean_zone')
 if z['returned'] and not ref['returned']:failures.append('return')
 pairs.append(dict(id=name,delta=delta,failures=failures,both_pass=bool(ref['pass_tick'] and z['pass_tick']),
   applicable=z['clean_applicable'],modes=modes,interventions=changed,blocked=blocked,first_diff=first_diff,
   diff_ticks=diffs,common_ticks=min(z['ticks'],ref['ticks']),pre=min(pre,default=None),post=min(post,default=None),
   min_bound=min(mins),min_margin=min(margin),mean_margin=statistics.mean(margin),over=sum(x<0 for x in margin)))
assert all(next(it,None)==None for it in [Q,U,Z,B])
save(F/'conditions.json',rows)
save(F/'paired.json',pairs)
save(F/'summary.json',dict(conditional='LIMITATIONS_FOUND_IN_THIS_DIAGNOSTIC_SAMPLE' if any(p['failures'] for p in pairs) else 'SUPPORTED_IN_THIS_DIAGNOSTIC_SAMPLE',violations=[p['id'] for p in pairs if p['failures']]))
