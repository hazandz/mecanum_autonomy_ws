import sys,os,time,json,math,hashlib,zipfile,io,resource,itertools,random,gc
from pathlib import Path
root=Path(__file__).resolve().parent.parent
sys.path[:0]=[str(root),str(root/'round1')]
from pins import *
assert sys.executable==str(py) and root==A
assert verify()==json.loads((A/'pins.json').read_text()) and dbread()==(A/'brief.txt').read_text()
assert sha(Path(os.environ['LOCK']))==os.environ['LOCK_SHA']
for f,h in json.loads(Path(os.environ['LOCK']).read_text()).items():assert sha(Path(f))==h
import numpy as np
import torch as th
th.set_num_threads(1)
th.set_num_interop_threads(1)
import stable_baselines3 as sb
from stable_baselines3.common.vec_env import DummyVecEnv
import proxy as p,geometry,metrics
from geometry import Box,segment
from metrics import classify
for mod in [p,geometry,metrics]:
 assert Path(mod.__file__)==A/'round1'/Path(mod.__file__).name and sha(Path(mod.__file__))==sha(W/Path(mod.__file__).name)
assert Path(sb.__file__).resolve()==R/'.venv/lib/python3.12/site-packages/stable_baselines3/__init__.py'
assert sb.__version__=='2.7.0' and th.version.cuda is None and th.get_num_threads()==th.get_num_interop_threads()==1
plan=json.loads((A/'config.json').read_text())
groups=plan['groups']
forces=['top','bottom','C1_top','C1_bottom']
test=sys.argv[1]=='test'
origin=float(os.environ['ORIGIN'])
arm='fixture'
counts={}
std=None
def budget():
 assert elapsed()<2700 and elapsed()-origin<896
 assert resource.getrusage(resource.RUSAGE_SELF).ru_maxrss<1500*1024
 s=os.statvfs(A)
 assert s.f_bavail*s.f_frsize>1024*M+plan['forecast']['flush_freeze'] and s.f_favail>=10000
def event(kind,**kw):
 if not test:events.write(encode(dict(kind=kind,arm=arm,elapsed=elapsed(),**kw))+'\n')
def reserve(c,k,n):
 budget()
 assert c[k]<n,(k,n)
 if k in ('train','eval','episodes','cases'):assert sum(a.get(k,0) for a in counts.values())<dict(train=51200,eval=24000,episodes=694,cases=80)[k]
 if k in ('adam','attempt'):assert sum(a[k] for a in counts.values())<8000
 c[k]+=1
def guard(c,train,t):
 assert t<(1200 if train else 300)
 assert sum(v['train']+v['eval'] for v in counts.values())<75200
 reserve(c,'train' if train else 'eval',25600 if train else 12000)
arms=plan['arms']
def group(g):return g.rstrip('01')
def scenario(a,g,n):
 assert a in arms
 key='t30_%s_%03d'%(g,n)
 return dict(key=key,x=0.,y=0.,seed=2915,start=[-.95,0.,math.radians(plan['yaw'][g][n])],goal=[.95,0.],boxes={'empty':None,'top':[-.1,.1,.20,3.8],'bottom':[-.1,.1,-3.8,-.20]})

def digest(a):return hashlib.sha256(a.tobytes()).hexdigest()
def finite(*z):
 for x in z:
  assert (bool(th.isfinite(x).all()) if th.is_tensor(x) else np.isfinite(x).all()),'NaN/Inf'
def box(r,g):
 a=r['boxes'][g]
 return Box(*a) if a else None
def register(rows):
 data={r['key']:[r['start'],r['goal']] for r in rows}
 assert len(data)==len(rows) and not data.keys()&p.CASES.keys()
 p.CASES.update(data)
def identity(env,r,g):
 assert env.case==r['key'] and env.noise_seed==r['seed'] and env.goal==tuple(r['goal'])
 assert env.box==box(r,g) and (g=='empty')==(env.box is None)
def sight(pos,b):
 rays=p.rays(pos,b)
 assert np.isfinite(rays).any() and not np.isnan(rays).any()
 a=p.sectors(p.ANGLES,rays,(.1,8.))[0].astype('f')
 assert np.array_equal(a,(np.minimum(rays,8).reshape(72,5).min(1)/8).astype('f'))
 return a
def same(x,y):assert x==y,'lệch cặp'
def tail(s,goal):
 return np.r_[p.reference(s.estimate,goal),s.measured/p.V,s.issued/p.V].astype('f')
