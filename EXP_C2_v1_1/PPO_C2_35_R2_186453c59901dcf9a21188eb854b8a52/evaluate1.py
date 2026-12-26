import sys,os,time,json,math,hashlib,zipfile,io,itertools,ast
from pathlib import Path
from decimal import Decimal as Dec,localcontext
sys.path.insert(0,str(Path(__file__).resolve().parent))
from base import *
assert check()==(read(N/'pins.json'),(N/'brief.txt').read_text())
assert sys.executable==str(R/'.venv/bin/python') and os.sched_getaffinity(0)=={12}
sys.path.insert(0,str(W))
import numpy as np
import torch as th
th.set_num_threads(1)
th.set_num_interop_threads(1)
import stable_baselines3 as sb
import proxy as p,geometry,metrics
from geometry import Box,segment
from metrics import classify
for mod in [p,geometry,metrics]:assert Path(mod.__file__)==W/Path(mod.__file__).name
assert Path(sb.__file__).resolve()==R/'.venv/lib/python3.12/site-packages/stable_baselines3/__init__.py'
assert sb.__version__=='2.7.0' and th.version.cuda is None and th.get_num_threads()==th.get_num_interop_threads()==1
plan=read(N/'config.json')
forces=plan['order'][1:]
test=False
arm='prep'
counts={a:init for a,init in zip('AB',[dict(cases=0,attempt=0,eval=0),dict(cases=0,attempt=0,eval=0)])}
monitor=(F/'monitor.jsonl').open('x',buffering=1)
events=(F/'events.jsonl').open('x',buffering=1)
start=None
last=-100
from deadline import Meter,STOP,tests
meter=Meter()
completed=[]
class ControlledStop(Exception):pass
def watch():
 global last
 u=resources()
 last=u['time']
 n=sum(c['attempt'] for c in counts.values())
 v=meter.point(u,n,start,completed)
 assert str(os.getpid()) in u['rss']
 monitor.write(encode(v)+'\n')
 if v['reason']:raise ControlledStop(v['reason'])
def budget():
 if elapsed()-last>=3 or elapsed()>=STOP:watch()
def allowed(c,n):
 return n<300 and c['attempt']==c['eval']<24000
def guard(c,train,n):
 assert not train and c['attempt']==c['eval']+1<=24000 and n<300
 c['eval']+=1
def event(kind,**kw):
 if not test:events.write(encode(dict(kind=kind,arm=arm,elapsed=elapsed(),**kw))+'\n')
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
  from decimal import Decimal as Dec
  for name,threshold in [('approach','-.50'),('entry','-.33')]:
   rec[name]=next((t for t,_,(x,y),*rest in self.rows if x-Dec(str(self.r['x']))>=Dec(threshold)),None)
  rec.update(shift=self.train and self.r['start'][1]!=0,pose=s.p,issued=s.issued,measured=s.measured,diag=s.diag.events,postpass=bool(stats['pass_tick'] and stats['pass_tick']<len(self.rows)))
  event('episode',**rec)
  return rec
def fingerprint(state):
 h=hashlib.sha256()
 for k,v in state.items():
  finite(v)
  h.update(k.encode()+v.detach().numpy().tobytes())
 return h.hexdigest()
def checkpoint(file,h):
 assert sha(file)==h
 with zipfile.ZipFile(file) as z:
  assert z.testzip() is None
  return th.load(io.BytesIO(z.read('policy.pth')),map_location='cpu',weights_only=True)
def fixtures():
 def score(xs,last='.10'):
  rows=[(t,(Dec(xs[t-2]) if t>1 else Dec(0),Dec(0)),(Dec(x),Dec(0)),1,False,Dec(last if t==len(xs) else '.10')) for t,x in enumerate(xs,1)]
  return classify(rows,[.95,0],'cutoff',[-.1,.1,-3.8,-.2])
 xs=['.33','.34','.58','.59','.80']
 z=score(xs)
 assert z['pass_tick']==2 and z['advance_tick']==4 and z['zone']==5 and z['clean_zone']
 assert not score(xs+['.81'],'.0999999999999999999')['clean']
 assert not score(xs+['.33'])['clean_zone'] and not score(['.81','.82'])['clean_zone']
 diag=p.Diagnostics()
 for t in range(201):diag=diag.sample(t,.15,(.03,0,.05) if t!=100 else (.04,0,0))
 assert diag.longest==99 and diag.sample(201,.15,(.03,0,.05)).longest==100
 assert p.finish(False,False,False,False,3000)==(None,False,False)
 assert p.finish(False,False,False,True,1700)==('stuck',True,False)
 assert fingerprint({'x':th.tensor([1.])})!=fingerprint({'x':th.tensor([2.])})
 assert p.finish(True,True,False,False,3000)==('collision',True,False)
 assert p.finish(False,False,True,False,3000)==('OOB',True,False)
 assert p.finish(False,False,False,False,12000)==('horizon',False,True)
 assert p.Diagnostics().sample(0,0,p.ZERO,healthy=False).start is None
 assert allowed(dict(attempt=23999,eval=23999),299) and not allowed(dict(attempt=24000,eval=24000),299) and not allowed(dict(attempt=1,eval=1),300)
 calls=[ast.unparse(x.func) for x in ast.walk(ast.parse(Path(__file__).read_text())) if isinstance(x,ast.Call)]
 assert calls.count('pol')==calls.count('env.step')==calls.count('env.reset')==1
 assert not any(x.endswith(('.train','.learn','.predict','.save','.backward','.Adam','.collect_rollouts')) for x in calls)
 assert np.array_equal(p.decode(np.array([1,-1,1],dtype='f')),[.25,-.2,.8])
 for r in plan['validation']:
  assert r['noise']==['tick',*r['key'].encode(),3516]
  for g in plan['order']:
   pose=tuple(r['start'])
   b=box(r,g)
   z=p.observe(1,0,tuple(r['goal']),p.rays(pose,b),pose,p.ZERO,p.ZERO)[0]
   assert z.shape==(81,) and z.dtype==np.float32 and not z[-6:].any() and np.array_equal(z[:72],sight(pose,b))
   assert np.array_equal(z,p.observe(2,0,tuple(r['goal']),p.rays(pose,b),pose,p.ZERO,p.ZERO)[0])
   if b:assert not np.array_equal(z[:72],sight(pose,None))
 try:p.assemble(2,0,(0,0),p.Sample(1,0,()),None,None)
 except ValueError:pass
 else:raise AssertionError
