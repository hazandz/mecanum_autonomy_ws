"""Một lần đánh giá B-Hybrid trên proxy R1. Không gọi main hay fixtures R2."""
import sys,os,ast,io,math,zipfile,csv,gzip,base64,platform
from pathlib import Path
from decimal import Decimal as Dec,localcontext
sys.path.insert(0,str(Path(__file__).parent))
from meter import *
from clearance import select
from itertools import groupby
U=P(os.environ['U'])
def prior():
 with gzip.open(U/'trace.gz','rt') as q,gzip.open(U/'extra.gz','rt') as u:
  for name,gp in groupby(zip(map(json.loads,q),map(json.loads,u),strict=True),lambda a:a[0][0]):
   yield name,list(gp)
historical=prior()

checkres(measure())
assert sys.flags.isolated and sys.dont_write_bytecode and __debug__ and os.sched_getaffinity(0)=={12}
assert sys.executable==str(X/'.venv/bin/python')
sys.path.insert(0,str(T))
import numpy as np
import torch as th
th.set_num_threads(1)
th.set_num_interop_threads(1)
import stable_baselines3 as sb
import proxy as p,geometry,metrics
from geometry import Box,segment
from metrics import classify
for mod in [p,geometry,metrics]:assert Path(mod.__file__)==T/Path(mod.__file__).name
assert Path(sb.__file__).resolve()==X/'.venv/lib/python3.12/site-packages/stable_baselines3/__init__.py'
old=read(D/'preflight.json')
assert th.version.cuda is None and th.get_num_threads()==th.get_num_interop_threads()==1
assert (sb.__version__,th.__version__,np.__version__)==('2.7.0',old['torch'],old['numpy'])
assert sys.byteorder=='little'
plan=read(F/'plan.json')
forces=plan['order'][1:]
test=False
frozen=plan
# Tách các định nghĩa nguyên gốc. Chỉ thay đối số của env.step trong Episode.
source=(S/'evaluate1.py').read_text()
names='allowed guard digest finite box register identity sight same tail gapcheck Episode fingerprint checkpoint detail angles_for'.split()
blocks=[ast.get_source_segment(source,q) for q in ast.parse(source).body if getattr(q,'name',None) in names]
assert len(blocks)==len(names)
original='\n'.join(blocks)
assert original.count('env.step(a)')==1
adapted=original.replace('env.step(a)','env.step(self.choice)')
assert adapted.replace('env.step(self.choice)','env.step(a)')==original
exec(compile(adapted,'<R2-C39>','exec'))
class Latch:
 def __init__(self,epoch):
  self.epoch=epoch
  self.tick=0
  self.active=False
 def close(self):
  self.active=False
  self.epoch=None
 def select(self,x,a,epoch,tick,valid):
  if not (valid is True and self.epoch is not None and (epoch,tick)==(self.epoch,self.tick)
          and type(x) is np.ndarray and x.dtype==np.float32 and x.shape==(81,)
          and np.isfinite(x).all() and (abs(x)<=1).all() and (x[:73]>=0).all()
          and type(a) is np.ndarray and a.dtype==np.float32 and a.shape==(3,)
          and np.isfinite(a).all() and (abs(a)<=1).all()):
   self.close()
   raise ValueError('Mất hiệu lực')
  d=10*float(x[72])
  first=not self.active and d<=.10
  self.active=self.active or first
  self.tick+=10
  return (np.zeros(3,dtype='f') if self.active else a),d,first
# Bản sao thụ động của mẫu trả về từ Generator gốc tại proxy.measure.
draws=[]
class Draw:
 def __init__(self,key):
  self.key=key
  self.rng=np.random.default_rng(key)
 def normal(self,*args):
  z=self.rng.normal(*args)
  draws.append((self.key,z.tolist()))
  return z
class RandomTap:
 default_rng=Draw
 def __getattr__(self,name):return getattr(np.random,name)
class NumpyTap:
 random=RandomTap()
 def __getattr__(self,name):return getattr(np,name)
assert p.np is np
p.np=NumpyTap()
samples=[]
capture_ns=log_ns=0
sample0=p.Diagnostics.sample
def tap(self,t,d,v,contact=False,healthy=True):
 global capture_ns
 out=sample0(self,t,d,v,contact,healthy)
 start_ns=time.perf_counter_ns()
 samples.append((t,d,v,contact,healthy,out.start))
 capture_ns+=time.perf_counter_ns()-start_ns
 return out
class Sink:
 def write(self,line):
  self.q=json.loads(line)
  trace.write(line)