def init_counts():return dict(train=0,eval=0,cases=0,attempt=0,adam=0)
def gapcheck(u,v,b):
 # Khoảng cách đoạn đến hình chữ nhật qua hai đầu và hình chiếu của các góc.
 x,y=map(float,u)
 X,Y=map(float,v)
 wall=3.77-max(abs(x),abs(y),abs(X),abs(Y))
 if not b:return wall
 a,c,d,e=b
 def distance(x,y):return math.hypot(max(a-x,0,x-c),max(d-y,0,y-e))
 z=min(distance(x,y),distance(X,Y))
 i,j=X-x,Y-y
 l=i*i+j*j
 if l:
  for h,k in ((a,d),(a,e),(c,d),(c,e)):
   t=((h-x)*i+(k-y)*j)/l
   if 0<t<1:z=min(z,math.hypot(x+i*t-h,y+j*t-k))
 return min(wall,z-.23)
class Episode:
 def __init__(self,env,r,g,idx,train,swap=False):
  budget()
  self.r,self.g,self.id,self.train,self.swap,self.env=r,g,idx,train,swap,env
  self.bounds=r['boxes'][g]
  self.n=0
  self.rows=[]
  self.reason=None
  self.side=0
  self.turn=0.
  self.slow=0
  self.clip=0
  assert not swap
  epoch=1 if env.state is None else env.state.epoch+1
  self.obs,i=env.reset(seed=r['seed'],options=dict(case=r['key'],box=box(r,g)))
  s=env.state
  identity(env,r,g)
  assert s.epoch==epoch and not s.contact and s.residual==(0,0) and len(s.history)==1 and s.diag.path==0 and s.saturation==(0,0,0)
  assert env.observation_space.contains(self.obs)
  assert i=={'tick':0} and s.tick==0 and s.v==s.measured==s.issued==p.ZERO and not s.done and not env.last_ticks
  assert s.p==tuple(r['start'])==s.estimate and np.array_equal(self.obs[72:],tail(s,env.goal))
  assert np.array_equal(self.obs[:72],sight(s.p,env.box))
  if g!='empty':assert not np.array_equal(self.obs[:72],sight(s.p,None))
  self.lo=self.hi=s.p[2]
  self.epoch=s.epoch
  event('reset',id=idx,group=g,epoch=s.epoch,seed=env.noise_seed,key=env.case,pose=s.p,goal=env.goal,bounds=self.bounds,scan=digest(self.obs[:72]),zero=s.issued,swap=swap)
 def x(self):
  assert self.obs.shape==(81,) and self.obs.dtype==np.float32 and self.env.observation_space.contains(self.obs)
  return self.obs.copy()
 def step(self,c,x,mu,raw):
  env=self.env
  identity(env,self.r,self.g)
  old=env.state
  assert old.epoch==self.epoch and old.tick==self.n*10 and not old.done and self.reason is None
  assert raw.dtype==np.float32 and raw.shape==(3,)
  finite(mu,raw)
  assert x.tobytes()==self.obs.tobytes()
  a=np.clip(raw,-1,1)
  target=p.decode(a)
  assert np.array_equal(target,a*[.25,.20,.80])
  self.clip+=int(np.any(a!=raw))
  guard(c,self.train,self.n)
  nxt,reward,term,trunc,info=env.step(a)
  self.n+=1
  s=env.state
  self.reason=info['reason']
  assert info['tick']==s.tick and self.reason in (None,'goal','collision','stuck','OOB','horizon')
  assert s.tick==old.tick+10 and term==(self.reason in ('goal','stuck','OOB','collision')) and trunc==(self.reason=='horizon') and s.done==(term or trunc)
  assert s.contact==(self.reason=='collision') and s.measured==p.measure(self.r['seed'],self.r['key'],s.tick,s.v)[0]
  assert np.array_equal(nxt[72:],tail(s,env.goal)) and env.observation_space.contains(nxt)
  ticks=env.last_ticks
  assert 1<=len(ticks)<=10 and (s.contact or len(ticks)==10)
  for j,row in enumerate(ticks):
   t,u,v,f,h,gap=row
   assert t==len(self.rows)+1 and (u==self.rows[-1][2] if self.rows else tuple(map(float,u))==old.p[:2])
   assert 0<=f<=1 and h==(s.contact and j==len(ticks)-1) and (gap==0 if h else gap>0 and f==1)
   assert abs(gapcheck(u,v,self.bounds)-float(gap))<2e-12
   if not self.side and float(v[0])>self.r['x']:self.side=int(np.sign(float(v[1])-env.goal[1]))
   self.rows.append(row)
  assert tuple(map(float,ticks[-1][2]))==s.p[:2]
  parts=info['parts']
  delta=old.distance-s.distance
  du=(np.array(s.issued)-old.issued)/p.V
  beam=max(0.,float(nxt[:72].min())*8-.23)
  expected=[np.clip(2*delta,-1,1),-.01,-.2*max(0.,(.30-beam)/.30),np.clip(-.05*np.dot(du,du),-1,0),{'collision':-15.,'goal':15.,'stuck':-3.}.get(self.reason,0.)]
  assert list(parts)==['progress','time','clearance','smooth','terminal'] and reward==math.fsum(parts.values())
  assert all(abs(l-r)<(2e-7 if i==2 else 2e-12) for i,(l,r) in enumerate(zip(expected,parts.values())))
  self.turn+=abs(s.p[2]-old.p[2])
  self.lo=min(self.lo,s.p[2])
  self.hi=max(self.hi,s.p[2])
  self.slow=self.slow+1 if not s.contact and s.distance>.15 and math.hypot(*s.issued[:2])<=.03 and abs(s.issued[2])<=.05 else 0
  seq=(digest(x),digest(raw),digest(a),digest(np.array(s.issued)))
  if not test:
   steps.write(encode([self.id,s.tick,digest(self.obs),seq[0],digest(x[72:]),mu.tolist(),raw.tolist(),a.tolist(),target.tolist(),s.issued,s.p,s.measured,list(parts.values()),float(min(z[-1] for z in ticks)),len(ticks),ticks[-1][3],self.reason,[[float(u),float(v)] for _,_,(u,v),*rest in ticks],digest(nxt),std,s.diag.longest])+'\n')
  self.obs=nxt
  return reward,term,trunc,seq
 def close(self,cut=None):
  s=self.env.state
  assert self.n and bool(cut)!=s.done
  reason=cut or self.reason
  stats=classify(self.rows,self.env.goal,reason,self.bounds)
  assert stats['goal']==(s.diag.longest>=100 and not s.contact)
  if stats['clean'] and self.g in forces:assert self.side==(-1 if self.g.endswith('top') else 1)
  rec=dict(id=self.id,group=self.g,verified=True,reason=reason,steps=self.n,side=self.side,clip=self.clip,path=s.diag.path,hold=s.diag.longest,far_stop=self.slow>=11,spin=self.hi-self.lo>=2*math.pi,turn=self.turn,seconds=(len(self.rows)-1+self.rows[-1][3])*.01,dmin=s.diag.minimum,end_d=s.distance,censored=bool(cut or reason=='horizon'),**stats)
  event('episode',**rec)
  return rec
