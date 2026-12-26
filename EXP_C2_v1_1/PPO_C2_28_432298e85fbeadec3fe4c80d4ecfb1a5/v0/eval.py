import sys,os,time,json,math,hashlib,zipfile,io,resource,itertools,random,gc,ast
from pathlib import Path
root=Path(__file__).resolve().parent.parent
sys.path[:0]=[str(root),str(root/'round1')]
from pins import *
assert root==H and sys.executable==str(py) and sys.flags.isolated and sys.dont_write_bytecode
lock=Path(os.environ['LOCK'])
assert sha(lock)==os.environ['LOCK_SHA']
cfg=json.loads(lock.read_text())
for f,h in {**cfg['files'],**cfg.get('prep',{})}.items():assert sha(Path(f))==h
audit_pins()
assert all(sha(H/'round1'/n)==sha(W/n) for n in ['proxy.py','geometry.py','metrics.py','fixtures.json'])
assert sha(H/'scenes.json')==sha(W.parent/'scenes.json')
import numpy as np
import torch as th
th.set_num_threads(1)
th.set_num_interop_threads(1)
th.set_grad_enabled(False)
import stable_baselines3 as sb
from stable_baselines3.common.policies import ActorCriticPolicy
import proxy as p,geometry,metrics
from geometry import Box,segment
from metrics import classify
for mod in (p,geometry,metrics):assert Path(mod.__file__)==H/'round1'/Path(mod.__file__).name
assert Path(sb.__file__).resolve()==R/'.venv/lib/python3.12/site-packages/stable_baselines3/__init__.py'
assert sb.__version__=='2.7.0' and th.version.cuda is None and th.get_num_threads()==th.get_num_interop_threads()==1
assert os.sched_getaffinity(0)=={3}
plan=json.loads((H/'config.json').read_text())
forces=['top','bottom','C1_top','C1_bottom']
test=sys.argv[1]=='prep'
origin=float(os.environ['ORIGIN'])
arm='eval_B'
std=None
cap=12000
def budget():
 assert elapsed()<920 and elapsed()-origin<float(os.environ['LIMIT'])-3
 assert resource.getrusage(resource.RUSAGE_SELF).ru_maxrss<1350*1024
 free,ino,_=disk(O)
 assert free>=1084*Mi and ino>=10000
def event(kind,**kw):
 if not test:events.write(encode(dict(kind=kind,arm=arm,elapsed=elapsed(),**kw))+'\n')
def guard(c,train,t):
 budget()
 assert not train and 0<=t<300 and 1<=c['cases']<=40 and c['eval']<cap and c['issued']==c['eval']+1
 c['eval']+=1
def before(c,n):
 budget()
 assert 1<=c['cases']<=40 and c['issued']==c['eval']<cap and 0<=n<300
 c['issued']+=1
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
def checkpoint(file,h):
 assert sha(file)==h
 with zipfile.ZipFile(file) as z:
  assert z.testzip() is None
  return th.load(io.BytesIO(z.read('policy.pth')),map_location='cpu',weights_only=True)
def noise(r,t):
 return digest(np.array(p.measure(2811,r['key'],t,p.ZERO)[0]))
def cases():
 assert plan['order']==['empty','C1_top','C1_bottom','top','bottom']
 rows=plan['validation']
 assert len(rows)==8 and len({tuple(r['start']) for r in rows})==4
 for i,(x,y,d) in enumerate(itertools.product([-.015,.015],[-.035,.035],[-6.5,6.5])):
  r=rows[i]
  assert (r['x'],r['y'],r['deg'],r['key'],r['seed'])==(x,y,d,'v28_'+str(i),2811)
  assert r['start']==[-.95,y,math.radians(d)] and r['goal']==[.95,y] and r['boxes']['empty'] is None
  assert set(r['boxes'])==set(plan['order'])
  for g in plan['order']:
   b=box(r,g)
   geometry.validate(r['start'],r['goal'],b)
   if b:
    a,c,l,u=r['boxes'][g]
    h=-.2 if g.startswith('C1') else -.28
    assert (a,c)==(round(x-.1,3),round(x+.1,3))
    assert (l,u)==((round(y-h,3),3.8) if g.endswith('top') else (-3.8,round(y+h,3)))
    hit,gap=segment(r['start'],r['goal'],b)
    assert (hit is None)==(h==-.28) and abs(float(gap)+h+.23)<1e-12
 register(rows)
 return rows
