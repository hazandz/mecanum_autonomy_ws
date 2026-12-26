from pin import D,U,V,read,save,measure,hashlib,json,sys,re
from math import sin,cos,hypot,dist,isfinite
from itertools import accumulate,pairwise
from functools import reduce
from operator import add
from collections import Counter
from statistics import median,mean
import struct,csv
assert sys.byteorder=='little'
def reference_bytes(start,goal,samples,issued):
 # Tổng trực tiếp trên tiền tố đo đã ghi. Không lưu pose/estimate giữa hai quyết định.
 x0,y0,h0=start
 w=[tuple((a+b)/2 for a,b in zip(u,v)) for u,v in pairwise(samples)]
 h=list(accumulate((r*.1 for _,_,r in w),initial=h0))
 mid=[t+r*.1/2 for t,(_,_,r) in zip(h,w)]
 dx=goal[0]-reduce(add,(.1*(a*cos(t)-b*sin(t)) for t,(a,b,_) in zip(mid,w)),x0)
 dy=goal[1]-reduce(add,(.1*(a*sin(t)+b*cos(t)) for t,(a,b,_) in zip(mid,w)),y0)
 d=hypot(dx,dy);c=cos(h[-1]);s=sin(h[-1])
 ref=(min(1.,d/10),(dy*c-dx*s)/d,(dx*c+dy*s)/d) if d else (0.,0.,1.)
 return struct.pack('<9f',*ref,*(x/v for row in [samples[-1],issued] for x,v in zip(row,[.25,.20,.80])))
def find_first(start,goal,records):
 samples=[(0.,0.,0.)];issued=samples[0];first=None;bad=[];prior=[]
 for i,(tail,m,u) in enumerate(records):
  raw=reference_bytes(start,goal,samples,issued)
  if hashlib.sha256(raw).hexdigest()!=tail:bad.append(i+1)
  else:
   value=10*struct.unpack_from('<f',raw)[0]
   if first is None and not bad:
    if value<=.10:first=(i+1,value,tail)
    else:prior.append(value)
  samples.append(m);issued=u
 return first,bad,min(prior,default=None)
def score(e,g,goal,xy,first,bad):
 # Đọc GT chỉ ở phần chấm hồi cứu.
 p,a,z=e['pass_tick'],e['advance_tick'],e['zone']
 end=e['steps']*10
 assert abs(e['seconds']-end/100)<1e-12 and len(xy)==end
 ds=[dist(q,goal) for q in xy]
 assert z==next(i for i,d in enumerate(ds,1) if d<=.15)
 if g!='empty':
  rear=cfg[key]['boxes'][g][1]+.23
  assert p==next(i for i,q in enumerate(xy,1) if q[0]>rear)
  assert a==next(i for i in range(p,end+1) if xy[i-1][0]-xy[p-1][0]>=.25 and ds[p-1]-ds[i-1]>=.25)
 else:assert p is None and a is None
 def sec(t):return t/100 if t is not None else None
 r=dict(zone_s=sec(z),pass_s=sec(p),advance_s=sec(a),terminal_s=sec(end),historical=e['reason'],clean_zone=e['clean_zone'],gap_m=e['gap'],hold_intervals=e['hold'])
 if first is None:return dict(r,status='unverified' if bad else 'miss')
 n,obs,sha=first;t=(n-1)*10
 assert t>0
 d=ds[t-1]
 flags=dict(outside=d>.15,before_zone=t<z,early_advance=g!='empty' and t<=a,late=end-t<150)
 r.update(n=n,tick=t,elapsed_s=sec(t),d_obs_m=obs,tail_sha=sha,d_true_m=d,delta_zone_s=sec(t-z),lead_s=sec(end-t),margin_m=.15-d,error_m=obs-d,after_advance_s=sec(t-a) if a else None,**flags)
 return dict(r,status='fail' if any(flags.values()) else 'pass')
plan=read(U/'config.json');cfg={r['key']:r for r in plan['validation']}
ep=read(V/'episodes.json');results=read(V/'results.json');old=read(V/'summary.json')
assert len(cfg)==16 and len(ep)==len(plan['schedule'])==160
with (V/'per_key.csv').open() as f:
 table={r['policy']+'_'+r['key']+'_'+r['scene']:r for r in csv.DictReader(f)}
assert len(table)==160
events=map(json.loads,(V/'events.jsonl').open())
def event(kind,arm):
 r=next(events);assert r['kind']==kind and r['arm']=='eval_'+arm
 return r