def fingerprint(state):
 h=hashlib.sha256()
 for k,v in state.items():
  finite(v)
  h.update(k.encode()+v.detach().numpy().tobytes())
 return h.hexdigest()
initials={}
def init(env,a):
 assert a in arms
 cfg=json.loads(encode(plan['ppo']))
 cfg['policy_kwargs'].update(activation_fn=th.nn.Tanh,optimizer_class=th.optim.Adam)
 m=sb.PPO('MlpPolicy',env,**cfg)
 assert m.n_envs==5 and m.num_timesteps==m._n_updates==0 and m.get_vec_normalize_env() is None and m.clip_range_vf is None
 pol=m.policy
 fresh=fingerprint(pol.state_dict())
 assert th.equal(pol.log_std,th.full_like(pol.log_std,-.7))
 if a=='E_CONT':
  state=checkpoint(E,'8553f93e077eaebddc5e9e5ec351e16487da16bfc5dcd6fa46060225adf1ae8a')
  pol.load_state_dict(state,strict=True)
  assert fingerprint(pol.state_dict())==fingerprint(state)!=fresh and th.equal(pol.log_std,state['log_std'])
 else:
  state={k:v.detach().clone() for k,v in pol.state_dict().items()}
  assert fingerprint(state)==fresh
 same(initials.setdefault('fresh',fresh),fresh)
 same(initials.setdefault(a,fingerprint(state)),fingerprint(state))
 if a=='FRESH':assert initials['E_CONT']!=initials[a]
 assert pol.log_std.requires_grad
 opt=pol.optimizer
 assert type(opt)==th.optim.Adam and not opt.state and opt.param_groups[0]['lr']==3e-5 and any(v is pol.log_std for v in opt.param_groups[0]['params'])
 event('init',policy=fingerprint(state),fresh=fresh,E=sha(E) if a=="E_CONT" else None,log_std=pol.log_std.tolist(),std=pol.log_std.exp().tolist(),adam_entries=len(opt.state),steps=m.num_timesteps,updates=m._n_updates,threads=[th.get_num_threads(),th.get_num_interop_threads()],affinity=list(os.sched_getaffinity(0)),sb3=sb.__version__,torch=th.__version__,config=plan['ppo'])
 return m,state
def kl_test(diff):
 kl=((diff.exp()-1)-diff).mean().item()
 finite(kl)
 return kl,kl>.03
def gradients(params):
 params=list(params)
 assert all(v.grad is not None for v in params)
 before=th.nn.utils.clip_grad_norm_(params,.5,error_if_nonfinite=True).item()
 after=th.linalg.vector_norm(th.stack([v.grad.norm() for v in params])).item()
 assert after<=.500001
 return before,after
sampling={};perms={}
def sample_check(cycle):
 h=digest(th.get_rng_state().numpy())
 same(sampling.setdefault(cycle,h),h)
 event('sampling',cycle=cycle,rng=h)
