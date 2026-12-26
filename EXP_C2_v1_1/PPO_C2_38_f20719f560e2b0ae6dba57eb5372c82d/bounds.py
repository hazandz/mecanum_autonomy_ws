"""Trích xuất tĩnh R2 và cận đại số đã khóa. Không nhập mã dự án."""
import csv,json,math,os,statistics
from pathlib import Path
D,V,U,F=[Path(os.environ[k]) for k in ('D','D35','S35','D37')]
plan=json.loads((U/'config.json').read_text())
keys={r['key']:r for r in plan['validation']}
schedule=[x for x in plan['schedule'] if x[0]=='B']
ep={r['id']:r for r in json.loads((V/'episodes.json').read_text())}
with (F/'episodes.csv').open() as f:
 cert=[r for r in csv.DictReader(f) if r['arm']=='B']
with (V/'per_key.csv').open() as f:
 pairs={(r['key'],r['scene']):r for r in csv.DictReader(f) if r['policy']=='B'}
assert len(schedule)==len(cert)==len(pairs)==80
events=(v for v in map(json.loads,(V/'events.jsonl').open()) if v['arm']=='eval_B')
logs=map(json.loads,(V/'B_eval.jsonl').open())
start=next(events)
assert start['kind']=='eval_start' and start['sha']=='4fbae103170b37acb1c12f34b173f304b48e1ee9c0a312fed7542bc88ef3b1c6'
result=[];count=0
for epoch,((arm,key,g),r) in enumerate(zip(schedule,cert),1):
 i='_'.join([arm,key,g]);e=ep[i];c=keys[key];box=c['boxes'][g];v=next(events)
 assert i==r['id']==v['id'] and r['status']=='pass' and v['kind']=='reset'
 assert v['epoch']==epoch==int(r['epoch']) and v['seed']==c['seed']==3516
 assert v['bounds']==box and v['pose']==c['start'] and v['goal']==c['goal'] and v['zero']==[0,0,0]
 assert c['noise']==['tick',*key.encode(),3516] and e['verified'] and not e['returned']
 assert e['steps']==int(pairs[key,g]['steps'])==int(r['decisions'])==int(r['verified'])
 n=int(r['n']);t=int(r['tick']);obs=float(r['d_obs_m'])
 assert 1<n<=e['steps']<=300 and t==10*(n-1) and obs<=.10<float(r['min_prior_m'])
 hist=[v['pose'][:2]];prefix=math.inf;link=None
 for j in range(1,e['steps']+1):
  b=next(events);q=next(logs);count+=1
  assert b['kind']=='inference' and b['id']==q[0]==i and b['n']==j
  assert len(q)==21 and q[1]==10*j and q[2]==q[3] and (link is None or link==q[2])
  assert q[14]==len(q[17])==10 and q[15]==1 and q[17][-1]==q[10][:2]
  assert q[16]==('stuck' if j==e['steps'] else None)
  link=q[18]
  if j<n:
   prefix=min(prefix,q[13]);hist.append(q[10][:2]);prev=q
  elif j==n:
   assert q[4]==r['tail_sha'] and prev[1]==t and prev[18]==q[2]
   target=q[8];obs_hash=q[2]
 ev=next(events)
 assert ev['kind']=='episode' and ev['id']==i and e['reason']==ev['reason']=='stuck'
 issued,pose,measured=prev[9:12];x,y,yaw=pose
 assert all(len(a)==3 and all(map(math.isfinite,a)) for a in (issued,pose,measured,target))
 true=math.dist(hist[-1],c['goal']);margin=.15-true;lead=(e['steps']*10-t)/100
 assert true==float(r['d_true_m']) and margin==float(r['margin_m'])>0 and lead==float(r['lead_s'])
 gap=3.77-max(abs(x),abs(y));rear=None
 if box:
  l,h,b,a=box;rear=x-h-.23
  gap=min(gap,math.hypot(max(0,l-x,x-h),max(0,b-y,y-a))-.23)
  assert e['pass_tick']<=e['advance_tick']<t and e['clean_zone']
 z=dict(id=i,epoch=epoch,n=n,tick=t,tail_sha=r['tail_sha'],obs_sha=obs_hash,obs_m=obs,true_m=true,margin_m=margin,
        x=x,y=y,yaw=yaw,gap_m=gap,rear_m=rear,prefix_m=prefix,historical_m=e['gap'],lead_s=lead,cut_s=(3000-t)/100)
 for label,values in [('issued',issued),('measured',measured),('ppo_target',target)]:
  z.update({label+'_'+k:v for k,v in zip(['vx','vy','wz'],values)})
 for tag,L in [('base_',0),('delay_',.1)]:
  u=list(map(abs,issued));acc=(.5,.5,1.);caps=(.25,.20,.80);eps=1e-12
  U=[min(cap,v+a*L)+eps for cap,v,a in zip(caps,u,acc)]
  T=round(L*100)+max(math.ceil(w/(a*.01)) for w,a in zip(U,acc))
  H=(T+100+9)//10
  bound=[(v+eps)*L+a*L**2/2+w*w/(2*a)+a*.01**2/8 for v,w,a in zip(u,U,acc)]
  S=sum(bound[:2])+1e-9
  assert len(hist)>=101 and H<100
  witness=math.dist(hist[-101+H],hist[-1])
  vals=dict(S_m=S,yaw_rad=bound[2]+1e-9,zero_ticks=T,commit_s=H/10,ratio=S/margin,
            residual_m=margin-S,gap_left_m=gap-S,full_lb_m=min(prefix-1e-9,gap-S),
            rear_left_m=None if rear is None else rear-S,history_slack_s=lead-H/10,
            cut_slack_s=z['cut_s']-H/10,stuck_witness_m=witness)
  z.update({tag+k:v for k,v in vals.items()})
 result.append(z)
assert count==18016 and next(logs,None) is None and next(events)['kind']=='eval_end' and next(events,None) is None
stats={}
for k in result[0]:
 if k in ['id','tail_sha','obs_sha']:continue
 vals=[(r[k],r['id']) for r in result if r[k] is not None]
 stats[k]=dict(n=len(vals),low=min(vals),high=max(vals),median=statistics.median(t[0] for t in vals))
for tag in ('base_','delay_'):
 for k,threshold in [('residual_m',0),('gap_left_m',.1),('full_lb_m',.1),('rear_left_m',0),('history_slack_s',0),('cut_slack_s',0),('stuck_witness_m',.100000001)]:
  stats[tag+k]['above']=sum(r[tag+k] is not None and r[tag+k]>threshold for r in result)
with (D/'bounds.csv').open('x') as f:
 w=csv.DictWriter(f,fieldnames=list(result[0]));w.writeheader();w.writerows(result)
with (D/'summary.json').open('x') as f:json.dump(dict(actions=count,episodes=len(result),stats=stats),f,indent=1)
for k,v in stats.items():
 if k.startswith(('base','delay','margin','gap','prefix','historical')):print(k,v)