def fixture(rows):
 # Không gọi reset, step hoặc policy trong pha kiểm.
 env=p.Proxy()
 assert env.observation_space.shape==(81,) and env.action_space.shape==(3,)
 assert np.array_equal(p.V,[.25,.2,.8]) and np.array_equal(p.A,[.5,.5,1])
 assert plan['schema']==json.loads((S/'config.json').read_text())['schema']['steps']
 src=Path(__file__).read_text()
 old=(S/'v0/experiment.py').read_text()
 for a,b in [('def digest','def init('),('def checkpoint','def train(')]:
  assert old[old.index(a):old.index(b)] in src
 assert 'pol(th.from_numpy(x[None]),deterministic=True)' in src and 'e.step(c,x,mu,mu)' in src
 assert sha(B)==BH
 with zipfile.ZipFile(B) as z:
  assert z.testzip() is None and z.namelist().count('policy.pth')==1
  assert z.read('_stable_baselines3_version').decode().strip()=='2.7.0'
 from decimal import Decimal as DD
 def point(x):return (DD(x),DD('0'))
 rr=[(i,point(a),point(b),1,False,DD('.10')) for i,(a,b) in enumerate([('0','.33'),('.33','.34'),('.34','.59'),('.59','.8')],1)]
 v=classify(rr,(.95,0),'cutoff',[-.1,.1,-3.8,-.28])
 assert v['clean_zone'] and [v[k] for k in ('pass_tick','advance_tick','zone')]==[2,3,4] and not v['goal']
 assert not classify(rr+[(5,point('.8'),point('.33'),1,False,DD('.10'))],(.95,0),'cutoff',[-.1,.1,-3.8,-.28])['clean']
 assert p.finish(True,False,False,False,10)==('collision',True,False) and p.finish(False,False,False,True,1000)==('stuck',True,False) and p.finish(False,False,False,False,3000)==(None,False,False)
 for n,tot,count in ((300,200,1),(1,12000,40),(0,0,41)):
  try:before(dict(issued=tot,eval=tot,cases=count),n)
  except AssertionError:pass
  else:raise AssertionError('quota')
 table={r['key']:[noise(r,t) for t in range(10,3001,10)] for r in rows}
 assert len(set(itertools.chain(*table.values())))==2400
 put(O/('prep_'+cfg['version']+'_noise.json'),table)
 put(O/('prep_'+cfg['version']+'_env.json'),dict(python=sys.version,torch=th.__version__,numpy=np.__version__,sb3=sb.__version__,gym=p.gym.__version__,threads=[th.get_num_threads(),th.get_num_interop_threads()],system=system(),usage=usage()))
 print('8 x 5, 2400 mốc nhiễu, metric, pin, quota, nguồn và shape đạt. 0 reset, 0 action, 0 inference.')
def describe(e,rec):
 r=e.r
 s=e.env.state
 xy=np.array([tuple(map(float,z[2])) for z in e.rows])
 x,y=xy.T
 delta=y-r['y']
 a=-1 if e.g.endswith('top') else 1
 def at(z):
  ix=np.flatnonzero(x>=z)
  if len(ix):return [int(ix[0])+1,float(delta[ix[0]])]
 j=int(np.argmax(x))
 k=int(np.argmin([float(q[-1]) for q in e.rows]))
 gap=e.rows[k][-1]
 repeat=dict(front=at(r['x']-.1),center=at(r['x']),rear=at(r['x']+.1),y_at_gap=float(delta[k]),tick_gap=k+1,max_progress=float(x[j]+.95),end_progress=float(x[-1]+.95),end_y=float(delta[-1]),best_signed_lateral=float(max(a*delta)) if e.g!='empty' else None,hold_events=s.diag.events,pose=s.p)
 return dict(**rec,**repeat)
def summary(records):
 assert len(records)==40 and len(set(r['id'] for r in records))==40
 groups={}
 for g in plan['order']:
  rs=[r for r in records if r['group']==g]
  assert len(rs)==8
  groups[g]=dict(steps=sum(r['steps'] for r in rs),gap=min(r['gap'] for r in rs),**{k:sum(r[k] is not None for r in rs) for k in ('pass_tick','advance_tick','zone')},**{k:sum(r[k] for r in rs) for k in ('clean','clean_zone','goal','returned')},**{k:sum(r['reason']==k for r in rs) for k in ('collision','OOB','stuck','cutoff')})
 levels={}
 def wins(g):
  return {r['key'] for r in records if r['group']==g and (r['zone'] is not None if g=='empty' else r['clean_zone'])}
 for prefix,h in [('', '-0.28'),('C1_', '-0.20')]:
  top,bot=prefix+'top',prefix+'bottom'
  bad=sum(groups[g][k] for g in ('empty',top,bot) for k in ('collision','OOB'))
  both=sorted(wins(top)&wins(bot))
  levels[h]=dict(top=sorted(wins(top)),bottom=sorted(wins(bot)),both=both,bad=bad,threshold=len(wins('empty'))==len(wins(top))==8 and len(both)>=6 and bad==0)
 ea,c1=wins('bottom'),wins('C1_bottom')
 keys={r['key'] for r in records}
 return dict(groups=groups,levels=levels,bottom_pairs=[sorted(x) for x in (ea&c1,ea-c1,c1-ea,keys-(ea|c1))],records=records)