def shuffle(cycle,epoch):
 seed=[2913,cycle,epoch]
 np.random.seed(seed)
 return digest(np.random.RandomState(seed).permutation(1280))
def optimize(m,c,cycle):
 pol=m.policy
 pol.set_training_mode(True)
 opt=pol.optimizer
 assert opt.param_groups[0]['lr']==3e-5 and m.target_kl==.02
 for epoch in range(10):
  h=shuffle(cycle,epoch)
  same(perms.setdefault((cycle,epoch),h),h)
  event('permutation',cycle=cycle,epoch=epoch,sha=h)
  for batch,b in enumerate(m.rollout_buffer.get(64)):
   assert epoch<10 and batch<20 and b.actions.shape==(64,3)
   assert c['attempt']<cycle*200
   reserve(c,'attempt',4000)
   v,lp,ent=pol.evaluate_actions(b.observations,b.actions)
   adv=(b.advantages-b.advantages.mean())/(b.advantages.std()+1e-8)
   d=lp-b.old_log_prob
   ratio=d.exp()
   pg=-th.minimum(adv*ratio,adv*ratio.clamp(.8,1.2)).mean()
   vf=th.nn.functional.mse_loss(v.flatten(),b.returns)
   loss=pg+.5*vf-.001*ent.mean()
   finite(v,lp,ent,adv,ratio,loss)
   kl,stop=kl_test(d.detach())
   norm=None
   if not stop:
    opt.zero_grad()
    loss.backward()
    norm=gradients(pol.parameters())
    assert c['adam']<c['attempt']
    reserve(c,'adam',4000)
    opt.step()
    finite(th.nn.utils.parameters_to_vector(pol.parameters()).detach())
    assert int(opt.state[pol.log_std]['step'])==c['adam']
   event('batch',cycle=cycle,epoch=epoch,batch=batch,kl=kl,stop=stop,grad=norm,entropy=ent.mean().item(),loss=loss.item(),clip=((ratio-1).abs()>.2).float().mean().item(),adam=c['adam'],attempt=c['attempt'])
   if stop:break
  m._n_updates+=1
  if stop:break
 for v in opt.state.values():
  finite(*v.values())
  assert int(v['step'])==c['adam']
def bootstrap(r,terminal,trunc,obs,value):
 assert not (terminal and trunc)
 if trunc:return r+.995*value(obs)
 return r
@th.no_grad()
def value(pol,obs):
 out=pol.predict_values(th.from_numpy(obs[None])).item()
 finite(out)
 return out

def audit_gae(b,tails,dones,last,cycle):
 assert b.full and b.rewards.shape==(256,5)
 assert np.array_equal(dones[-1],last) and np.array_equal(dones[:-1],b.episode_starts[1:])
 b.compute_returns_and_advantage(th.tensor(tails,dtype=th.float32),last)
 finite(b.returns,b.advantages,b.rewards,b.values,b.log_probs)
 for j in range(5):
  ga=np.float32(0)
  nxt=np.float32(tails[j])
  for i in reversed(range(256)):
   v=b.values[i,j]
   if dones[i,j]:ga=nxt=np.float32(0)
   delta=b.rewards[i,j]+np.float32(.995)*nxt-v
   ga=delta+np.float32(.995*.95)*ga
   assert b.advantages[i,j]==ga and b.returns[i,j]==v+ga
   nxt=v
   if not test:
    gaefile.write(encode([cycle,j,i,int(b.episode_starts[i,j]),*[float(z[i,j]) for z in (b.rewards,b.values,b.log_probs,b.advantages,b.returns)],int(dones[i,j])])+'\n')
def new_model(a):
 random.seed(2911);np.random.seed(2911);th.manual_seed(2911)
 envs=[p.Proxy() for _ in groups]
 m,state=init(DummyVecEnv([lambda e=e:e for e in envs]),a)
 assert len(set(map(id,envs)))==5 and m.n_steps==256 and m.batch_size==64
 assert type(m.policy.action_dist) is sb.common.distributions.DiagGaussianDistribution
 return envs,m,state
def start_ep(a,env,g,n,c):
 reserve(c,'episodes',347)
 r=scenario(a,g,n)
 return Episode(env,r,group(g),a+'_'+r['key'],True)
def checkpoint(file,h):
 assert sha(file)==h
 with zipfile.ZipFile(file) as z:
  assert z.testzip() is None
  return th.load(io.BytesIO(z.read('policy.pth')),map_location='cpu',weights_only=True)
