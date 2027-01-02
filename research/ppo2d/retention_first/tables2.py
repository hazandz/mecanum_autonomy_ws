"""Tính các chênh lệch ứng viên trừ tailFK và giữ nguyên mọi thất bại."""
import sys
sys.path.insert(0,'.')
from compare_next import *
import json,zlib
def save(name,rows):
 with open(name+'.csv','x') as f:
  w=csv.DictWriter(f,fieldnames=rows[0]);w.writeheader();w.writerows(rows)
def diag(split,name,r):
 obs,ticks,post=json.loads(zlib.decompress((P('out')/(split+'-'+name)/(str(r['id'])+'.zlib')).read_bytes()))
 c=read(P(split+'.lock'))[r['id']]
 near=[np.linalg.norm(v[:2]) for _,p,v,*_ in ticks if math.dist(p[:2],c['goal'])<=.05]
 return dict(panel=split,candidate=name,id=r['id'],seed=r['seed'],kind=r['kind'],gyro=r['noise'],reason=r['reason'],t5=r['t5'],hold=r['stop'],full=r['full'],collision=r['collision'],sec=r['sec'],clear=r['clear'],error=r['error'],lost=r['lost'],overshoot=r['overshoot'],drift=r['drift'],post_max_v=r['post_v'],post_max_w=r['post_w'],path=r['path'],jerk=r['jerk_rms'],sat=sum(max(map(abs,a))>=1 for o,a in obs),near_ticks=len(near),near_mean=np.mean(near) if near else None,near_peak=max(near,default=None))
metrics=[];pairs=[];ds=[];cost=[]
for split in ('dev','holdout'):
 q=summary(split)
 for n,rows in q.items():
  ds.extend(diag(split,n,r) for r in rows)
  wall=sum(x['wall'] for x in rows);steps=sum(x['steps']+x['post'] for x in rows)
  cost.append(dict(panel=split,candidate=n,n=len(rows),steps=sum(x['steps'] for x in rows),post=sum(x['post'] for x in rows),wall=wall,cpu=sum(x['cpu'] for x in rows),hz_with_post=steps/wall))
  for key,f in {'all':lambda x:True,'dynamic':lambda x:x['feasible']==None,'gyro':lambda x:x['noise']==1,'static_all':lambda x:x['feasible']!=None,'nominal':lambda x:not x['noise'],**{k:lambda x,k=k:x['kind']==k for k in set(x['kind'] for x in rows)}}.items():
   a,b=[list(filter(f,v)) for v in (q['tailFK'],rows)]
   m=dict(panel=split,candidate=n,stratum=key)
   metrics.append(dict(**m,**stats(b)))
   if n=='tailFK':continue
   d=compare(a,b)
   for k in ['clear','jerk_rms','acc_rms','lost','collision','full','t5','stop']:
    v=np.array([float(y[k])-float(x[k]) for x,y in zip(a,b)])
    rng=np.random.default_rng(270102)
    lo,hi=np.percentile(rng.choice(v,(5000,len(v))).mean(axis=1),[2.5,97.5])
    for tag,z in zip(('mean','lo','hi'),[v.mean(),lo,hi]):d[k+'_all_'+tag]=z
   pairs.append(dict(**m,baseline='tailFK',**d))
save('metrics',metrics);save('paired_eval',pairs);save('diagnostics',ds);save('failures',[r for r in ds if not r['full']]);save('eval_cost',cost)
