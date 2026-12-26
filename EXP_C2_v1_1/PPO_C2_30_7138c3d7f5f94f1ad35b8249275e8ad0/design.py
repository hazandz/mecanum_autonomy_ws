import math,itertools,random
def case(key,x,y,deg,seed,h,ev=False):
 def boxes(h):
  a,b=round(x-.10,3),round(x+.10,3)
  return {'top':[a,b,round(y-h,3),3.8],'bottom':[a,b,-3.8,round(y+h,3)]}
 data={'empty':None,**boxes(h)}
 if ev:data.update({'C1_'+k:v for k,v in boxes(-.20).items()})
 return dict(key=key,x=x,y=y,deg=deg,seed=seed,start=[-.95,y,math.radians(deg)],goal=[.95,y],boxes=data)
groups=['top0','top1','bottom0','bottom1','empty']
rng=random.Random(2914)
def schedule():
 yaw=[]
 for i in range(18):
  angles=list(range(1,11));rng.shuffle(angles)
  for a in angles:
   z=rng.choice([-a,a]);yaw.extend([z,-z])
 return yaw[:347]
y=schedule()
train={g:([(-1 if g in ('top1','bottom0') else 1)*v for v in y] if g!='empty' else schedule()) for g in groups}
ev=[case('v30_%d'%i,x,y,d,2916,-.28,True) for i,(x,y,d) in enumerate(itertools.product([-.018,.018],[-.03,.03],[-7.5,7.5]))]
def build(V):
 import json
 plan=json.loads((V/'config.json').read_text())
 plan.pop('heights')
 plan['ppo']['seed']=2911
 plan.update(groups=groups,yaw=train,validation=ev,noise=['t30_%s_%03d',2915,'v30_%d',2916,'tick'],seeds=dict(init=2911,sample=2912,perm=2913,yaw=2914,noise=2915,validation=2916),arms=['E_CONT','FRESH'],cycles=20,approach=-.50)
 plan['schema']['caps']=[25600,347,4000,4000,80,24000,75200]
 plan['forecast'].update(workspace=10*1048576,flush_freeze=20*1048576,reserve=10*1048576)
 return plan