def train(a):
 global std,steps,gaefile
 c=counts[a]=dict(init_counts(),episodes=0)
 envs,m,state=new_model(a)
 th.manual_seed(2912)
 b=m.rollout_buffer
 pol=m.policy
 eps=[None]*5
 starts=[0]*5
 freq=[0]*5
 records=[]
 steps=(B/(a+'_train.jsonl')).open('x',buffering=1)
 gaefile=(B/(a+'_gae.jsonl')).open('x',buffering=1)
 for cycle in range(1,21):
  sample_check(cycle)
  pol.set_training_mode(False)
  std=pol.log_std.detach().exp().tolist()
  b.reset()
  dones=np.zeros((256,5),bool)
  for i in range(256):
   budget()
   for j,g in enumerate(groups):
    if eps[j] is None:
     eps[j]=start_ep(a,envs[j],g,starts[j],c)
     starts[j]+=1
   x=np.stack([e.x() for e in eps])
   flags=np.array([e.n==0 for e in eps])
   with th.no_grad():
    ob=th.from_numpy(x)
    raw,v,lp=pol(ob)
    dist=pol.get_distribution(ob).distribution
    mu=dist.mean.numpy()
    finite(raw,mu,v,lp,dist.stddev)
   rewards=[]
   for j,e in enumerate(eps):
    assert freq[j]==256*(cycle-1)+i<5120 and e.g==group(groups[j])
    r,term,trunc,_=e.step(c,x[j],mu[j],raw[j].numpy())
    freq[j]+=1
    adj=bootstrap(r,term,trunc,e.obs,lambda o:value(pol,o))
    if trunc:event('horizon',id=e.id,final=digest(e.obs),reward=r,adjusted=adj)
    rewards.append(adj)
    if term or trunc:
     dones[i,j]=True
     records.append(e.close())
     eps[j]=None
   b.add(x,raw.numpy(),np.array(rewards),flags,v,lp)
   m.num_timesteps+=5
  tails=[0. if e is None else value(pol,e.obs) for e in eps]
  audit_gae(b,tails,dones,np.array([e is None for e in eps]),cycle)
  assert m.num_timesteps==c['train']==cycle*1280 and freq==[cycle*256]*5
  if cycle>1:assert np.array_equal(b.episode_starts[0],prior)
  prior=dones[-1].copy()
  event('boundary',cycle=cycle,ids=[e.id if e else None for e in eps],tail=tails,obs=[digest(e.obs) if e else None for e in eps],freq=freq,starts=starts,std=std)
  optimize(m,c,cycle)
  event('cycle',cycle=cycle,counts=c,log_std=pol.log_std.tolist(),std=pol.log_std.exp().tolist(),policy=fingerprint(pol.state_dict()))
  report('train',cycle,1280)
 sample_check(21)
 for e in eps:
  if e:records.append(e.close('collection'))
 assert sum(r['steps'] for r in records)==25600 and len(records)==c['episodes']
 steps.close();gaefile.close()
 assert fingerprint(state)!=fingerprint(pol.state_dict()) and not th.equal(state['log_std'],pol.log_std)
 file=B/(a+'.zip')
 budget()
 capacity(max(usage()),forecast(),disk(A)[0])
 assert not os.path.lexists(file)
 m.save(file)
 file.chmod(0o400)
 h=sha(file)
 assert fingerprint(checkpoint(file,h))==fingerprint(pol.state_dict())
 event('locked',model=h,policy=fingerprint(pol.state_dict()),counts=c)
 pol.zero_grad(set_to_none=True)
 del pol.optimizer
 return h,pol,records
def finish_summary(out):
 keys=[r['key'] for r in plan['validation']]
 q=plan['criteria']
 wins={};levels={};delta={}
 for a in arms:
  s={g:{k for k in keys if out[a,k,g]['zone' if g=='empty' else 'clean_zone']} for g in plan['order']}
  levels[a]={}
  for level,prefix in [('C1','C1_'),('easy','')]:
   t,u=prefix+'top',prefix+'bottom'
   bad=sum(out[a,k,g]['reason'] in ('collision','OOB') for k in keys for g in ('empty',t,u))
   s[level]=s[t]&s[u]
   ok=len(s['empty'])==q['empty'] and len(s[t])==q['top'] and len(s[level])>=q['both'] and bad==q['bad']
   levels[a][level]=dict(empty=len(s['empty']),top=len(s[t]),bottom=len(s[u]),both=len(s[level]),bad=bad,ok=ok)
  wins[a]=s
 for g,x in wins['FRESH'].items():
  y=wins['E_CONT'][g]
  delta[g]=[len(x-y),len(y-x),8-len(x^y)]
 ok=levels['FRESH']['C1']['ok'] and delta['C1'][0]-delta['C1'][1]>=q['delta']
 return dict(wins={a:{g:sorted(v) for g,v in s.items()} for a,s in wins.items()},delta=delta,levels=levels,support=ok)