steps=Sink()
def load_policy(env):
 global std
 file=next(k for k in read(E/'inputs.json')['files'] if k.endswith('/B.zip'))
 ck=Path(file)
 h='4fbae103170b37acb1c12f34b173f304b48e1ee9c0a312fed7542bc88ef3b1c6'
 assert sha(ck)==h==old['hashes']['B']
 fp='1a22b370c3d3ef92318b83edfdbf7b28e2cae205ab9135ba6b50c69e0fc58e8a'
 state=checkpoint(ck,h)
 assert len(state)==13 and fingerprint(state)==fp==old['fp']['B']
 H=X/ck.parent.name.replace('-','_')
 pol=sb.common.policies.ActorCriticPolicy(env.observation_space,env.action_space,lambda _:0.,optimizer_class=lambda *a,**kw:None,**read(H/'config.json')['ppo']['policy_kwargs'])
 assert pol.optimizer is None and pol.activation_fn is th.nn.Tanh and not pol.use_sde
 del pol.optimizer
 for mod in pol.modules():mod.training=False
 pol.load_state_dict(state,strict=True)
 pol.requires_grad_(False)
 assert fingerprint(pol.state_dict())==fp and not any(t.requires_grad for t in pol.parameters())
 std=pol.log_std.exp().tolist()
 assert std==read(os.environ["E39"]+"/preflight.json")["std"]
 return pol,fp,ck,h
def budget():
 assert sec()<1950 and not (F/'STOP').exists()
def event(kind,**kw):
 history.write(encode(dict(kind=kind,**kw))+'\n')
def meter(done):
 m=measure(); checkres(m)
 assert len(list(P('/proc/self/task').iterdir()))==1
 left=(16-done)*300
 n=c['eval']
 rate=min(55,n/(m[0]-start)) if n else 55
 eta=m[0]+left*1.20/rate
 size=max(m[4:6])
 projected=size+max(3000,(m[4]-initial)/max(1000,n))*left+6*M
 usage.write(encode(dict(m=m,n=n,ticks=ticks,done=done,eta=eta,projected=projected))+'\n')
 assert eta<1945 and projected<25*M and m[1]>=1088*M+projected-size