def summary(rows):
 out={}
 for group in 'io':
  for level,prefix in [('C1','C1_'),('easy','')]:
   d=out[group+level]={}
   keys=[f'v35_{group}{i}' for i in range(8)]
   for a in 'AB':
    def ok(g,field):return [k for k in keys if rows[a,k,g][field]]
    top=ok(prefix+'top','clean_zone')
    bottom=ok(prefix+'bottom','clean_zone')
    empty=ok('empty','zone')
    both=sorted(set(top)&set(bottom))
    unsafe=[rows[a,k,g]['id'] for k in keys for g in ('empty',prefix+'top',prefix+'bottom') if rows[a,k,g]['reason'] in ('collision','OOB')]
    d[a]=dict(empty=empty,top=top,bottom=bottom,both=both,unsafe=unsafe,ok=len(empty)==len(top)==8 and len(both)>=6 and not unsafe)
   x,y=[set(d[a]['both']) for a in 'AB']
   d.update(wins=sorted(y-x),losses=sorted(x-y),ties=8-len(x^y),net=len(y)-len(x))
 return out
def detail(e,rec,angles):
 for key in ('approach','pass_tick','advance_tick','zone'):
  t=rec[key]
  if t is None:continue
  rec[key+'_detail']=[t*.01,float(e.rows[t-1][2][1])-e.env.goal[1],angles[t-1]]
 t,z=rec['pass_tick'],rec['zone']
 rec['after_zone_s']=None if not z else rec['seconds']-z*.01
 if t and (z or len(e.rows))>t:
  i=z or len(e.rows)
  d=lambda j:math.dist(list(map(float,e.rows[j-1][2])),e.env.goal)
  rec['return_s']=(i-t)*.01
  rec['return_mps']=(d(t)-d(i))/rec['return_s']
 rec['end_speed']=math.hypot(*rec['issued'][:2])
 return rec
def angles_for(yaw,w,target,ticks,angles):
 with localcontext(prec=160):
  for row in ticks:
   v=Dec(str(w))
   u=min(v+Dec('.01'),max(v-Dec('.01'),Dec(str(target))))
   yaw+=float((u+v)/2)*.01*row[3]
   angles.append(yaw)
   w=float(u)
 return yaw