@th.no_grad()
def evaluate(pol,hashes):
 global std,steps,arm
 assert not hasattr(pol,'optimizer')
 pol.set_training_mode(False)
 pol.requires_grad_(False)
 out={}
 paired={};first={}
 env=p.Proxy()
 for a in arms:
  arm='eval_'+a
  c=counts[arm]=init_counts()
  path=B/(a+'.zip')
  state=checkpoint(path,hashes[a])
  pol.load_state_dict(state,strict=True)
  std=pol.log_std.exp().tolist()
  assert fingerprint(state)==fingerprint(pol.state_dict())
  event('eval_start',policy=fingerprint(state),sha=hashes[a],std=std)
  steps=(B/(a+'_eval.jsonl')).open('x',buffering=1)
  for r in plan['validation']:
   start=c['eval']
   for g in plan['order']:
    assert sha(path)==hashes[a]
    k=r['key']
    assert (a,k,g) not in out and len(out)<80
    reserve(c,'cases',40)
    e=Episode(env,r,g,a+'_'+k+'_'+g,False)
    pair=(r['key'],env.noise_seed,env.state.p,env.goal)
    same(paired.setdefault(k,pair),pair)
    same(first.setdefault((k,g),digest(e.obs)),digest(e.obs))
    while e.n<300:
     budget()
     x=e.x()
     assert not pol.training and not th.is_grad_enabled()
     raw,val,lp=pol(th.from_numpy(x[None]),deterministic=True)
     finite(val,lp)
     mu=raw[0].numpy()
     _,term,trunc,_=e.step(c,x,mu,mu)
     if term or trunc:break
    out[a,k,g]=e.close(None if e.reason else 'cutoff')
   report('eval',r['key'],c['eval']-start)
  steps.close()
  assert fingerprint(state)==fingerprint(pol.state_dict()) and c['cases']==40 and sha(path)==hashes[a]
 assert len(out)==80
 return finish_summary(out)

