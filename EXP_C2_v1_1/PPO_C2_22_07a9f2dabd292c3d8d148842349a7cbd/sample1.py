"""PPO-C2-22. Hai nhánh lấy mẫu, toàn bộ phép chấm tách khỏi actor."""
import sys,os,math,io,zipfile,resource,shutil,gzip,base64,signal,itertools
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from pins22 import *
from decimal import Decimal as Dec,localcontext
assert __debug__ and Path(__file__)==D/'sample1.py' and Path(sys.executable)==R/'.venv/bin/python'
assert pins()==json.loads((D/'inputs.json').read_text()) and b==(D/'brief.txt').read_text()
assert D.resolve()==D and Z.resolve()==Z and elapsed()<1300
def expired(*args):raise TimeoutError('Hết thời gian dành cho suy luận')
signal.signal(signal.SIGALRM,expired)
signal.alarm(int(1350-elapsed()))
os.sched_setaffinity(0,{min(os.sched_getaffinity(0))})
import numpy as np
def dumps(x):
 return json.dumps(x,ensure_ascii=False,allow_nan=False,separators=(',',':'))
def save(path,obj):
 with path.open('x') as f:f.write(dumps(obj)+'\n')
def digest(x):return hashlib.sha256(x.tobytes()).hexdigest()
def resources():
 free=shutil.disk_usage(D).free//1048576
 mem=int(next(x.split()[1] for x in Path('/proc/meminfo').read_text().splitlines() if x.startswith('MemAvailable:')))//1024
 ru=resource.getrusage(resource.RUSAGE_SELF)
 return dict(elapsed=elapsed(),rssKiB=ru.ru_maxrss,freeMiB=free,availableMiB=mem,cpu=ru.ru_utime+ru.ru_stime)
def budget():
 z=resources()
 assert z['rssKiB']<1400*1024 and z['freeMiB']>=200 and z['availableMiB']>=750 and elapsed()<1320,z
 return z
def finite(*args):
 for x in args:assert np.isfinite(x).all()
groups=dict(empty=None,mid=[-.1,.1,-.12,.12],top=[-.1,.1,-.12,3.8],bottom=[-.1,.1,-3.8,.12])
rho={'A':0.,'B':.95}
degrees=[-9,-7,-3,-1,1,3,7,9]
labels=['clean','zone','clean_zone','goal','collision','stuck','cut500','OOB','horizon']
columns='index obs_sha obs_f32_b64 xi eps mean std raw action target issued pose v measured noise noise_sha reward reason ticks next_sha hold_max'.split()
def streams(i,key):
 # Hai không gian khóa độc lập. Mỗi chỉ số tính từ đầu, không dùng RNG toàn cục.
 return (np.stack([np.random.default_rng([11,22,i,t]).standard_normal(3) for t in range(500)]),
         np.stack([np.random.default_rng([10*(t+1),*key.encode(),11]).normal(0,[.002,.002,.005]) for t in range(500)]))
def plan():
 orig=json.loads((R/'PPO_C2_20_2bb410e3b529a58462765ccf95b7049a/plan.json').read_text())
 assert orig['train'][0]['boxes']==groups
 rows=[]
 for i,(deg,g) in enumerate(itertools.product(degrees,groups)):
  key='c22_%02d'%i
  x,n=streams(i,key)
  rows.append(dict(i=i,key=key,seed=11,deg=deg,scene=g,start=[-.95,0.,math.radians(deg)],goal=[.95,0.],bounds=groups[g],xi=digest(x),noise=digest(n)))
 assert len(rows)==32 and all(len({v[k] for v in rows})==32 for k in ('key','xi','noise'))
 return dict(rows=rows,rho=rho,root=11,xi='PCG64 [11,22,i,t], t=0..499, chuẩn độc lập 3 trục float64',noise='R1 [10*(t+1),*key.encode(),11]',columns=columns,
  ticks='tick,x,y (Decimal dạng chuỗi),yaw rad,f,hit,gap m (Decimal dạng chuỗi). Bắt đầu từ reset hoặc điểm cuối tick trước.',
  obs='81 float32 little-endian, base64. pose cuối bước theo thế giới. v, issued, measured, target theo thân, SI. raw làm tròn float32 trước clip.',
  side='y thế giới nhân -1 top, +1 bottom. Đỉnh kể cả 0 và chuỗi tick liên tục dài nhất >0 hoặc >=0.45 m, cộng f cho tick chạm. mid, empty báo cả hai chiều.',
  sign='vy thân theo bước [-,0,+]. issued cuối bước, clip đếm từng trục. W/L/T theo B so với A, 1 nếu có sự kiện.',
  gate='32 cặp, B clean top và bottom đều >=1, tổng clean B vật > A, zone B empty >=7 và >= A-1',
  policy=orig['ppo']['policy_kwargs'],room=4.,radius=.23,limit=[64,32000,500],labels=labels)