def checksum(state):return hashlib.sha256(repr(state).encode()).hexdigest()
@th.no_grad()
def evaluate():
 save(F/"load.json",dict(pid=os.getpid(),time=time.time_ns(),elapsed=sec(),freeze=sha(F/"freeze.sha256")))
 global ticks,start,active_id,log_ns,initial
 assert len(plan['validation'])==len(plan['schedule'])==16
 envs={'H':p.Proxy()}
 pol,fp,ck,h=load_policy(envs['H'])
 assert sha(Path(os.environ['P'])/'candidate.py')==plan['candidate'] and h==plan['checkpoint']
 assert p.Diagnostics.sample is sample0
 p.Diagnostics.sample=tap
 m=measure();checkres(m)
 assert m[1]>=1224*M and m[3]<1400*M and len(list(P('/proc/self/task').iterdir()))==1
 save(F/'preflight.json',dict(cpu=12,threads=1,usage=m,python=platform.python_version(),torch=th.__version__,numpy=np.__version__,sb=sb.__version__,fp=fp,h=h,std=std,original=hashlib.sha256(original.encode()).hexdigest(),adapted=hashlib.sha256(adapted.encode()).hexdigest(),before=sha(F/'freeze.sha256')))
 initial=m[4]
 start=sec()
 meter(0)
 for j,(arm,k,g) in enumerate(plan['schedule']):
  assert arm=='H' and j==c['cases']<16 and sha(ck)==h
  epoch=j+1
  idx=active_id='H_'+plan['cases'][j]['id']
  r=plan['validation'][j]
  register([r])
  assert 0<=r['seed']<2**32 and r['noise']==['tick',*k.encode(),r['seed']]
  c['cases']+=1
  env=envs[arm]
  samples.clear()
  e=Episode(env,r,g,idx,False)
  assert e.epoch==epoch and len(samples)==1 and samples[0][0]==0
  latch=Latch(epoch) if arm=='H' else None
  angles=[]
  trigger=None

  old_name,ref=next(historical)
  assert old_name==idx
  changed=False
  before=checksum(env.state)
  while e.n<300:
   budget()
   x=e.x()
   identity(env,r,g)
   s=env.state
   assert s.epoch==epoch and s.tick==e.n*10 and not s.done and not e.reason
   assert not pol.training and not th.is_grad_enabled() and not hasattr(pol,'optimizer')
   assert c['attempt']<4800 and allowed(c,e.n) and ticks+10<=48000
   c['attempt']+=1
   n=e.n+1
   history.write(encode([idx,n,s.tick,'B'])+'\n')
   raw,val,lp=pol(th.from_numpy(x[None]),deterministic=True)
   finite(val,lp)
   mu=raw[0].numpy()
   finite(mu)
   a=np.clip(mu,-1,1)
   if latch:
    choice,d,first=latch.select(x,a,s.epoch,s.tick,True)
   else:
    choice,d=a,10*float(x[72])
    first=d<=.10 and trigger is None
   active=bool(latch and latch.active)
   chosen=p.decode(choice)
   if active:assert choice.tobytes()==bytes(12) and not chosen.any()
   else:assert choice is a
   obs=base64.b64encode(x.tobytes()).decode()
   if not changed:
    prev,prior_extra=ref[n-1]
    assert encode(prior_extra[:10])==encode([idx,epoch,n,s.tick,obs,d,first,active,choice.tolist(),chosen.tolist()])
    assert before==prior_extra[13] and prev[19]==std and encode(prev[2:9])==encode([digest(x),digest(x),digest(x[72:]),mu.tolist(),mu.tolist(),a.tolist(),p.decode(a).tolist()])
    assert tuple(s.issued)==(tuple(ref[n-2][0][9]) if n>1 else p.ZERO)
   choice,decision=select(x,choice,active,True)
   chosen=p.decode(choice)
   if active:assert not chosen.any()
   ledger.write(encode([idx,n,not changed,decision])+'\n')
   changed|=decision['change']
   if first:trigger=n
   samples.clear()
   e.choice=choice
   draws.clear()
   _,term,trunc,_=e.step(c,x,mu,mu)
   ticks+=len(samples)
   y=angles_for(s.p[2],s.v[2],chosen[2],env.last_ticks,angles)
   assert abs(y-env.state.p[2])<1e-12 and not trunc
   t0=time.perf_counter_ns()
   rows=[]
   assert len(samples)==len(env.last_ticks) and samples[-1][2]==env.state.issued
   for (t,dist,v,hit,healthy,st),(tt,u,w,frac,contact,gap) in zip(samples,env.last_ticks):
    assert tt==t and hit==contact and healthy
    rows.append([t,v,float(dist),hit,healthy,st,frac,float(gap)])
   noise=np.random.default_rng([s.tick+10,*k.encode(),r['seed']]).normal(0,[.002,.002,.005])
   assert tuple(np.clip(env.state.v+noise,-p.V,p.V))==env.state.measured
   assert draws==[([s.tick+10,*k.encode(),r['seed']],noise.tolist())]*2
   after=checksum(env.state)
   data=[epoch,n,s.tick,obs,d,first,active,choice.tolist(),chosen.tolist(),env.state.v,env.state.estimate,rows,before,after,draws[0][1],True]
   extra.write(encode([idx,*data])+'\n')
   if not changed:
    assert encode(steps.q)==encode(prev) and encode([idx,*data])==encode(prior_extra)
   before=after
   log_ns+=time.perf_counter_ns()-t0
   if term or trunc:break
  assert changed or len(ref)==e.n
  ledger.flush()
  if latch:
   latch.close()
   assert p.CASES.pop(k)==[r['start'],r['goal']]
  assert e.n==300 or e.reason
  rec=detail(e,e.close(None if e.reason else 'cutoff'),angles)
  pairs.write(encode(dict(**rec,trigger=trigger,late=None if not trigger else e.reason!='goal' or e.n-trigger+1>14))+'\n')
  for f in [extra,trace,history]:f.flush()
  with (F/"last.jsonl").open("a") as last:last.write(encode([idx,base64.b64encode(e.obs.tobytes()).decode()])+"\n")
  meter(j+1)
  print(j+1,idx,e.n,trigger,e.reason,round(sec(),2),flush=True)
 assert c['cases']==16 and c['attempt']==c['eval'] and fingerprint(pol.state_dict())==fp and sha(ck)==h
 save(F/'finish.json',dict(fp=fp,h=h,start=start,end=sec(),counts=c,ticks=ticks,capture_ns=capture_ns,log_ns=log_ns))
c=dict(cases=0,attempt=0,eval=0)
ticks=0
active_id=None
with gzip.open(F/'guard.gz','xt',compresslevel=2) as ledger,(F/'events.jsonl').open('x',buffering=1) as history,(F/'meter.jsonl').open('x',buffering=1) as usage,(F/'episodes.jsonl').open('x',buffering=1) as pairs,gzip.open(F/'extra.gz','xt',compresslevel=2) as extra,gzip.open(F/'trace.gz','xt',compresslevel=2) as trace:
 try:evaluate()
 except BaseException as err:
  save(F/'stop.json',dict(t=sec(),id=active_id,c=c,ticks=ticks,error=repr(err),usage=measure()))
  raise
