"""Chấm trace đã thu, không import mô hình hoặc proxy."""
from meter import *
import math,csv,statistics,gzip,base64,struct
from decimal import Decimal as Dec
from pins import verify,plancheck
verify()
frozen=read(W/'plan.json')
assert plancheck()==frozen
fin=read(F/'finish.json')
ep=list(map(json.loads,(F/'episodes.jsonl').open()))
old={r['id']:r for r in read(D/'episodes.json')}
bounds=list(csv.DictReader((E/'bounds.csv').open()))
B=map(json.loads,(D/'B_eval.jsonl').open())
Q=map(json.loads,gzip.open(F/'trace.gz','rt'))
U=map(json.loads,gzip.open(F/'extra.gz','rt'))
assert len(bounds)==len(ep)==len(frozen['schedule'])==80
table=[]
rows={}
for k,(schedule,e,b) in enumerate(zip(frozen['schedule'],ep,bounds),1):
 checkres(measure())
 arm,key,g=schedule
 i=e['id']
 assert i==b['id']=='_'.join(schedule)
 rows[key,g]=e
 a=old[i]
 n=e['trigger']
 t=(n-1)*10
 assert n==int(b['n']) and t==int(b['tick'])
 hist=[next(B) for _ in range(a['steps'])]
 hit=False
 path=[]
 turns=[]
 v0=None
 last=None
 run=longest=0
 hold=zero=None
 rising=0
 for j in range(1,e['steps']+1):
  q=next(Q)
  who,epoch,m,t0,obs,d,first,active,choice,chosen,v,estimate,ticks=next(U)
  raw=base64.b64decode(obs,validate=True)
  assert [who,epoch,m,t0]==[i,k,j,(j-1)*10] and q[:2]==[i,j*10] and len(q)==21
  assert q[2]==q[3]==hashlib.sha256(raw).hexdigest() and q[4]==hashlib.sha256(raw[288:]).hexdigest()
  assert d==10*struct.unpack('<81f',raw)[72] and len(ticks)==q[14]
  assert first==(d<=.1 and not hit)==(j==n)
  hit|=first
  assert hit==active and encode(choice)==encode([0.,0.,0.] if hit else q[7])
  assert chosen==[z*w for z,w in zip(choice,[.25,.2,.8])]
  rising+=int(hit and d>.1)
  if j<n:assert encode(q)==encode(hist[j-1])
  if j==n:
   assert encode(q[:9]+[q[19]])==encode(hist[j-1][:9]+[hist[j-1][19]])
   assert q[2]==b['obs_sha'] and q[4]==b['tail_sha'] and d==float(b['obs_m'])
   v0=hist[j-2][9]
  assert last is None or last==q[2]
  last=q[18]
  for tick,xy in zip(ticks,q[17],strict=True):
   z,vel,dist,contact,healthy,st,frac,gap=tick
   assert z==len(path)+1
   good=dist<=.15 and sum(Dec(str(y))**2 for y in vel[:2])<=Dec('.0009') and abs(vel[2])<=.05 and not contact and healthy
   run=run+1 if good else 0
   assert st==(z-run+1 if good else None)
   longest=max(longest,run)
   if run>=101 and hold is None:hold=z
   if hit and zero is None and not any(vel):zero=z
   path.append((gap,z,xy))
   if hit:
    turns.append(.005*abs(v0[2]+vel[2])*frac)
    v0=vel
 assert len(path)==e['steps']*10 or e['reason']=='collision'
 assert max(0,longest-1)==e['hold'] and e['goal']==(longest>=101)
 gap,gapt,_=min(path)
 assert gap==e['gap'] and min(path[:t])[0]==float(b['prefix_m'])
 motion=sum(math.dist(x[2],y[2]) for x,y in zip(path[t-1:],path[t:]))
 elapsed=(len(path)-t)*.01
 top=i in frozen['top']
 diff=gap-a['gap']
 post=min(path[t:])[0]
 good_bounds=bool(zero and zero-t<=int(b['base_zero_ticks']) and elapsed<=float(b['base_commit_s']) and motion<=float(b['base_S_m']) and sum(turns)<=float(b['base_yaw_rad']) and post>=float(b['base_gap_left_m']))
 checks=dict(goal_hold=e['goal'] and longest>=101,zone=bool(e['zone']),clean_zone=g=='empty' or e['clean_zone'],no_return=not e['returned'],safe_label=e['reason'] not in ('collision','OOB'),clearance=gap>=.1,global_guard=gap>=frozen['minimum'],top_guard=not top or diff>=0,post_guard=post>=.1 and not e['returned'] and e['reason'] not in ('collision','OOB'))
 r=dict(id=i,key=key,scene=g,epoch=k,top=top,n=n,trigger_tick=t,match_21=n-1,trigger_equal=True,obs_sha=b['obs_sha'],tail_sha=b['tail_sha'],obs_m=b['obs_m'],true_m=b['true_m'],rebound=rising,longest_samples=longest,hold_tick=hold,zero_tick=zero,brake_ticks=None if not zero else zero-t,commit_s=elapsed,late=e['late'],gap_tick=gapt,mean_tick_gap=statistics.mean(x[0] for x in path),prefix_gap=min(path[:t])[0],post_gap=post,post_path=motion,post_yaw=sum(turns),delta_gap=diff,bounds_ok=good_bounds,ticks=len(path),fail='|'.join(k for k,v in checks.items() if not v),**checks)
 for name in ['base_zero_ticks','base_commit_s','base_S_m','base_yaw_rad','base_gap_left_m','base_full_lb_m','delay_S_m','delay_commit_s']:
  r[name]=b[name]
 for label,data in [('B',a),('H',e)]:
  for field in ['steps','reason','goal','hold','zone','pass_tick','advance_tick','returned','clean','clean_zone','path','turn','gap','dmin','seconds','side','spin','far_stop','end_speed','end_d','censored','clip','after_zone_s','return_s','return_mps']:
   r[label+'_'+field]=data.get(field)
 table.append(r)
