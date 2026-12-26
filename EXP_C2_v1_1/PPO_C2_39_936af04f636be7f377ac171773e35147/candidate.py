"""Một lần đánh giá B-Hybrid trên proxy R1. Không gọi main hay fixtures R2."""
import sys,os,ast,io,math,zipfile,csv,gzip,base64,platform
from pathlib import Path
from decimal import Decimal as Dec,localcontext
sys.path.insert(0,str(Path(__file__).parent))
from meter import *
from pins import manifest,plancheck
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
plan=read(S/'config.json')
forces=plan['order'][1:]
test=False
frozen=read(W/'plan.json')
assert frozen==plancheck()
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
def static_checks():
 a=np.array([.1,-.6,.4],'f')
 x=np.zeros(81,'f')
 x[72]=np.nextafter(np.float32(.01),np.float32(1))
 assert float(x[72])*10>.1
 z=Latch(1)
 assert z.select(x,a,1,0,True)[0] is a
 x[72]=np.float32(.01)
 v,d,first=z.select(x,a,1,10,True)
 assert first and d<=.1 and not v.any() and not p.decode(v).any()
 x[72]=1
 assert not z.select(x,a,1,20,True)[0].any()
 for bad,e,t,ok in [(None,1,0,True),(x,1,0,False),(x,2,0,True),(x,1,10,True),(x[:80],1,0,True),(x.astype('d'),1,0,True),*[(np.full(81,q,'f'),1,0,True) for q in [np.nan,np.inf,-1,2]]]:
  z=Latch(1)
  try:z.select(bad,a,e,t,ok)
  except ValueError:assert z.epoch is None and not z.active
  else:raise AssertionError
 assert p.finish(True,True,True,True,12000)[0]=='collision' and p.finish(False,True,True,True,12000)[0]=='goal'
 assert not p.finish(False,False,False,False,3000)[0]
 assert not allowed(dict(attempt=24000,eval=24000),0)
 assert not any(k in Latch.select.__code__.co_names for k in ('bounds','cert','env','goal','truth','state','history'))
# Điểm ghi thụ động lấy đối số bất biến đã đưa vào Diagnostics, trả lại chính kết quả gốc.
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
def budget():
 assert sec()<1495 and not (F/'STOP').exists()
def event(kind,**kw):
 if kind=='reset':
  ref=next(events)
  assert ref['arm']=='eval_B' and ref['kind']==kind
  assert encode(kw)==encode({k:v for k,v in ref.items() if k not in ['kind','arm','elapsed']})
 history.write(encode(dict(kind=kind,**kw))+'\n')
def lines(f):return map(json.loads,f.open())
def sample_usage(n,done):
 global prev
 m=measure()
 checkres(m)
 now=m[0]
 left=(80-done)*300
 rate=min(62.44,n/(now-start),(n-prev[0])/(now-prev[1])) if n else 62.44
 eta=now+left*1.25/rate
 size=max(m[4:6])
 growth=max(2900,(size-init_size)/n if n>=500 else 0)
 projected=size+left*growth+4*M
 extra=(F/'extra.gz').stat().st_size
 usage.write(encode(dict(m=m,n=n,done=done,left=left,rate=rate,eta=eta,bytes=projected,extra=extra))+'\n')
 assert eta<1495 and projected<80*M and extra<31*M and m[1]>=1088*M+projected-size
 assert len(list(P('/proc/self/task').iterdir()))==1
 prev=n,now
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
 ref=next(events)
 assert ref['kind']=='eval_start' and ref['policy']==fp and ref['sha']==h and ref['std']==std and ref['lock']==frozen['lock']
 return pol,fp,ck,h
