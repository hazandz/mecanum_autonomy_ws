from meter import *
import csv,math,gzip,statistics
plan=read(F/'plan.json')
episodes=list(map(json.loads,(F/'episodes.jsonl').open()))
Q=map(json.loads,gzip.open(F/'trace.gz','rt'))
U=map(json.loads,gzip.open(F/'extra.gz','rt'))
assert len(episodes)==80
rows={};pairs=[];total=0
def score(e,arm,k,g):
 global total
 loc=r['start'];vel=[0.]*3;path=[];prefix=[];post=[];turn=[];count=longest=0
 zero=hold=t0=d0=where=stop_d=stop_m=first_good=obs=threshold=None
 rising=0;cost=0.;t=0
 for j in range(1,e['steps']+1):
  q=next(Q)
  i,epoch,n,s,x,d,first,active,choice,chosen,v,estimate,ticks,before,after,noise,valid=next(U)
  assert valid and i==q[0]==e['id']=='_'.join([arm,k,g]) and j==n and t==s and first==(n==e['trigger'])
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
for j,(arm,k,g) in enumerate(plan['schedule']):
 checkres(measure())
 r=plan['validation'][j//10]
 a=rows[arm,k,g]=score(episodes[j],arm,k,g)
 if arm=='B':continue
 b=rows['B',k,g]
 assert b['trigger']==a['trigger'] and b['obs_sha']==a['obs_sha'] and b['pre_gap']==a['pre_gap']
 passed=dict(goal_hold=a['goal'] and a['samples']>=101,no_collision=a['reason']!='collision',no_OOB=a['reason']!='OOB',clearance=a['gap']>=.10,zone_kept=not b['zone'] or bool(a['zone']),clean_kept=not b['clean_zone'] or a['clean_zone'],return_kept=not a['returned'] or b['returned'])
 diff={z:a[z]-b[z] for z in a.keys()&b.keys() if type(a[z]) in (int,float,bool) and type(b[z]) in (int,float,bool)}
 review=[z for z in ('gap','post_gap','path','turn','zone','dmin','end_d','seconds','clip','reward') if z in diff and diff[z]*(1 if z in ('gap','post_gap','reward') else -1)<0]
 if a['late'] or not a['trigger']:review.append('late_or_absent')
 pairs.append(dict(id=k+'_'+g,scene=g,key=k,prefix=(a['trigger'] or a['steps']+1)-1,fail=[k for k,v in passed.items() if not v],review=review,delta=diff,B=b,H=a))
assert next(Q,None) is None and next(U,None) is None
fin=read(F/'finish.json')
assert fin['ticks']==total and fin['counts']['eval']==sum(v['steps'] for v in rows.values())
groups={};totals={};stats={}
for arm in 'BH':
 for tag in 'io':
  keys=[v['key'] for v in plan['validation'] if v['key'][4]==tag]
  assert len(keys)==4
  for level,pre in [('C1','C1_'),('easy','')]:
   def ok(g,z):return {k for k in keys if rows[arm,k,g][z]}
   a=ok('empty','zone');b=ok(pre+'top','clean_zone');c=ok(pre+'bottom','clean_zone')
   gs=[rows[arm,k,g] for k in keys for g in ['empty',pre+'top',pre+'bottom']]
   unsafe=sum(z['reason'] in ('collision','OOB') for z in gs)
   groups[arm+tag+level]=dict(empty=len(a),top=len(b),bottom=len(c),both=sorted(b&c),unsafe=unsafe,goal=sum(z['goal'] for z in gs),minimum=min(z['gap'] for z in gs),primary=len(a)==len(b)==4 and len(b&c)>=3 and not unsafe)
 rr=[z[arm] for z in pairs]
 totals[arm]={**{k:sum(bool(z[k]) for z in rr) for k in ['zone','clean_zone','returned','trigger','late','zero_tick','hold_tick']},**{k:sum(z['reason']==k for z in rr) for k in ['goal','collision','OOB','stuck','cutoff','horizon']}}
 stats[arm]={k:[len(v),min(v),statistics.mean(v),max(v)] for k in ('gap','post_gap','seconds','path','turn','reward','dmin','end_d','samples','zero_s','stop_m','stop_d','post_path','post_yaw','true_m','obs_m','commit_s','trigger_tick') if (v:=[x[k] for x in rr if x[k] is not None])}
failed={v['id']:v['fail'] for v in pairs if v['fail']}
summary=dict(verdict=('NOT_SUPPORTED' if failed else 'SUPPORTED')+'_IN_THIS_HOLDOUT_SAMPLE',failed=failed,groups=groups,totals=totals,stats=stats,prefix=sum(v['prefix'] for v in pairs),reductions={z['id']:z['delta']['gap'] for z in pairs if z['delta']['gap']<0},fin=fin)
save(F/'pairs.json',pairs)
flat=[dict(**{k:v for k,v in q.items() if k not in ('B','H','delta')},**{arm+'_'+k:v for arm in ['B','H','delta'] for k,v in q[arm].items()}) for q in pairs]
with (F/'pairs.csv').open('x') as f:
 w=csv.DictWriter(f,sorted(set().union(*(v.keys() for v in flat))))
 w.writeheader();w.writerows(flat)
save(F/'summary.json',summary)
print(encode(totals),failed,measure())