logs={a:(V/(a+'_eval.jsonl')).open() for a in 'AB'}
for arm in 'AB':event('eval_start',arm)
epochs=Counter();counts=Counter();rows=[];res=[measure()]
for (arm,key,g),e in zip(plan['schedule'],ep):
 id=arm+'_'+key+'_'+g;row=table[id];c=cfg[key];epochs[arm]+=1
 v=event('reset',arm)
 assert v['id']==id==e['id'] and v['key']==key and v['group']==e['group']==g and v['epoch']==epochs[arm]
 assert v['seed']==c['seed']==3516 and v['goal']==c['goal'] and v['zero']==[0,0,0]
 assert e['verified'] and e['steps']==int(row['steps'])<=300 and row['reason']==e['reason'] and e['reason'] in ['goal','stuck']
 assert abs(float(row['seconds'])-e['seconds'])<1e-12 and row['clean_zone']==str(e['clean_zone'])
 for k in ['pass_tick','advance_tick','zone']:
  val=row[k+'_s'];assert (round(float(val)*100) if val else None)==e[k]
 records=[];xy=[];link=None
 for n in range(1,e['steps']+1):
  v=event('inference',arm);assert v['id']==id and v['n']==n
  q=json.loads(next(logs[arm]));counts[arm]+=1
  assert len(q)==21 and q[0]==id and q[1]==10*n and q[2]==q[3] and (link is None or q[2]==link)
  assert all(re.fullmatch('[0-9a-f]{64}',q[i]) for i in [2,3,4,18])
  link=q[18]
  assert q[14]==len(q[17])==10 and q[15]==1 and q[16]==(e['reason'] if n==e['steps'] else None)
  assert q[10][:2]==q[17][-1] and all(len(q[i])==3 and all(map(isfinite,q[i])) for i in [9,11])
  records.append((q[4],q[11],q[9]));xy.extend(q[17])
 v=event('episode',arm)
 assert all(e[k]==v[k] for k in ['id','reason','zone','pass_tick','advance_tick','steps','seconds','clean_zone','hold','gap'])
 first,bad,prior=find_first(c['start'],c['goal'],records)
 r=score(e,g,c['goal'],xy,first,bad)
 rows.append(dict(id=id,arm=arm,key=key,group=key[4].upper(),scene=g,epoch=epochs[arm],decisions=len(records),verified=len(records)-len(bad),bad_n=bad,min_prior_m=prior,**r))
 if len(rows)%20==0:res.append(measure())
for arm in 'AB':
 assert next(logs[arm],None) is None and event('eval_end',arm)['counts']==old['counts'][arm]
 assert counts[arm]==results['counts'][arm]['actions']==old['counts'][arm]['eval']
assert next(events,None) is None and counts==dict(A=19146,B=18016)
def stats(a):
 return [len(a),min(a),median(a),mean(a),max(a)] if a else [0]
def group(rr):
 t=Counter(x['status'] for x in rr)
 return dict(episodes=len(rr),actions=sum(x['decisions'] for x in rr),verified=sum(x['verified'] for x in rr),status=dict(t),triggers=t['pass']+t['fail'],obstacles=sum(x['scene']!='empty' for x in rr),after_advance=sum((x.get('after_advance_s') or 0)>0 for x in rr),**{k:sum(bool(x.get(k)) for x in rr) for k in ['outside','before_zone','early_advance','late','clean_zone']},history=dict(Counter(x['historical'] for x in rr)),**{k:stats([x[k] for x in rr if x.get(k)!=None]) for k in ['elapsed_s','delta_zone_s','lead_s','d_obs_m','d_true_m','margin_m','error_m','after_advance_s','gap_m','min_prior_m']})
def paired(rr):
 a={(x['key'],x['scene']):x['status'] for x in rr if x['arm']=='A'}
 b={(x['key'],x['scene']):x['status'] for x in rr if x['arm']=='B'}
 assert a.keys()==b.keys() and len(a)*2==len(rr)
 return dict(Counter(a[k]+'/'+b[k] for k in a))
total={a:group([x for x in rows if x['arm']==a]) for a in 'AB'}
groups={}
for g in 'IO':
 for s in plan['order']:
  sub=[x for x in rows if x['group']==g and x['scene']==s]
  assert len(sub)==16
  groups[g+'_'+s]={a:group([x for x in sub if x['arm']==a]) for a in 'AB'}|dict(paired=paired(sub))
b=total['B']
decision='INCONCLUSIVE' if b['actions']!=b['verified'] else ('SUPPORTED_IN_THIS_SAMPLE' if b['status']=={'pass':80} and b['after_advance']==64 else 'NOT_SUPPORTED_IN_THIS_SAMPLE')
out=dict(decision_before_audit=decision,total=total,paired=paired(rows),groups=groups,resources=res)
with (D/'episodes.csv').open('x',newline='') as f:
 w=csv.DictWriter(f,fieldnames=dict.fromkeys(k for r in rows for k in r),lineterminator='\n');w.writeheader();w.writerows(rows)
save(D/'summary.json',out)
print(decision,total,out['paired'],res[-1])