@th.no_grad()
def cohort():
 global init_size,start,prev,events,log_ns,ticks,active_id
 static_checks()
 register(plan['validation'])
 events=(v for v in lines(D/'events.jsonl') if v['arm']=='eval_B')
 logs=lines(D/'B_eval.jsonl')
 bounds=list(csv.DictReader((E/'bounds.csv').open()))
 cert=[r for r in csv.DictReader(next((X/'evidence').glob('PPO-C2-37-457bdbfce445ac1fb6a0d4864222f282/episodes.csv')).open()) if r['arm']=='B']
 assert len(bounds)==len(cert)==80
 env=p.Proxy()
 pol,fp,ck,h=load_policy(env)
 assert p.Diagnostics.sample is sample0
 p.Diagnostics.sample=tap
 assert all(sha(k)==v for k,v in read(E/'inputs.json')['files'].items())
 m=measure()
 checkres(m)
 assert m[1]>=1224*M and len(list(P('/proc/self/task').iterdir()))==1
 save(F/'preflight.json',dict(cpu=12,threads=1,usage=m,python=platform.python_version(),torch=th.__version__,numpy=np.__version__,sb=sb.__version__,fp=fp,h=h,std=std,static=True,original=hashlib.sha256(original.encode()).hexdigest(),adapted=hashlib.sha256(adapted.encode()).hexdigest()))
 init_size=max(m[4:6])
 start=sec()
 assert start<600
 sample_usage(0,0)
 for epoch,((arm,k,g),b,certrow) in enumerate(zip(frozen['schedule'],bounds,cert),1):
  idx=active_id='_'.join([arm,k,g])
  assert idx==b['id']==certrow['id'] and certrow['status']=='pass' and int(certrow['epoch'])==epoch==int(b['epoch'])
  assert int(b['n'])==int(certrow['n']) and int(b['tick'])==int(certrow['tick'])==10*(int(b['n'])-1)
  assert c['cases']<80 and sha(ck)==h
  r=next(u for u in plan['validation'] if u['key']==k)
  assert r['seed']==3516 and r['noise']==['tick',*k.encode(),3516]
  c['cases']+=1
  samples.clear()
  e=Episode(env,r,g,idx,False)
  assert e.epoch==epoch and len(samples)==1 and samples[0][0]==0
  latch=Latch(epoch)
  angles=[]
  trigger=None
  hist=[]
  for j in range(1,int(certrow['decisions'])+1):
   ev=next(events)
   q=next(logs)
   assert ev['id']==idx==q[0] and ev['n']==j and ev['kind']=='inference' and q[1]==j*10 and len(q)==21
   hist.append(q)
  end=next(events)
  assert end['kind']=='episode' and end['id']==idx
  while e.n<300:
   budget()
   x=e.x()
   identity(env,r,g)
   s=env.state
   assert s.epoch==epoch and s.tick==e.n*10 and not s.done and not e.reason
   assert not pol.training and not th.is_grad_enabled() and not hasattr(pol,'optimizer')
   assert allowed(c,e.n) and ticks+10<=240000
   c['attempt']+=1
   n=e.n+1
   history.write(encode([idx,n,s.tick,'B'])+'\n')
   raw,val,lp=pol(th.from_numpy(x[None]),deterministic=True)
   finite(val,lp)
   mu=raw[0].numpy()
   finite(mu)
   a=np.clip(mu,-1,1)
   choice,d,first=latch.select(x,a,s.epoch,s.tick,True)
   chosen=p.decode(choice)
   if trigger is None:
    ref=hist[n-1]
    head=[idx,s.tick+10,digest(e.obs),digest(x),digest(x[72:]),mu.tolist(),mu.tolist(),a.tolist(),p.decode(a).tolist()]
    assert encode(head)==encode(ref[:9]) and encode(std)==encode(ref[19])
    assert first==(n==int(b['n']))
    if first:
     trigger=n
     assert b['obs_sha']==ref[2]==ref[3] and b['tail_sha']==certrow['tail_sha']==ref[4] and d==float(b['obs_m'])==float(certrow['d_obs_m'])
    else:assert choice is a
   if latch.active:assert choice.tobytes()==bytes(12) and not chosen.any()
   samples.clear()
   e.choice=choice
   _,term,trunc,_=e.step(c,x,mu,mu)
   ticks+=len(samples)
   if not latch.active:assert encode(steps.q)==encode(ref),(idx,n)
   y=angles_for(s.p[2],s.v[2],chosen[2],env.last_ticks,angles)
   assert abs(y-env.state.p[2])<1e-12 and not trunc
   t0=time.perf_counter_ns()
   rows=[]
   assert len(samples)==len(env.last_ticks) and samples[-1][2]==env.state.issued
   for (t,dist,v,hit,healthy,st),(tt,u,w,frac,contact,gap) in zip(samples,env.last_ticks):
    assert tt==t and hit==contact and healthy
    rows.append([t,v,float(dist),hit,healthy,st,frac,float(gap)])
   extra.write(encode([idx,epoch,n,s.tick,base64.b64encode(x.tobytes()).decode(),d,first,latch.active,choice.tolist(),chosen.tolist(),env.state.v,env.state.estimate,rows])+'\n')
   log_ns+=time.perf_counter_ns()-t0
   if term or trunc:break
  latch.close()
  assert trigger and (e.n==300 or e.reason)
  rec=detail(e,e.close(None if e.reason else 'cutoff'),angles)
  completed.append(dict(**rec,trigger=trigger,late=e.reason!='goal' or e.n-trigger+1>14))
  pairs.write(encode(completed[-1])+'\n')
  for f in [extra,trace,history]:f.flush()
  sample_usage(c['eval'],epoch)
  print(epoch,idx,e.n,trigger,e.reason,round(sec(),2),flush=True)
 assert next(logs,None) is None and next(events)['kind']=='eval_end' and next(events,None) is None
 assert c['cases']==len(completed)==80 and c['attempt']==c['eval']
 assert fingerprint(pol.state_dict())==fp==fingerprint(checkpoint(ck,h))
 save(F/'finish.json',dict(fp=fp,h=sha(ck),start=start,end=sec(),counts=c,ticks=ticks,capture_ns=capture_ns,log_ns=log_ns))
c=dict(cases=0,attempt=0,eval=0)
completed=[]
ticks=0
active_id=None
with (F/'events.jsonl').open('x',buffering=1) as history,(F/'meter.jsonl').open('x',buffering=1) as usage,(F/'episodes.jsonl').open('x',buffering=1) as pairs,gzip.open(F/'extra.gz','xt',compresslevel=2) as extra,gzip.open(F/'trace.gz','xt',compresslevel=2) as trace:
 try:cohort()
 except BaseException as err:
  save(F/'stop.json',dict(t=sec(),id=active_id,c=c,ticks=ticks,error=repr(err),completed=len(completed),usage=measure()))
  raise