def fixture():
 from decimal import Decimal as Dec
 def reject(fn):
  try:fn()
  except (ValueError,AssertionError):return
  raise AssertionError('không từ chối')
 ev=plan['validation']
 assert len(ev)==len(set(r['key'] for r in ev))==8
 assert {(r['x'],r['y'],r['deg']) for r in ev}==set(itertools.product([-.018,.018],[-.03,.03],[-7.5,7.5]))
 assert len(set(tuple(r['start']) for r in ev))==4
 assert len({r['key'] for r in ev})==8
 for r in ev:
  x,y=r['x'],r['y']
  assert r['start']==[-.95,y,math.radians(r['deg'])] and r['goal']==[.95,y] and r['seed']==2916
  assert set(r['boxes'])==set(plan['order']) and box(r,'empty') is None
  for g in forces:
   b=box(r,g)
   h=-.2 if g.startswith('C1') else -.28
   assert b.xmin==round(x-.1,3) and b.xmax==round(x+.1,3)
   assert (b.ymin,b.ymax)==((round(y-h,3),3.8) if g.endswith('top') else (-3.8,round(y+h,3)))
 envs,m,state=new_model('E_CONT')
 env2,m2,fresh=new_model('FRESH')
 assert not m2.policy.optimizer.state and not m.policy.optimizer.state
 assert not {id(e) for e in envs}&{id(e) for e in env2}
 assert all(u.data_ptr()!=v.data_ptr() for u,v in zip(m.policy.parameters(),m2.policy.parameters()))
 for field in ['action_net.weight','value_net.weight','log_std']:
  assert not th.equal(state[field],fresh[field])
 assert fingerprint(fresh)==fingerprint(new_model('FRESH')[2])
 def draws():
  th.manual_seed(2912)
  return [digest(th.randn(5,3).numpy()) for _ in range(256)]
 d=draws()
 ph=shuffle(2,0)
 shuffle(1,9)
 assert ph==shuffle(2,0)!=shuffle(2,1) and d==draws() and len(set(d))==256
 assert len(groups)==5 and len(set(groups))==5
 for u,w in [('top0','top1'),('bottom0','bottom1'),('top0','bottom0')]:
  assert plan['yaw'][u]==[-x for x in plan['yaw'][w]]
 for j,stream in enumerate(groups):
  g=group(stream)
  yaw=plan['yaw'][stream]
  assert len(yaw)==347 and max(map(abs,yaw))<=10 and all(x==-y for x,y in zip(yaw[::2],yaw[1::2]))
  for n in range(347):
   d,e=[scenario(a,stream,n) for a in arms]
   assert d==e and d['boxes']==dict(empty=None,top=[-.1,.1,.2,3.8],bottom=[-.1,.1,-3.8,-.2])
   assert d['key'] not in {r['key'] for r in ev}
  r=dict(scenario(arms[0],stream,0),key='fixture'+stream)
  register([r])
  env=envs[j]
  c=init_counts()
  z=np.zeros(3,'f')
  ep=Episode(env,r,g,'fixture',True)
  obs=ep.x()
  reject(lambda:ep.step(c,obs+1,z,z))
  ep.step(c,obs,z,z)
  assert ep.close('collection')['censored']
  ep=Episode(env,r,g,'fixture',True)
  assert np.array_equal(ep.x(),obs)
  reject(lambda:identity(env,r,'top' if g=='empty' else 'empty'))
  assert env.state.epoch==2
  if j==3:bottom=r
 r,g=bottom,'bottom'
 from dataclasses import replace
 env=envs[3]
 env.state=replace(env.state,tick=11990)
 _,_,terminal,trunc,info=env.step(z)
 assert trunc and not terminal and info['reason']=='horizon'
 ep=Episode(env,r,g,'fixture',True)
 assert ep.epoch==3 and ep.env.box==box(r,g)
 env.state=replace(env.state,p=(-.3301,-.4,0.),v=(.25,0.,0.),issued=(.25,0.,0.))
 _,_,terminal,trunc,info=env.step(np.array([1,0,0],'f'))
 assert terminal and not trunc and info['reason']=='collision' and env.last_ticks[-1][-1]==0
 assert Episode(env,r,g,'fixture',True).epoch==4
 assert p.finish(True,False,False,False,12000)==('collision',True,False)
 assert p.finish(False,False,False,False,12000)==('horizon',False,True)
 assert p.finish(False,False,False,True,12000)==('stuck',True,False)
 assert segment((-.5,0),(.5,0),Box(-.1,.1,-.12,.12))[0]==Dec('.17')
 assert bootstrap(1,True,False,7,lambda x:1/0)==1 and bootstrap(1,False,True,7,lambda x:x)==1+.995*7
 reject(lambda:bootstrap(1,True,True,0,None))
 b=m.rollout_buffer
 done=np.zeros((256,5),bool);done[10,1]=done[255,2]=True
 for i in range(256):
  b.add(np.zeros((5,81),'f'),np.zeros((5,3),'f'),np.arange(5)+1,done[i-1] if i else np.ones(5),th.zeros(5),th.zeros(5))
 audit_gae(b,[1.,2.,0.,4.,5.],done,done[-1],0)
 assert b.returns[10,1]==2 and b.returns[-1,2]==3 and len(list(b.get(64)))==20
 b.reset()
 for i in range(256):
  b.add(np.zeros((5,81),'f'),np.zeros((5,3),'f'),np.zeros(5),done[-1] if i==0 else np.zeros(5),th.zeros(5),th.zeros(5))
 assert np.array_equal(b.episode_starts[0],done[-1])
 audit_gae(b,[0.]*5,np.zeros_like(done),np.zeros(5,bool),1)
 assert not b.returns.any()
 assert kl_test(th.tensor([0.]))==(0.,False) and kl_test(th.tensor([.5]))[1]
 for k,n in [('adam',4000),('attempt',4000),('cases',40),('episodes',347)]:
  t={k:n-1};reserve(t,k,n);reject(lambda:reserve(t,k,n))
 reject(lambda:guard(dict(train=25600),True,0))
 reject(lambda:guard(dict(eval=0),False,300))
 fake=[(i,(Dec(prev),Dec(0)),(Dec(x),Dec(0)),1.,False,Dec('.10')) for i,(prev,x) in enumerate(zip(['.33','.34','.61'],['.34','.61','.84']),1)]
 assert classify(fake,(.95,0),'cutoff',[-.1,.1,0,1])['clean_zone']
 assert not classify(fake+[(4,(Dec(".84"),0),(Dec('.3'),0),1.,False,Dec('.10'))],(.95,0),'cutoff',[-.1,.1,0,1])['clean']
 out={(a,r['key'],g):dict(zone=1,clean_zone=a=='FRESH',reason='cutoff') for a in arms for r in ev for g in plan['order']}
 assert finish_summary(out)['support']
 out['FRESH',ev[0]['key'],'empty']['reason']='collision'
 assert not finish_summary(out)['support']
 out['FRESH',ev[0]['key'],'empty']['reason']='cutoff'
 out['FRESH',ev[0]['key'],'C1_top']['clean_zone']=False
 assert not finish_summary(out)['support']
 rays=np.full(360,np.inf)
 rays[0]=8.
 assert np.all(p.sectors(p.ANGLES,rays,(.1,8.))[0]==1.)
 rays[1]=np.nan
 reject(lambda:p.sectors(p.ANGLES,rays,(.1,8.)))
 a0,b0=[scenario(a,'bottom0',0) for a in arms]
 register([a0])
 ea,eb=[Episode(p.Proxy(),u,'bottom',label,True) for u,label in [(a0,'E_CONT'),(b0,'FRESH')]]
 assert ea.env.case==eb.env.case and ea.env.noise_seed==eb.env.noise_seed
 assert ea.env.box==eb.env.box and np.array_equal(ea.x(),eb.x())
 reject(lambda:same('a','b'))
 assert abs(gapcheck((-.2,0.),(.2,0.),b0['boxes']['bottom'])+.03)<1e-12
 assert not classify([(*v[:-1],Dec('.05')) for v in fake],(.95,0),'cutoff',b0['boxes']['bottom'])['clean']
 assert plan['schema']['caps']==[20*256*5,347,20*200,20*200,80,24000,75200]
 assert pre() and max(usage())<10*M
 assert len({p.measure(2915,scenario(arms[0],g,n)['key'],10,p.ZERO)[0] for g in groups for n in range(2)})==10
 for j in range(5):
  rr=dict(scenario(arms[0],groups[j],1),key='autotest'+str(j))
  register([rr])
  z0=Episode(envs[j],rr,group(groups[j]),'fixture',True)
  z1=Episode(env2[j],rr,group(groups[j]),'fixture',True)
  same(digest(z0.x()),digest(z1.x()))
  raw=np.array([-2,1.5,.2],'f')
  for z2 in (z0,z1):z2.step(c,z2.x(),z,raw)
  same(digest(z0.x()),digest(z1.x()))
 reject(lambda:capacity(171*M,0,2000*M))
 reject(lambda:capacity(0,0,1024*M))
 for k,n in [('attempt',8000),('adam',8000),('train',51200),('eval',24000),('episodes',694),('cases',80)]:
  counts['fixture']={k:n}
  reject(lambda:reserve({k:0},k,n))
  counts.clear()
 assert not m.policy.optimizer.state and fingerprint(state)==fingerprint(m.policy.state_dict())
 print('P1 OK',fingerprint(fresh),ph,sb.__version__,fingerprint(state),elapsed())