def sample(mu,sd,xi,prev,r):
 e=xi.copy()
 if prev is not None:e[1]=r*prev+math.sqrt(1-r*r)*xi[1]
 raw=(mu+sd*e).astype(np.float32)
 a=np.clip(raw,-1.,1.)
 finite(mu,sd,xi,e,raw,a)
 assert a.shape==(3,) and a.dtype==np.float32 and (sd>0).all() and (abs(a)<=1).all()
 return e,raw,a
def count(n,cap):
 assert 0<=n<cap
 return n+1
def end(reason,n):
 assert 1<=n<=500 and reason in (None,'goal','collision','stuck','OOB','horizon')
 return reason or ('cut500' if n==500 else None)
def flags(m,reason):
 return dict(clean=m['clean'],zone=m['zone'] is not None,clean_zone=m['clean_zone'],goal=m['goal'],
             **{k:reason==k for k in labels[4:]})
def result(top,bottom,ca,cb,za,zb):
 if top and bottom and cb>ca and zb>=7 and zb>=za-1:return 'ỦNG HỘ'
 if bool(top)!=bool(bottom):return 'MỘT PHÍA, CHƯA ĐẠT'
 return 'KHÔNG ỦNG HỘ'
def record(*values):
 assert len(values)==len(columns)
 return dumps(values)+'\n'
def fixture():
 u=np.zeros(3)
 v=np.ones(3)
 x=np.array([-2.,.5,3.])
 a=sample(u,v,x,None,0.)
 c=sample(u,v,x,None,.95)
 assert all(np.array_equal(i,j) for i,j in zip(a,c)) and a[2].tolist()==[-1.,.5,1.]
 assert np.array_equal(sample(u,v,x,2.,0.)[0],x)
 assert np.allclose(sample(u,v,x,2.,.95)[0],[-2.,1.9+math.sqrt(.0975)*.5,3.],atol=1e-15,rtol=0)
 for k in (64,500,32000):
  assert count(k-1,k)==k
  try:count(k,k)
  except AssertionError:pass
  else:raise ValueError('vượt trần')
 assert end(None,499) is None and end(None,500)=='cut500' and end('collision',500)=='collision'
 assert end('stuck',101)=='stuck' and end('horizon',500)=='horizon'
 assert list(flags(dict(clean=False,zone=2,clean_zone=False,goal=False),'cut500').values())==[False,True,False,False,False,False,True,False,False]
 assert result(1,1,1,2,8,7)=='ỦNG HỘ' and result(1,0,0,1,7,8).startswith('MỘT') and result(1,1,2,2,7,7)=='KHÔNG ỦNG HỘ'
 assert len(set(columns))==len(json.loads(record(*range(21))))==21
 data=plan()
 for row in reversed(data['rows']):
  x,n=streams(row['i'],row['key'])
  assert digest(x)==row['xi'] and digest(n)==row['noise']
 save(D/'plan1.json',data)
 assert set(resources()).isdisjoint({'affinity','threads','weights','F','grad','training','lock','adam','counts','i','arm','scene','epoch','seed','key','pose','goal','bounds','obs','scan','rays','zero','rec','first','shared','xi','noise','log_std','std','torch','numpy','sb3'})
 print('Đạt fixture số học, khóa cặp, nhãn, trần và schema',budget())
def gapcheck(u,v,bounds):
 x,y=map(float,u)
 X,Y=map(float,v)
 z=3.77-max(abs(x),abs(X),abs(y),abs(Y))
 if bounds is None:return z
 a,c,d,e=bounds
 def distance(h,k):return math.hypot(max(a-h,0,h-c),max(d-k,0,k-e))
 m=min(distance(x,y),distance(X,Y))
 i,j=X-x,Y-y
 length=i*i+j*j
 if length:
  for h,k in itertools.product([a,c],[d,e]):
   t=((h-x)*i+(k-y)*j)/length
   if 0<t<1:m=min(m,math.hypot(x+i*t-h,y+j*t-k))
 return min(z,m-.23)