def run(rows):
 global std,events,steps
 assert lock==O/'eval.lock'
 env=p.Proxy()
 table=json.loads((O/('prep_'+cfg['version']+'_noise.json')).read_text())
 assert len(table)==8
 pol=ActorCriticPolicy(env.observation_space,env.action_space,lambda _:plan['ppo']['learning_rate'],**plan['ppo']['policy_kwargs'])
 assert not pol.optimizer.state
 del pol.optimizer
 pol.set_training_mode(False)
 pol.requires_grad_(False)
 assert not th.is_grad_enabled() and not pol.training and not hasattr(pol,'optimizer')
 audit_pins()
 state=checkpoint(B,BH)
 pol.load_state_dict(state,strict=True)
 std=pol.log_std.exp().tolist()
 sig=fingerprint(state)
 assert sig==fingerprint(pol.state_dict())
 assert type(pol.action_dist) is sb.common.distributions.DiagGaussianDistribution and not pol.squash_output
 assert tuple(pol.action_net.weight.shape)==(3,64) and tuple(pol.mlp_extractor.policy_net[0].weight.shape)==(64,81)
 def frozen():
  assert all(not t.requires_grad and t.grad is None for t in pol.parameters())
  assert not any(m.training for m in pol.modules()) and not th.is_grad_enabled()
  assert sig==fingerprint(pol.state_dict()) and sha(B)==BH
 frozen()
 assert sha(lock)==os.environ['LOCK_SHA']
 c=dict(init_counts(),issued=0)
 paired={}
 out=[]
 seen=set()
 rate=1.269346*Mi/1000
 with (O/'events.jsonl').open('x',buffering=1) as events,(O/'B_eval.jsonl').open('x',buffering=1) as steps,(O/'rng.jsonl').open('x',buffering=1) as rng:
  event('eval_start',policy=sig,sha=BH,std=std)
  event('pre',disk=room([R,R/'evidence',H,H/'tmp',O]),usage=usage(),system=system(),forecast=59.232)
  start_bytes=usage()[0]
  try:
   for r in rows:
    k=r['key']
    start=c['eval']
    prev=usage()[0]
    for g in plan['order']:
     budget()
     frozen()
     assert c['cases']==len(out)<40 and c['eval']==c['issued']<cap and (k,g) not in seen
     seen.add((k,g))
     c['cases']+=1
     e=Episode(env,r,g,'B_'+k+'_'+g,False)
     pair=(k,env.noise_seed,env.state.p,env.goal)
     same(paired.setdefault(k,pair),pair)
     assert env.state.epoch==c['cases'] and env.state.diag.longest==0 and env.state.diag.start is None
     while e.n<300:
      before(c,e.n)
      x=e.x()
      raw,_,_=pol(th.from_numpy(x[None]),deterministic=True)
      mu=raw[0].numpy()
      _,term,trunc,_=e.step(c,x,mu,mu)
      t=env.state.tick
      h=noise(r,t)
      assert h==table[k][e.n-1]
      rng.write(encode([e.id,t,h])+'\n')
      if term or trunc:break
     assert e.reason or e.n==300
     rec=e.close(None if e.reason else 'cutoff')
     out.append(dict(key=k,**describe(e,rec)))
     n=c['eval']-start
     here=usage()
     free,ino,_=disk(O)
     rate=max(rate,(here[0]-prev)/n)
     remain=(40-len(out))*300*rate+32*Mi
     assert max(here)+remain<200*Mi and free-remain>=1024*Mi
     event('capacity',phase='eval',index=k,group=g,steps=n,bytes_since=here[0]-prev,MiB_per_k=(here[0]-prev)*1000/Mi/n,remaining=remain,usage=here,free=free,inodes=ino,rss=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,wall=time.time())
    print(k,c,elapsed(),usage(),remain,flush=True)
   assert len(paired)==8 and len(seen)==c['cases']==40 and c['eval']==c['issued']==sum(r['steps'] for r in out)<=12000
   frozen()
   result=summary(out)
   event('result',decision=result['levels'],counts=c,policy=sig,sha=BH)
   put(O/'summary.json',dict(**result,counts=c,policy=sig,lock=sha(lock),rate_peak=rate,total_bytes=usage()[0]-start_bytes))
  finally:
   event('exit_counts',counts=c,seconds=elapsed()-origin)
budget()
rows=cases()
if test:fixture(rows)
else:run(rows)
budget()
