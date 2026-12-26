import math,itertools,random
def case(key,x,y,deg,seed,h,ev=False):
 def boxes(h):
  a,b=round(x-.10,3),round(x+.10,3)
  return {'top':[a,b,round(y-h,3),3.8],'bottom':[a,b,-3.8,round(y+h,3)]}
 data={'empty':None,**boxes(h)}
 if ev:data.update({'C1_'+k:v for k,v in boxes(-.20).items()})
 else:data['mid']=[-.1,.1,-.12,.12]
 return dict(key=key,x=x,y=y,deg=deg,seed=seed,start=[-.95,y,math.radians(deg)],goal=[.95,y],boxes=data)
groups=['empty','mid','top','bottom']
train={}
rng=random.Random(11)
for g in groups:
 yaw=[]
 for i in range(18):
  angles=list(range(1,11));rng.shuffle(angles)
  for a in angles:
   z=rng.choice([-a,a]);yaw.extend([z,-z])
 train[g]=yaw[:347]
ev=[case('v26_%d'%i,x,y,d,2511,.12,True) for i,(x,y,d) in enumerate(itertools.product([-.020,.020],[-.04,.04],[-5.5,5.5]))]
def build(V):
 import json
 plan=json.loads((V/'config.json').read_text())
 assert train==plan['yaw'] and groups==plan['groups']
 plan.update(heights={'A':-.2,'B':-.28},top_y=.2,validation=ev,criteria=dict(both=6,delta=2,empty=8,top=8,bad=0,coverage={'top':16,'bottom':16,'empty':4}),noise=['t26_%s_%03d',11,'v26_%d',2511,'tick'])
 plan['schema']['caps']=[18432,347,2880,2880,120,36000,72864]
 return plan