def ticklog(old,s,ticks,rows,target,bounds):
 assert 1<=len(ticks)<=10 and (s.contact or len(ticks)==10)
 log=[]
 yaw=old.p[2]
 vel=old.v
 with localcontext(prec=160):
  for j,row in enumerate(ticks):
   t,u,v,f,hit,gap=row
   assert t==len(rows)+1 and (u==rows[-1][2] if rows else tuple(map(float,u))==old.p[:2])
   assert 0<=f<=1 and hit==(s.contact and j==len(ticks)-1) and (gap==0 if hit else gap>0 and f==1)
   assert abs(gapcheck(u,v,bounds)-float(gap))<2e-12
   # Tính lại giới hạn để xác nhận issued và góc, không cấp lệnh thứ hai.
   prev=tuple(Dec(str(q)) for q in vel)
   new=tuple(min(q+h,max(q-h,Dec(str(z)))) for q,h,z in zip(prev,(Dec('.005'),Dec('.005'),Dec('.01')),target))
   vel=tuple(map(float,new))
   w=float((prev[2]+new[2])/2)
   nxt=yaw+w*.01
   yaw=yaw+(nxt-yaw)*f if hit else nxt
   log.append([t,str(v[0]),str(v[1]),yaw,f,hit,str(gap)])
   rows.append(row)
 assert (*map(float,ticks[-1][2]),yaw)==s.p and vel==s.issued and s.v==(p.ZERO if s.contact else vel)
 return log
def side(rows,d):
 peak=run=best=far=longest=0.
 for _,_,(_,y),f,_,_ in rows:
  v=y*d
  peak=max(peak,float(v))
  run=run+f if v>0 else 0.
  far=far+f if v>=Dec('.45') else 0.
  best=max(best,run)
  longest=max(longest,far)
 return [peak,.01*best,.01*longest]
def event(kind,**kw):
 events.write(dumps(dict(kind=kind,**kw,**resources()))+'\n')
def fingerprint(state):
 h=hashlib.sha256()
 for k,v in state.items():
  assert v.device.type=='cpu' and th.isfinite(v).all()
  h.update(k.encode()+v.detach().numpy().tobytes())
 return h.hexdigest()
def unchanged():
 assert not pol.training and not th.is_grad_enabled() and not pol.optimizer.state
 assert all(not x.requires_grad and x.grad is None for x in pol.parameters())
 assert fingerprint(pol.state_dict())==initial
def dist(obs):
 assert not pol.training and not th.is_grad_enabled()
 normal=pol.get_distribution(th.from_numpy(obs[None])).distribution
 assert type(normal)==th.distributions.Normal and normal.mean.shape==(1,3)
 mu,sd=normal.mean[0].numpy(),normal.stddev[0].numpy()
 assert np.array_equal(sd,std)
 return mu,sd
def validate(env,row,box,epoch,obs):
 s=env.state
 assert env.goal==tuple(row['goal']) and env.case==row['key'] and env.box==box and env.noise_seed==11
 assert s.epoch==epoch and env.observation_space.contains(obs) and obs.dtype==np.float32
 finite(obs,s.p,s.estimate,s.measured,s.issued,s.v,s.distance)
 assert (obs[:72]>=.1/8).all() and np.array_equal(obs[72:],np.r_[p.reference(s.estimate,env.goal),s.measured/p.V,s.issued/p.V].astype('f'))
