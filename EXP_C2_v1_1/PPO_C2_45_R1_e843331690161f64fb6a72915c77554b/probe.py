"""Một lần đánh giá B-Hybrid trên proxy R1. Không gọi main hay fixtures R2."""
import sys,os,ast,io,math,zipfile,csv,gzip,base64,platform
from pathlib import Path
from decimal import Decimal as Dec,localcontext
sys.path.insert(0,str(Path(__file__).parent))
from support import *
from precision import Latch
sys.path.append(os.environ["Y"])
from clearance import select
assert Path(sys.modules["clearance"].__file__)==Path(os.environ["Y"])/"clearance.py"
from itertools import groupby
U=P(os.environ['U'])
def prior():
 with gzip.open(U/'trace.gz','rt') as q,gzip.open(U/'extra.gz','rt') as u,gzip.open(U/'guard.gz','rt') as l:
  for name,gp in groupby(zip(map(json.loads,q),map(json.loads,u),map(json.loads,l),strict=True),lambda a:a[0][0]):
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
plan=read(U/'plan.json')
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

import dis
print(enc(dict(flags=str(sys.flags),version=sys.version,ns=globals() is locals(),same=load_policy.__globals__ is globals(),available=[k for k in names if k in globals()],local=[k for k in names if k in locals()],adapted=hashlib.sha256(adapted.encode()).hexdigest(),exec_builtin=str(exec),line91=[i.opname for i in dis.get_instructions(load_policy) if i.argval=='checkpoint'],cpu=list(os.sched_getaffinity(0)),pid=os.getpid())))