assert next(Q,None) is next(U,None) is next(B,None) is None
assert sum(r['ticks'] for r in table)==fin['ticks'] and sum(r['H_steps'] for r in table)==fin['counts']['eval']==fin['counts']['attempt']
groups={}
for tag in 'io':
 for level,pre in [('C1','C1_'),('easy','')]:
  keys=[f'v35_{tag}{j}' for j in range(8)]
  def ok(g,field):return {k for k in keys if rows[k,g][field]}
  empty=ok('empty','zone')
  top=ok(pre+'top','clean_zone')
  bottom=ok(pre+'bottom','clean_zone')
  both=top&bottom
  cases=[rows[k,g] for k in keys for g in ('empty',pre+'top',pre+'bottom')]
  unsafe=sum(q['reason'] in ('collision','OOB') for q in cases)
  groups[tag+level]=dict(empty=len(empty),top=len(top),bottom=len(bottom),both=sorted(both),unsafe=unsafe,minimum=min(q['gap'] for q in cases),ok=len(empty)==len(top)==8 and len(both)>=6 and not unsafe)
def total(k):return sum(r[k] for r in table)
ok=all(v['ok'] for v in groups.values()) and not any(r['fail'] for r in table)
with (F/'pairs.csv').open('x') as f:
 w=csv.DictWriter(f,list(table[0]))
 w.writeheader()
 w.writerows(table)
summary=dict(verdict='SUPPORTED_IN_THIS_SAMPLE' if ok else 'NOT_SUPPORTED_IN_THIS_SAMPLE',fin=fin,groups=groups,
 checks={k:total(k) for k in ['goal_hold','zone','H_clean_zone','H_returned','top','top_guard','global_guard','post_guard','clearance','late','bounds_ok','match_21','trigger_equal','rebound']},
 min_gap=min((r['H_gap'],r['id']) for r in table),reductions={r['id']:r['delta_gap'] for r in table if r['delta_gap']<0},
 stats={k:[min(v),statistics.mean(v),max(v)] for k in ['H_seconds','B_seconds','B_gap','H_gap','B_path','H_path','B_turn','H_turn','longest_samples','post_path','commit_s','post_gap','brake_ticks'] if (v:=[r[k] for r in table if r[k] is not None])},usage=measure())
save(F/'summary.json',summary)
print(encode(summary))