def episode(env,row,arm,x,n,ref):
 i,g,key,bounds=[row[k] for k in ('i','scene','key','bounds')]
 box=geometry.Box(*bounds) if bounds else None
 rows=[]
 prev=None
 signs={k:[0,0,0] for k in ('mean','xi','eps','target','issued','clip')}
 clips=np.zeros(3,dtype=int)
 clipany=0
 budget()
 unchanged()
 epoch=counts['resets']=count(counts['resets'],64)
 event('attempt',i=i,arm=arm,counts=counts)
 obs,info=env.reset(seed=11,options={'case':key,'box':box})
 s=env.state
 validate(env,row,box,epoch,obs)
 assert s.p==tuple(row['start'])==s.estimate and not env.last_ticks and s.tick==0 and info=={'tick':0}
 assert not s.done and not s.contact and s.v==s.issued==s.measured==p.ZERO and s.residual==(0,0)
 rays=p.rays(s.p,box)
 assert np.array_equal(obs[:72],p.sectors(p.ANGLES,rays,(.1,8.))[0].astype('f'))
 if box:assert not np.array_equal(obs[:72],p.sectors(p.ANGLES,p.rays(s.p),(.1,8.))[0].astype('f'))
 if arm=='B':assert digest(obs)==ref['obs']
 else:ref['obs']=digest(obs)
 event('reset',i=i,arm=arm,key=env.case,epoch=epoch,seed=env.noise_seed,pose=s.p,goal=env.goal,bounds=list(itertools.chain(*env.box.axes)) if env.box else None,obs=digest(obs),scan=digest(obs[:72]),rays=digest(rays),zero=s.issued)
 with gzip.open(Z/f'{i:02d}{arm}.jsonl.gz','xt',compresslevel=3) as log:
  for t in range(500):
   budget()
   old=env.state
   assert old.tick==10*t and not old.done and old.epoch==epoch
   step=count(t,500)
   counts['steps']=count(counts['steps'],32000)
   counts['actor']+=1
   mu,sd=dist(obs)
   e,raw,a=sample(mu,sd,x[t],prev,rho[arm])
   prev=e[1]
   target=a*np.array([.25,.20,.80])
   assert env.action_space.contains(a)
   if t==0:
    first=[digest(z) for z in (obs,mu,sd,e,raw,a)]
    if arm=='A':ref['first']=first
    else:assert first==ref['first']
   if arm=='A':ref['shared'].append((digest(x[t]),digest(n[t])))
   elif t<len(ref['shared']):assert ref['shared'][t]==(digest(x[t]),digest(n[t]))
   assert elapsed()<1320
   nxt,reward,term,trunc,info=env.step(a)
   s=env.state
   validate(env,row,box,epoch,nxt)
   reason=info['reason']
   assert s.tick==info['tick']==step*10 and term==(reason in ('goal','collision','stuck','OOB')) and trunc==(reason=='horizon')
   assert s.done==(term or trunc) and s.contact==(reason=='collision')
   assert np.array_equal(np.clip(s.v+n[t],-p.V,p.V),s.measured)
   ticks=ticklog(old,s,env.last_ticks,rows,target,bounds)
   clipped=raw!=a
   clips+=clipped
   clipany+=int(clipped.any())
   for k,z in zip(signs,(mu,x[t],e,target,s.issued,raw-a)):signs[k][int(np.sign(z[1]))+1]+=1
   log.write(record(t,digest(obs),base64.b64encode(obs.tobytes()).decode(),x[t].tolist(),e.tolist(),mu.tolist(),sd.tolist(),raw.tolist(),a.tolist(),target.tolist(),s.issued,s.p,s.v,s.measured,n[t].tolist(),digest(n[t]),reward,reason,ticks,digest(nxt),s.diag.longest))
   obs=nxt
   stop=end(reason,step)
   if stop:break
 assert (stop=='cut500')==(not s.done) and step<=500
 m=metrics.classify(rows,env.goal,stop,bounds)
 assert m['goal']==(s.diag.longest>=100 and not s.contact)
 sides={str(k):side(rows,k) for k in [-1,1]}
 correct={'top':'-1','bottom':'1'}.get(g)
 if m['clean'] and correct:assert sides[correct][0]>=.45-1e-12
 unchanged()
 rec=dict(i=i,arm=arm,scene=g,deg=row['deg'],steps=step,ticks=len(rows),stop=stop,reason=reason,labels=flags(m,stop),metrics=m,dmin=s.diag.minimum,hold=s.diag.longest,world=sides,correct=sides.get(correct),body=signs,clips=clips.tolist(),clipany=clipany)
 event('episode',rec=rec,counts=counts)
 return rec
