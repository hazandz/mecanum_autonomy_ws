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
ev=[case('v24_%d'%i,x,y,d,2411,.12,True) for i,(x,y,d) in enumerate(itertools.product([-.025,.025],[-.05,.05],[-6.5,6.5]))]
cfg=json.loads((A/'ref/plan.json').read_text())['ppo']
cfg['n_steps']=256
plan=dict(ppo=cfg,groups=groups,yaw=train,heights={'D':.12,'E':-.2},validation=ev,order=['empty','C1_top','C1_bottom','top','bottom'],criteria=dict(both=6,delta=2,empty=7,loss=1,bad=0),schema=dict(steps='id tick obs_sha input_sha tail_sha mean raw clipped target issued pose measured parts min_gap ticks fraction reason tick_xy next_sha std longest',gae='cycle stream_index time_index start adjusted_reward value log_prob advantage return done',caps=[8192,347,1280,1280,120,36000,52384]),forecast=dict(train_step=2150,eval_step=1900,episode=1800,rollout=2500,batch=650,model=524288,workspace=6*M,flush_freeze=6*M))
