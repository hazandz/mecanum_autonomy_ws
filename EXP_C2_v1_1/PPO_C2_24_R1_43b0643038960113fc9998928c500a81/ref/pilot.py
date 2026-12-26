"""Pilot độc lập. Chỉ trạng thái 81D vào policy."""
import os,sys,json,math,hashlib,zipfile,io,time,resource,warnings,itertools
from pathlib import Path
src=Path(__file__).resolve().parent
sys.path[:0]=[str(src.parent),str(src.parent/'round1')]
from pins import *
OUT=Path(os.environ['OUT'])
origin=elapsed()
if __name__=='__main__':
 assert OUT==B/'run' and verify()==(B/'brief.txt').read_text()
 for fn,h in json.loads((OUT/'inputs.json').read_text()).items():assert sha(Path(fn))==h
import numpy as np
import torch as th
th.set_num_threads(1)
th.set_num_interop_threads(1)
import stable_baselines3 as sb
import proxy as p
from geometry import Box,segment
from metrics import classify
assert Path(p.__file__)==D/'round1/proxy.py' and sb.__version__=='2.7.0' and th.version.cuda is None
plan=json.loads((D/'plan.json').read_text())
groups=plan['groups']
forces=groups[2:]
def encode(o):return json.dumps(o,ensure_ascii=False,separators=(',',':'),allow_nan=False)
def digest(a):return hashlib.sha256(a.tobytes()).hexdigest()
def finite(*z):
 for x in z:
  assert (bool(th.isfinite(x).all()) if th.is_tensor(x) else np.isfinite(x).all()),'NaN/Inf'
def event(kind,**kw):
 if __name__=='__main__':events.write(encode(dict(kind=kind,elapsed=elapsed(),**kw))+'\n')
def budget():
 assert elapsed()<2045 and elapsed()-origin<592
 assert resource.getrusage(resource.RUSAGE_SELF).ru_maxrss<1450*1024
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
def actor_input(obs,pos,swap):
 assert obs.dtype==np.float32 and obs.shape==(81,) and np.isfinite(obs).all() and max(abs(obs))<=1
 x=obs.copy()
 if swap:x[:72]=sight(pos,None)
 assert x[72:].tobytes()==obs[72:].tobytes()
 return x
def same(x,y):assert x==y,'lệch cặp'
def tail(s,goal):
 return np.r_[p.reference(s.estimate,goal),s.measured/p.V,s.issued/p.V].astype('f')
def reserve(c,k,n):
 budget()
 assert c[k]<n,(k,n)
 c[k]+=1
def guard(c,train,t):
 assert t<(1200 if train else 300) and c['train']+c['eval']<68480
 reserve(c,'train' if train else 'eval',20480 if train else 48000)
def gate(records):
 out={}
 for g in forces:
  rows=[r for r in records if r['group']==g and r['reason'] in ('goal','collision','stuck','OOB','horizon') and r['steps']>0 and r['verified']]
  assert len({r['id'] for r in rows})==len(rows)
  out[g]=[sum(int(r['clean']) for r in rows),len(rows)]
 return out,any(k==0 and n>=8 for k,n in out.values())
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
  self.obs,i=env.reset(seed=r['seed'],options=dict(case=r['key'],box=box(r,g)))
  s=env.state
  identity(env,r,g)
  assert i=={'tick':0} and s.tick==0 and s.v==s.measured==s.issued==p.ZERO and not s.done and not env.last_ticks
  assert s.p==tuple(r['start'])==s.estimate and np.array_equal(self.obs[72:],tail(s,env.goal))
  assert np.array_equal(self.obs[:72],sight(s.p,env.box))
  if g!='empty':assert not np.array_equal(self.obs[:72],sight(s.p,None))
  self.lo=self.hi=s.p[2]
  self.epoch=s.epoch
  event('reset',id=idx,group=g,epoch=s.epoch,seed=env.noise_seed,key=env.case,pose=s.p,goal=env.goal,bounds=self.bounds,scan=digest(self.obs[:72]),zero=s.issued,swap=swap)
 def x(self):return actor_input(self.obs,self.env.state.p,self.swap)
 def step(self,c,x,mu,raw):
  env=self.env
  identity(env,self.r,self.g)
  old=env.state
  assert old.epoch==self.epoch and old.tick==self.n*10 and not old.done and self.reason is None
  assert raw.dtype==np.float32 and raw.shape==(3,)
  finite(mu,raw)
  a=np.clip(raw,-1,1)
  target=p.decode(a)
  assert np.array_equal(target,a*[.25,.20,.80])
  self.clip+=int(np.any(a!=raw))
  guard(c,self.train,self.n)
  nxt,reward,term,trunc,info=env.step(a)
  self.n+=1
  s=env.state
  self.reason=info['reason']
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
  if __name__=='__main__':
   steps.write(encode([self.id,s.tick,digest(self.obs),seq[0],digest(x[72:]),mu.tolist(),raw.tolist(),a.tolist(),target.tolist(),s.issued,s.p,s.measured,list(parts.values()),float(min(z[-1] for z in ticks)),len(ticks),ticks[-1][3],self.reason,[[float(u),float(v)] for _,_,(u,v),*rest in ticks]])+'\n')
  self.obs=nxt
  return reward,term,trunc,seq
 def close(self,cut=None):
  s=self.env.state
  assert self.n and bool(cut)!=s.done
  reason=cut or self.reason
  stats=classify(self.rows,self.env.goal,reason,self.bounds)
  assert stats['goal']==(s.diag.longest>=100 and not s.contact)
  if stats['clean'] and self.g in forces:assert self.side==(-1 if self.g=='top' else 1)
  rec=dict(id=self.id,group=self.g,verified=True,reason=reason,steps=self.n,side=self.side,clip=self.clip,path=s.diag.path,hold=s.diag.longest,far_stop=self.slow>=11,spin=self.hi-self.lo>=2*math.pi,turn=self.turn,seconds=(len(self.rows)-1+self.rows[-1][3])*.01,dmin=s.diag.minimum,end_d=s.distance,censored=bool(cut or reason=='horizon'),**stats)
  event('episode',**rec)
  return rec