def summarize(records):
 assert len(records)==counts['resets']==64 and counts['steps']==counts['actor']==sum(z['steps'] for z in records)
 assert [(v['i'],v['arm']) for v in records]==list(itertools.product(range(32),rho))
 totals={}
 pairs=[]
 for a,c in zip(records[::2],records[1::2]):
  pairs.append(dict(i=a['i'],scene=a['scene'],deg=a['deg'],**{k:'LTW'[1+int(c['labels'][k])-int(a['labels'][k])] for k in labels}))
 for arm in rho:
  totals[arm]={}
  for g in [*groups,'objects','all']:
   sub=[v for v in records if v['arm']==arm and (v['scene']==g or g=='all' or (g=='objects' and v['scene']!='empty'))]
   assert len(sub)=={'objects':24,'all':32}.get(g,8)
   totals[arm][g]=dict(n=len(sub),steps=sum(v['steps'] for v in sub),gap=min(v['metrics']['gap'] for v in sub),clips=np.sum([v['clips'] for v in sub],axis=0).tolist(),clipany=sum(v['clipany'] for v in sub),**{k:sum(int(v['labels'][k]) for v in sub) for k in labels})
 a,c=totals.values()
 verdict=result(c['top']['clean'],c['bottom']['clean'],a['objects']['clean'],c['objects']['clean'],a['empty']['zone'],c['empty']['zone'])
 save(Z/'results.json',dict(totals=totals,pairs=pairs,verdict=verdict,records=records))
 print(verdict,dumps(totals),flush=True)
def run():
 global th,p,geometry,metrics,pol,initial,std
 sys.path.insert(0,str(W))
 import torch as th
 th.set_num_threads(1)
 th.set_num_interop_threads(1)
 th.manual_seed(11)
 import stable_baselines3 as sb
 from stable_baselines3.common.policies import ActorCriticPolicy
 import proxy as p,geometry,metrics
 for m in [p,geometry,metrics]:assert Path(m.__file__)==W/(m.__name__+'.py')
 assert sb.__version__=='2.7.0' and th.version.cuda is None and th.get_num_threads()==th.get_num_interop_threads()==1
 assert np.array_equal(p.V,[.25,.20,.80]) and p.BORDER==3.77 and geometry.R==Dec('.23')
 data=json.loads((D/'plan1.json').read_text())
 assert data['rho']==rho and data['columns']==columns and len(data['rows'])==32
 for row in data['rows']:
  assert row['key'] not in p.CASES and row['bounds']==groups[row['scene']]
  p.CASES[row['key']]=[row['start'],row['goal']]
 env=p.Proxy()
 assert sha(F)==json.loads((D/'inputs.json').read_text())[str(F)]
 with zipfile.ZipFile(F) as z:state=th.load(io.BytesIO(z.read('policy.pth')),map_location='cpu',weights_only=True)
 initial=fingerprint(state)
 pol=ActorCriticPolicy(env.observation_space,env.action_space,lambda _:3e-5,activation_fn=th.nn.Tanh,**data['policy'])
 pol.load_state_dict(state,strict=True)
 pol.requires_grad_(False)
 pol.eval()
 assert not pol.squash_output and not pol.use_sde and th.equal(pol.log_std,state['log_std'])
 std=pol.log_std.exp().numpy()
 assert std.shape==(3,)
 with th.inference_mode():
  unchanged()
  event('init',weights=initial,F=sha(F),log_std=pol.log_std.tolist(),std=std.tolist(),torch=th.__version__,numpy=np.__version__,sb3=sb.__version__,affinity=list(os.sched_getaffinity(0)),threads=[th.get_num_threads(),th.get_num_interop_threads()],adam=len(pol.optimizer.state),grad=th.is_grad_enabled(),training=pol.training,lock=sha(D/'lock1.json'))
  records=[]
  for row in data['rows']:
   ref={'shared':[]}
   for arm in rho:
    x,n=streams(row['i'],row['key'])
    assert digest(x)==row['xi'] and digest(n)==row['noise']
    records.append(episode(env,row,arm,x,n,ref))
   overlap=min(v['steps'] for v in records[-2:])
   event('pair',i=row['i'],shared=overlap,xi=digest(x[:overlap]),noise=digest(n[:overlap]),first=ref['first'])
   print(row['i'],counts,resources(),flush=True)
  unchanged()
  assert pins()==json.loads((D/'inputs.json').read_text())
  event('end',weights=fingerprint(pol.state_dict()),F=sha(F),adam=len(pol.optimizer.state),grad=th.is_grad_enabled(),training=pol.training,counts=counts)
  summarize(records)
if __name__=='__main__':
 if sys.argv[1:] == ['fixture']:fixture()
 else:
  assert sys.argv[1:]==['run']
  for a,k in json.loads((D/'lock1.json').read_text()).items():assert sha(Path(a))==k
  counts=dict(resets=0,steps=0,actor=0)
  with (Z/'r1/events.jsonl').open('x',buffering=1) as events:
   try:run()
   finally:event('exit',counts=counts)