def capacity(used,remaining,free):
 assert used+remaining+30*M<=200*M and free-remaining-30*M>=1024*M
def forecast():
 tr=sum(c['train'] for c in counts.values())
 cases=sum(c['cases'] for c in counts.values())
 episodes=sum(c.get('episodes',0) for c in counts.values())
 attempts=sum(c['attempt'] for c in counts.values())
 return (51200-tr)*2150+(80-cases)*300*1900+(774-cases-episodes)*1800+(40-tr//1280)*2500+(8000-attempts)*650+(2-len(list(B.glob('*.zip'))))*524288
def report(phase,idx,n):
 global last
 events.flush()
 here=usage()
 free,ino,_=disk(A)
 delta=here[0]-last
 last=here[0]
 remaining=forecast()
 seconds_left=896-(elapsed()-origin)
 tr=sum(c['train'] for c in counts.values())
 cases=sum(c['cases'] for c in counts.values())
 estimate=(51200-tr)*543.6/51200+(80-cases)*271/80
 event('capacity',seconds_left=seconds_left,estimated_remaining_seconds=estimate,phase=phase,index=idx,steps=n,bytes_since=delta,MiB_per_k=delta*1000/M/n,remaining=remaining+30*M,usage=here,free=free,inodes=ino,rss=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,wall=time.time())
 print(arm,idx,n,round(elapsed()-origin,2),round(1000*delta/M/n,3),round(max(here)/M,2),round(remaining/M+30,2),round(free/M,2),flush=True)
 capacity(max(here),remaining,free)
 budget()
def run():
 global arm,events,last,rates
 rates={'train':2150,'eval':1900}
 events=(B/'events.jsonl').open('x',buffering=1)
 last=usage()[0]
 hashes={}
 records={}
 try:
  register([scenario(arms[0],g,n) for g in groups for n in range(347)])
  register(plan['validation'])
  for a in arms:
   arm=a
   hashes[a],pol,records[a]=train(a)
   if a=='E_CONT':del pol
   gc.collect()
   last=usage()[0]
  assert all(sha(B/(a+'.zip'))==hashes[a] for a in arms)
  event('before_eval',hashes=hashes)
  last=usage()[0]
  capacity(max(usage()),forecast(),disk(A)[0])
  result=evaluate(pol,hashes)
  assert verify()==json.loads((A/'pins.json').read_text())
  assert all(sha(B/(a+'.zip'))==hashes[a] for a in arms)
  coverage={a:{g:sum(r['group']==g and r['reason']!='collection' for r in rs) for g in ['top','bottom','empty']} for a,rs in records.items()}
  result['thresholds']=result['support']
  result['coverage_ok']={a:all(v[g]>=lim for g,lim in plan['criteria']['coverage'].items()) for a,v in coverage.items()}
  result['support']=result['thresholds'] and all(result['coverage_ok'].values())
  event('result',decision=result,coverage=coverage,counts=counts,hashes=hashes)
  print(encode([result,coverage,counts]),flush=True)
 finally:
  event('exit_counts',counts=counts,seconds=elapsed()-origin)
  events.close()
 budget()
assert plan['ppo']==dict(json.loads((V/'config.json').read_text())['ppo'],seed=2911)
if test:fixture()
else:run()