def fingerprint(state):
 h=hashlib.sha256()
 for k,v in state.items():
  finite(v)
  h.update(k.encode()+v.detach().numpy().tobytes())
 return h.hexdigest()
def init(env):
 assert sha(F)=='4efea91ea66cba4df2dc291e95cb263acd9ed30ab2265053b6f4f8a36a29d4d1'
 with zipfile.ZipFile(F) as z:
  state=th.load(io.BytesIO(z.read('policy.pth')),map_location='cpu',weights_only=True)
 cfg=json.loads(encode(plan['ppo']))
 cfg['policy_kwargs'].update(activation_fn=th.nn.Tanh,optimizer_class=th.optim.Adam)
 m=sb.PPO('MlpPolicy',env,**cfg)
 assert m.n_envs==1 and m.num_timesteps==m._n_updates==0 and m.get_vec_normalize_env() is None and m.clip_range_vf is None
 pol=m.policy
 pol.load_state_dict(state,strict=True)
 assert fingerprint(pol.state_dict())==fingerprint(state) and pol.log_std.requires_grad and th.equal(pol.log_std,state['log_std'])
 opt=pol.optimizer
 assert type(opt)==th.optim.Adam and not opt.state and opt.param_groups[0]['lr']==3e-5 and any(v is pol.log_std for v in opt.param_groups[0]['params'])
 event('init',policy=fingerprint(state),F=sha(F),log_std=pol.log_std.tolist(),std=pol.log_std.exp().tolist(),adam_entries=len(opt.state),steps=m.num_timesteps,updates=m._n_updates,threads=[th.get_num_threads(),th.get_num_interop_threads()],affinity=list(os.sched_getaffinity(0)),sb3=sb.__version__,torch=th.__version__,config=plan['ppo'])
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
def optimize(m,c,cycle):
 pol=m.policy
 pol.set_training_mode(True)
 opt=pol.optimizer
 assert opt.param_groups[0]['lr']==3e-5 and m.target_kl==.02
 for epoch in range(10):
  for batch,b in enumerate(m.rollout_buffer.get(64)):
   assert epoch<10 and batch<16 and b.actions.shape==(64,3)
   reserve(c,'attempt',3200)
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
    reserve(c,'adam',3200)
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
def train(m,env,c):
 pol=m.policy
 b=m.rollout_buffer
 complete=[]
 ep=None
 count=0
 for cycle in range(1,21):
  pol.set_training_mode(False)
  b.reset()
  freq=dict.fromkeys(groups,0)
  for i in range(1024):
   budget()
   if ep is None:
    r=plan['train'][count]
    ep=Episode(env,r,r['group'],'tr'+str(count),True)
    count+=1
   freq[ep.g]+=1
   start=ep.n==0
   x=ep.x()
   with th.no_grad():
    ob=th.from_numpy(x[None])
    raw,v,lp=pol(ob)
    mu=pol.get_distribution(ob).distribution.mean[0].numpy()
   finite(v,lp)
   r,term,trunc,_=ep.step(c,x,mu,raw[0].numpy())
   adj=bootstrap(r,term,trunc,ep.obs,lambda o:value(pol,o))
   if trunc:event('horizon',id=ep.id,final=digest(ep.obs),reward=r,adjusted=adj)
   b.add(x,raw.numpy(),np.array([adj]),np.array([start]),v,lp)
   m.num_timesteps+=1
   if term or trunc:
    complete.append(ep.close())
    ep=None
  tail_v=0. if ep is None else value(pol,ep.obs)
  b.compute_returns_and_advantage(th.tensor([tail_v]),np.array([ep is None]))
  finite(b.returns,b.advantages)
  assert m.num_timesteps==c['train']==cycle*1024 and b.full
  optimize(m,c,cycle)
  event('cycle',cycle=cycle,counts=c,starts=count,freq=freq,final_value=tail_v,continuing=ep.id if ep else None,final_obs=digest(ep.obs) if ep else None,log_std=pol.log_std.tolist(),std=pol.log_std.exp().tolist(),rss=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
  steps.flush()
  print(cycle,c,round(elapsed()-origin,2),flush=True)
  if cycle==5:
   sides,stop=gate(complete)
   event('gate',sides=sides,stop=stop,at=c['train'])
   if stop:break
 if ep:ep.close('collection')
 return cycle==20
@th.no_grad()
def evaluate(m,env,c,state,final_sha):
 register(plan['eval'])
 pol=m.policy
 pol.set_training_mode(False)
 frozen={k:v.clone() for k,v in pol.state_dict().items()}
 out={}
 trace={}
 for arm in ['F','last','swap']:
  if arm=='F':pol.load_state_dict(state,strict=True)
  elif arm=='last':
   assert sha(OUT/'model.zip')==final_sha
   with zipfile.ZipFile(OUT/'model.zip') as z:
    pol.load_state_dict(th.load(io.BytesIO(z.read('policy.pth')),map_location='cpu',weights_only=True),strict=True)
  assert fingerprint(pol.state_dict())==fingerprint(state if arm=='F' else frozen)
  event('eval_start',arm=arm,policy=fingerprint(pol.state_dict()))
  for r in plan['eval']:
   key=r['key']
   for g in (forces if arm=='swap' else groups):
    reserve(c,'cases',160)
    ep=Episode(env,r,g,arm+key+g,False,arm=='swap')
    seq=[]
    while ep.n<300:
     budget()
     x=ep.x()
     raw,_,_=pol(th.from_numpy(x[None]),deterministic=True)
     mu=raw[0].numpy()
     _,term,trunc,sig=ep.step(c,x,mu,mu)
     seq.append(sig)
     if arm=='swap' and ep.n<=len(trace[key]):same(sig,trace[key][ep.n-1])
     if term or trunc:break
    if arm=='last' and g=='empty':trace[key]=seq
    if arm=='swap':
     assert min(len(seq),len(trace[key]))>0
     event('pair',id=ep.id,common=min(len(seq),len(trace[key])),empty=len(trace[key]),swap=len(seq),match=True)
    out[arm,key,g]=ep.close(None if ep.reason else 'cutoff')
 assert c['cases']==len(out)==160
 assert sha(OUT/'model.zip')==final_sha
 return summary(out)
def summary(out):
 keys=[r['key'] for r in plan['eval']]
 def wins(arm,g):
  if g=='both':return wins(arm,'top')&wins(arm,'bottom')
  return {k for k in keys if out[arm,k,g]['zone' if g=='empty' else 'clean_zone']}
 def pair(a,b):return [len(a-b),len(b-a),16-len(a^b)]
 counts={a:{g:len(wins(a,g)) for g in (forces if a=='swap' else groups)+['both']} for a in ['last','F','swap']}
 delta={g:pair(wins('last',g),wins('F',g)) for g in groups+['both']}
 intervention={g:pair(wins('last',g),wins('swap',g)) for g in forces+['both']}
 bad=sum(r['reason'] in ('collision','OOB') for (a,k,g),r in out.items() if a=='last')
 assert all(not r['clean'] or r['gap']>=.10 for r in out.values())
 s=counts['last']
 ok=s['empty']>=14 and min(s[g] for g in groups[1:]+['both'])>=12 and s['both']-counts['F']['both']>=4 and bad==0 and counts['swap']['both']==0
 return dict(counts=counts,vsF=delta,vsSwap=intervention,bad=bad,drop=sum(s[g]-counts['swap'][g] for g in forces),signal=ok)
def main():
 global steps,events
 warnings.simplefilter('error')
 c=init_counts()
 with (OUT/'events.jsonl').open('x',buffering=1) as events,(OUT/'steps.jsonl').open('x',buffering=65536) as steps:
  try:
   budget()
   register(plan['train'])
   env=p.Proxy()
   m,state=init(env)
   full=train(m,env,c)
   budget()
   assert c['train']==(20480 if full else 5120)
   assert fingerprint(state)!=fingerprint(m.policy.state_dict())
   assert not th.equal(state['log_std'],m.policy.log_std)
   file=OUT/('model.zip' if full else 'early.zip')
   assert not file.exists()
   m.save(file)
   file.chmod(0o400)
   h=sha(file)
   with zipfile.ZipFile(file) as z:
    saved=th.load(io.BytesIO(z.read('policy.pth')),map_location='cpu',weights_only=True)
    assert fingerprint(saved)==fingerprint(m.policy.state_dict())
   event('locked',model=h,policy=fingerprint(m.policy.state_dict()),counts=c)
   result=evaluate(m,env,c,state,h) if full else 'EARLY_STOP'
   steps.flush()
   assert sha(file)==h and sha(F) in (B/'brief.txt').read_text()
   assert c['train']+c['eval']<=68480 and c['attempt']<=3200 and c['adam']<=c['attempt']
   assert verify()==(B/'brief.txt').read_text()
   budget()
   event('result',decision=result,counts=c,seconds=elapsed()-origin,steps_sha=sha(OUT/'steps.jsonl'))
   budget()
   print(result,c,elapsed()-origin,flush=True)
  finally:
   event('exit_counts',counts=c,seconds=elapsed()-origin)
if __name__=='__main__':main()
