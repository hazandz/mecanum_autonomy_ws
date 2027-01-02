"""Suy luận tất định bằng các định nghĩa đã ghim. Đầu vào duy nhất là 81 số float32."""
import ast,os,sys,hashlib,json,io,struct
from types import SimpleNamespace
from pathlib import Path
if not __debug__:
 raise RuntimeError("Cần bật kiểm tra assert")
F=Path(__file__).resolve().parents[1]/'ppo2d'
MODEL=F.parents[1]/'artifacts/models/tailfk'
sys.path.insert(0,str(F))
import numpy as np,torch as T
from torch import nn
from torch.distributions import Normal
import limiter as L
T.set_num_threads(1);T.set_num_interop_threads(1)
T.use_deterministic_algorithms(True)
def sha(b):return hashlib.sha256(b).hexdigest()
def read(p):return json.loads(p.read_bytes())
config_bytes=(MODEL/'inference.json').read_bytes()
assert sha(config_bytes)=='281b651584d883fb0bb60a92e66fbd4e085425cbae886de0d2feba54b7974261'
config=json.loads(config_bytes)
assert len(config['source'])==108 and config['runtime_eligible'] is False

def bind(f,names):
 raw=(F/'training'/(f+'.src')).read_bytes()
 assert sha(raw)==config['source'][f]
 src=ast.parse(raw)
 nodes=[x for x in src.body if getattr(x,'name',None) in names]
 assert len(nodes)==len(names)
 exec(compile(ast.Module(nodes,[]),str(F/f),'exec'),globals())
bind('model30.py',{'Actor'})
bind('model35.py',{'Wide'})
run35=SimpleNamespace(Wide=Wide)
bind('distance.py',{'Local','mapped'})
bind('dual.py',{'Dual','project'})
def load(kind):
 if kind!='tailFK':raise ValueError('Chỉ tailFK')
 r=read(MODEL/'ref.json')
 p=MODEL/'policy'
 pin='2204f7b7be65ff0290d5f0c8f3dec166aa112f9150da01c51ab6e3699fe9ffa2'
 manifest=(p/'manifest.json').read_bytes()
 assert r['pin']==pin==sha(manifest)==(p/'COMPLETE').read_text()
 assert r['lineage']==396272
 files={}
 for k,(size,h) in json.loads(manifest).items():
  b=(p/k).read_bytes();assert len(b)==size and sha(b)==h;files[k]=b
 assert sha(files['weights.pt'])==r['weights']=='83da6c479049c1ea11b12337c3f78ffb7ee05d0cae4c40c237381f33066db970'
 state=json.loads(files['state.json'])
 assert state['config']==read(MODEL/'inference.json') and len(state['model'])==27
 weights=T.load(io.BytesIO(files['weights.pt']),map_location='cpu',weights_only=True)
 assert {k:sha(v.numpy().tobytes()) for k,v in weights.items()}==state['model']
 def layer(key):
  w=weights[key+'.weight'];b=weights[key+'.bias']
  obj=nn.Linear(w.size(1),w.size(0),device='meta')
  obj.weight=nn.Parameter(w,requires_grad=False);obj.bias=nn.Parameter(b,requires_grad=False)
  return obj
 def mlp(key):return nn.Sequential(layer(key+'.0'),nn.Tanh(),layer(key+'.2'))
 def shell(cls,prefix):
  # Nạp tensor trực tiếp, không dựng optimizer hay nạp một policy tổ tiên.
  obj=cls.__new__(cls);nn.Module.__init__(obj)
  obj.policy_net=weights[prefix+'policy_net'];obj.log_std=weights[prefix+'log_std']
  obj.value_net=mlp(prefix+'value_net')
  return obj
 key='parent.'
 a=shell(Actor,key);a.cos=weights[key+'cos'];a.sin=weights[key+'sin']
 a.base=SimpleNamespace(mlp_extractor=SimpleNamespace(policy_net=nn.Sequential(mlp(key+'base.mlp_extractor.policy_net'),nn.Tanh())),action_net=layer(key+'base.action_net'))
 b=shell(Dual,'');b.parent=a;b.curve=state['config']['opt']['curve']
 assert b.curve==[.188,.035,9,.015,.014,4] and state['lineage']==396272
 return b.eval()
@T.inference_mode()
def target(p,x):
 assert type(x)==np.ndarray and x.shape==(81,) and x.dtype==np.float32 and np.isfinite(x).all() and (abs(x)<=1).all() and (x[:73]>=0).all()
 y=p.compute(T.from_numpy(x[None].copy()))[0].mean[0].numpy()
 a=y.clip(-1,1)
 assert y.dtype==a.dtype==np.float32 and np.isfinite(y).all()
 return y,a,L.decode(a)
def pack(m,a,q):return m.tobytes()+a.tobytes()+struct.pack('<iii',*q)