@th.no_grad()
def main():
 global arm,std,steps,start,policies,fps,hashes
 watch()
 locked=lock()
 save(F/'test.lock',locked)
 tests()
 fixtures()
 synthetic={(a,r['key'],g):dict(id=a+'_'+r['key']+'_'+g,zone=1,clean_zone=(not g.endswith('bottom') or int(r['key'][-1])<6),reason='stuck') for a in 'AB' for r in plan['validation'] for g in plan['order']}
 assert all(z[a]['ok'] for z in summary(synthetic).values() for a in 'AB')
 synthetic['B','v35_i0','C1_bottom']['clean_zone']=False
 assert not summary(synthetic)['iC1']['B']['ok']
 assert summary(synthetic)['iC1']['net']==-1
 synthetic['A','v35_o0','top']['reason']='collision'
 assert not summary(synthetic)['oeasy']['A']['ok']
 register(plan['validation'])
 envs={a:p.Proxy() for a in 'AB'}
 policies={};fps={};hashes={}
 for a,env in envs.items():
  path=E/(a+'.zip')
  h=hashes[a]=read(N/'pins.json')['old']['pins'][str(path)]
  state=checkpoint(path,h)
  fp=fps[a]=fingerprint(state)
  assert len(state)==13 and 'log_std' in state and fp==read(N/'pins.json')['old']['historical_fp'][2+'AB'.index(a)]
  pol=sb.common.policies.ActorCriticPolicy(env.observation_space,env.action_space,lambda _:0.,optimizer_class=lambda *a,**kw:None,**read(H/'config.json')['ppo']['policy_kwargs'])
  assert pol.optimizer is None and pol.activation_fn is th.nn.Tanh and not pol.use_sde
  del pol.optimizer
  for mod in pol.modules():mod.training=False
  pol.load_state_dict(state,strict=True)
  pol.requires_grad_(False)
  assert fingerprint(pol.state_dict())==fp and not any(t.requires_grad for t in pol.parameters())
  policies[a]=pol
 for r in plan['validation']:
  state0=p.State(1,0,tuple(r['start']),tuple(r['start']),1.9,((0,tuple(r['start'][:2]),Dec('1.9')),),p.Diagnostics().sample(0,1.9,p.ZERO))
  assert state0.measured==state0.issued==state0.v==p.ZERO and not state0.done and not state0.contact
  assert state0.tick==0 and state0.residual==(0,0) and state0.epoch==1
 assert lock()==locked==read(F/'test.lock') and check()==(read(N/'pins.json'),(N/'brief.txt').read_text())
 save(F/'run.lock',locked)
 assert sha(F/'run.lock')==sha(F/'test.lock')
 assert resources()['free']>=1224*M
 watch()
 save(F/'preflight.json',dict(geometry=plan['geometry'],C1=[32,-.03],easy=[32,.05],empty=16,fixtures=True,reset_fixture=0,actions=0,corrections=0,fp=fps,hashes=hashes,threads=len(list(Path('/proc/self/task').iterdir())),affinity=list(os.sched_getaffinity(0)),torch=th.__version__,numpy=np.__version__,sb3=sb.__version__,usage=resources()))
 print('Kiểm tra đạt',fps,resources(),flush=True)
 files={a:(F/(a+'_eval.jsonl')).open('x',buffering=1) for a in 'AB'}
 for a in 'AB':
  arm='eval_'+a
  event('eval_start',policy=fps[a],sha=hashes[a],std=policies[a].log_std.exp().tolist(),lock=sha(F/'run.lock'))
 out={};pairs={};first={}
 start=elapsed()
 for a,k,g in plan['schedule']:
  arm='eval_'+a
  c=counts[a]
  pol=policies[a]
  std=pol.log_std.exp().tolist()
  steps=files[a]
  env=envs[a]
  r=next(r for r in plan['validation'] if k==r['key'])
  assert c['cases']<80 and (a,k,g) not in out and sha(E/(a+'.zip'))==hashes[a]
  c['cases']+=1
  e=Episode(env,r,g,a+'_'+k+'_'+g,False)
  assert e.epoch==c['cases']
  pair=(env.case,env.noise_seed,env.state.p,env.goal)
  same(pairs.setdefault(k,pair),pair)
  same(first.setdefault((k,g),(digest(e.obs),e.epoch)),(digest(e.obs),e.epoch))
  angles=[]
  while e.n<300:
   budget()
   x=e.x()
   assert not pol.training and not th.is_grad_enabled() and not hasattr(pol,'optimizer')
   assert allowed(c,e.n) and not e.reason
   c['attempt']+=1
   event('inference',id=e.id,n=e.n+1)
   raw,val,lp=pol(th.from_numpy(x[None]),deterministic=True)
   finite(val,lp)
   mu=raw[0].numpy()
   prev=env.state
   _,term,trunc,_=e.step(c,x,mu,mu)
   y=angles_for(prev.p[2],prev.v[2],p.decode(np.clip(mu,-1,1))[2],env.last_ticks,angles)
   assert abs(y-env.state.p[2])<1e-12 and not trunc
   if term:break
  assert e.n==300 or e.reason
  rec=e.close(None if e.reason else 'cutoff')
  out[a,k,g]=detail(e,rec,angles)
  completed.append(e.n)
  watch()
 for a in 'AB':
  arm='eval_'+a
  files[a].close()
  assert fingerprint(policies[a].state_dict())==fps[a]==fingerprint(checkpoint(E/(a+'.zip'),hashes[a]))
  assert counts[a]['cases']==80 and counts[a]['eval']==counts[a]['attempt']
  event('eval_end',policy=fps[a],counts=counts[a])
 assert len(out)==160 and lock()==locked
 save(F/'episodes.json',list(out.values()))
 save(F/'summary.json',dict(counts=counts,levels=summary(out),duration=elapsed()-start,fps=fps,optimizer=0,training=0,rollout=0,new_checkpoints=0))
 assert check()==(read(N/'pins.json'),(N/'brief.txt').read_text())
 watch()
 print(counts,resources())
if __name__=='__main__':
 try:main()
 except BaseException as err:
  v=dict(reason=str(err),counts=counts,usage=resources(),completed=completed,policy={})
  if start is not None:
   for a in 'AB':
    v['policy'][a]=[fingerprint(policies[a].state_dict()),fps[a],sha(E/(a+'.zip'))]
  save(F/'stop.json',v)
  raise
