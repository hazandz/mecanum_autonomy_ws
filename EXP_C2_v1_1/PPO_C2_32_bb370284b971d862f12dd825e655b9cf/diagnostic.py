import sys,signal,os,io,zipfile,math,itertools,time,ast
from pathlib import Path
from decimal import Decimal as Dec
sys.path.insert(0,str(Path(__file__).resolve().parent))
from check import *
start=elapsed()
test=sys.argv[1]=='test'
tag=sys.argv[2] if test else 'run'
assert test or sys.argv[1:] == ['run']
assert start<360 and len(os.sched_getaffinity(0))==1
plan=read(N/'config.json')
limit=360 if test else min(720,start+360)
counts=dict(main=0,extra=0,resets=0,completed=0,closed=0)
trace=E/'E_CONT_eval.jsonl'
monitor=(E/(tag+'.monitor')).open('x',buffering=1)
def capacity(u,forecast):
 return (u['rss']<1480*1024 and u['ram']>1700000 and u['inodes']>=10000 and
         u['free']>=1124*M and max(u['allocated'],u['size'])+forecast+22*M<100*M and u['elapsed']<limit-2)
def watch(*args):
 global last_watch
 last_watch=elapsed()
 u=usage()
 n=counts['completed']
 size=trace.stat().st_size if trace.exists() else 0
 rate=size/max(n,1)
 forecast=(15200-n)*max(1900,rate)
 projected=(elapsed()-loop_start)*(15200-n)/n if n>=500 else 0
 monitor.write(encode(dict(**u,**counts,trace=size,rate=rate,remaining=forecast,seconds_left_est=projected))+'\n')
 assert capacity(u,forecast) and size<=28*M and elapsed()+projected<limit-2
 assert not Path('/proc/self/task/%s/children'%os.getpid()).read_text().strip()
def budget():
 assert elapsed()<limit-2
 assert resource.getrusage(0).ru_maxrss<1480*1024
 s=os.statvfs(R)
 assert s.f_bavail*s.f_frsize>1124*M and s.f_favail>=10000
assert usage()['free']>=1224*M
watch()
def watchdog(*args):
 budget()
 if elapsed()-last_watch>1:watch()
signal.signal(signal.SIGALRM,watchdog)
signal.setitimer(signal.ITIMER_REAL,2,2)
assert check()==read(N/'pins.json')
locked=lock()
if not test:
 assert locked==read(E/'test1.lock')
 assert (E/'test1.log').read_text().strip().endswith('OK')
 assert not trace.exists()
save(E/(tag+'.lock'),locked)
sys.path.insert(0,str(S/'round1'))
import numpy as np
import torch as th
th.set_num_threads(1)
th.set_num_interop_threads(1)
th.use_deterministic_algorithms(True)
import stable_baselines3 as sb
import proxy as p,geometry,metrics
from geometry import Box,segment
from metrics import classify
for mod in [p,geometry,metrics]:assert Path(mod.__file__)==S/'round1'/Path(mod.__file__).name
assert Path(sb.__file__).resolve()==R/'.venv/lib/python3.12/site-packages/stable_baselines3/__init__.py'
assert sb.__version__=='2.7.0' and th.__version__=='2.7.1+cpu' and np.__version__=='1.26.4'
assert th.get_num_threads()==th.get_num_interop_threads()==len(list(Path('/proc/self/task').iterdir()))==1
arm='eval_E_CONT'
forces=['top','bottom','C1_top','C1_bottom']
def event(kind,**kw):
 events.write(encode(dict(kind=kind,arm=arm,elapsed=elapsed(),**kw))+'\n')
def more(g,n,reason):
 return reason is None and n<(500 if g.endswith('bottom') else 300)
def reserve(c,g,n,reason):
 assert more(g,n,reason) and c['main']+c['extra']==c['completed']<15200
 k='main' if n<300 else 'extra'
 assert c[k]<(12000 if n<300 else 3200)
 c[k]+=1
def guard(c,train,t):
 assert not train and c['main']+c['extra']==c['completed']+1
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
def snapshot(e,horizon):
 s=e.env.state
 rec=e.close(e.reason is None and 'cutoff' or None)
 approach=next((t for t,_,(x,y),*rest in e.rows if x-Dec(str(e.r['x']))>=Dec('-.50')),None)
 if rec['pass_tick']:assert approach and approach<=rec['pass_tick']
 rec.update(approach=approach,key=e.r['key'],horizon=horizon,epoch=s.epoch,pose=s.p,velocity=s.v,issued=s.issued,measured=s.measured,progress=1.9-s.distance,obs=digest(e.obs))
 event('snapshot',**rec)
 return rec
def result(primary,extended):
 keys={r['key'] for r in plan['validation']}
 assert len(primary)==40 and len(keys)==8
 assert set(extended)=={(k,g) for (k,g),v in primary.items() if g.endswith('bottom') and v['reason']=='cutoff'}
 wins={g:{k for k in keys if primary[k,g]['zone' if g=='empty' else 'clean_zone']} for g in plan['order']}
 levels={};conv=[];suitable=[]
 for prefix in ['C1_','']:
  t,b=prefix+'top',prefix+'bottom'
  both=wins[t]&wins[b]
  bad=sum(primary[k,g]['reason'] in ('collision','OOB') for k in keys for g in ['empty',t,b])
  ready={k for k in keys if (k,b) in extended and primary[k,b]['clean'] and primary[k,b]['zone'] is None}
  success={k for k in ready if extended[k,b]['clean_zone']}
  conv.append(success);suitable.append(len(ready))
  levels[prefix or 'easy']=dict(both=sorted(both),bad=bad,ok=len(wins['empty'])==len(wins[t])==8 and len(both)>=6 and not bad,eligible=sorted(ready),converted=sorted(success))
 joint=conv[0]&conv[1]
 verdict='SUPPORT' if min(map(len,conv))>=6 else 'NOT_SUPPORTED' if suitable==[8,8] and max(map(len,conv))<=2 else 'INCOMPLETE'
 return dict(wins={g:sorted(s) for g,s in wins.items()},levels=levels,intersection=sorted(joint),consistent=len(joint)>=6,verdict=verdict)
def fixtures():
 a=plan['validation']
 assert plan['order']==['empty','C1_top','C1_bottom','top','bottom']
 assert len(a)==8 and len(set(tuple(r['start']) for r in a))==4
 for i,(x,y,z) in enumerate(itertools.product([-.018,.018],[-.03,.03],[-7.5,7.5])):
  r=a[i]
  assert r==dict(read(S/'config.json')['validation'][i],key='v32_'+str(i),seed=3216)
  assert r['start']==[-.95,y,math.radians(z)] and r['goal']==[.95,y] and r['x']==x
  for prefix,h in [('C1_',-.2),('',-.28)]:
   ab=[round(x-.1,3),round(x+.1,3)]
   assert r['boxes'][prefix+'top']==ab+[round(y-h,3),3.8]
   assert r['boxes'][prefix+'bottom']==ab+[-3.8,round(y+h,3)]
 assert len({(r['key'],g) for r in a for g in plan['order']})==40
 for g in plan['order']:
  assert not more(g,4,'stuck') and not more(g,300,'goal') and not more(g,500,None)
  assert more(g,299,None) and more(g,300,None)==g.endswith('bottom')
  state=[1,3216,0];rows=[];snap=None
  while more(g,len(rows),None):
   state[2]+=10;rows.append(tuple(state))
   if len(rows)==300:snap=tuple(rows)
  assert snap==tuple(rows[:300]) and all(r==(1,3216,10*i) for i,r in enumerate(rows,1))
  assert len(rows)==(500 if g.endswith('bottom') else 300)
 def reject(fn):
  try:fn()
  except AssertionError:return
  raise AssertionError
 for n,m,k in [(300,0,3200),(299,12000,0),(499,12000,3200)]:
  reject(lambda:reserve(dict(main=m,extra=k,completed=m+k),'bottom',n,None))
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
 assert capacity(usage(),28*M)
 for k,v in [('free',1024*M),('inodes',9999),('allocated',88*M),('rss',1500*1024),('elapsed',limit)]:
  assert not capacity(dict(usage(),**{k:v}),28*M)
 source=Path(__file__).read_text()
 calls=[ast.unparse(x.func) for x in ast.walk(ast.parse(source)) if isinstance(x,ast.Call)]
 assert calls.count('pol')==calls.count('env.step')==calls.count('env.reset')==1
 assert not any(x.endswith(('.train','.learn','.predict','.save','.backward','.Adam','.collect_rollouts')) for x in calls)
 assert len(plan['schema'].split())==21 and 'steps.write(encode([' in source
 assert source.index('reserve(counts,')<source.index('lp=pol(')<source.index('e.step(counts,')
 primary={};extended={}
 for r in a:
  k=r['key']
  for g in plan['order']:
   b=g.endswith('bottom')
   primary[k,g]=dict(reason='cutoff',clean=True,zone=None if b else 1,clean_zone=not b)
   if b:extended[k,g]=dict(clean_zone=False)
 assert result(primary,extended)['verdict']=='NOT_SUPPORTED'
 for i in range(6):extended['v32_'+str(i),'bottom']['clean_zone']=True
 assert result(primary,extended)['verdict']=='INCOMPLETE'
 for i in range(6):extended['v32_'+str(i),'C1_bottom']['clean_zone']=True
 q=result(primary,extended)
 assert q['consistent'] and q['verdict']=='SUPPORT' and not any(v['ok'] for v in q['levels'].values())
 extended.pop(('v32_7','bottom'))
 reject(lambda:result(primary,extended))
 assert lock()==locked
 watch()
 print('OK')
def stats(e):
 arr=np.array(e.actions)
 return dict(mean=arr.mean(0).tolist(),abs_mean=np.abs(arr).mean(0).tolist(),peak=np.abs(arr).max(0).tolist(),end=arr[-1].tolist())
@th.no_grad()
def evaluate():
 global std,loop_start
 path=D/'E_CONT.zip'
 h=plan['checkpoint']
 state=checkpoint(path,h)
 assert fingerprint(state)==plan['policy']
 env=p.Proxy()
 pol=sb.common.policies.ActorCriticPolicy(env.observation_space,env.action_space,lambda _:0.,optimizer_class=lambda *a,**kw:None,**read(S/'config.json')['ppo']['policy_kwargs'])
 assert pol.optimizer is None and pol.activation_fn is th.nn.Tanh and not pol.use_sde
 del pol.optimizer
 for mod in pol.modules():mod.training=False
 pol.load_state_dict(state,strict=True)
 pol.requires_grad_(False)
 std=pol.log_std.exp().tolist()
 assert fingerprint(pol.state_dict())==plan['policy'] and not th.is_grad_enabled()
 event('eval_start',policy=fingerprint(state),sha=h,std=std,threads=len(list(Path('/proc/self/task').iterdir())),affinity=list(os.sched_getaffinity(0)),sb3=sb.__version__,torch=th.__version__,numpy=np.__version__,lock=sha(E/'run.lock'),schema='raw clipped target issued measured velocity')
 register(plan['validation'])
 primary={};extended={};paired={}
 assert lock()==read(E/'run.lock')==read(E/'test1.lock') and check()==read(N/'pins.json')
 assert usage()['free']>=1224*M
 loop_start=elapsed()
 for r in plan['validation']:
  k=r['key']
  for g in plan['order']:
   assert (k,g) not in primary and counts['resets']<40 and sha(path)==h
   counts['resets']+=1
   e=Episode(env,r,g,'E_CONT_'+k+'_'+g,False)
   e.actions=[]
   assert e.epoch==counts['resets']
   pair=(env.case,env.noise_seed,env.state.p,env.goal)
   same(paired.setdefault(k,pair),pair)
   for horizon in (300,500):
    if horizon==500:
     if not more(g,e.n,e.reason):break
     assert e.n==300 and env.state.tick==3000 and not env.state.done and e.epoch==env.state.epoch and digest(e.obs)==primary[k,g]['obs']
     assert len(e.rows)==3000 and env.noise_seed==3216 and env.case==k
    while e.n<horizon and more(g,e.n,e.reason):
     budget()
     x=e.x()
     assert not pol.training and not th.is_grad_enabled() and not hasattr(pol,'optimizer')
     reserve(counts,g,e.n,e.reason)
     raw,val,lp=pol(th.from_numpy(x[None]),deterministic=True)
     finite(val,lp)
     mu=raw[0].numpy()
     _,term,trunc,_=e.step(counts,x,mu,mu)
     counts['completed']+=1
     s=env.state
     e.actions.append([mu,np.clip(mu,-1,1),p.decode(np.clip(mu,-1,1)),s.issued,s.measured,s.v])
     assert not trunc
     if counts['completed']%500==0:watch()
     if term:break
    assert e.n==horizon or e.reason in ('goal','stuck','OOB','collision')
    rec=snapshot(e,horizon)
    event('actions',id=e.id,horizon=horizon,**stats(e))
    (primary if horizon==300 else extended)[k,g]=rec
   counts['closed']+=1
   watch()
 assert counts['resets']==counts['closed']==40 and counts['completed']==counts['main']+counts['extra']
 assert fingerprint(pol.state_dict())==fingerprint(state)==plan['policy'] and sha(path)==h
 event('eval_end',policy=fingerprint(pol.state_dict()),sha=sha(path),std=std,**counts)
 return result(primary,extended)
if test:
 fixtures()
else:
 try:
  with trace.open('x',buffering=1) as steps,(E/'events.jsonl').open('x',buffering=1) as events:
   summary=evaluate()
  watch()
  assert lock()==locked
  save(E/'summary.json',dict(**summary,**counts,time=elapsed()-start,usage=usage(),training=0,optimizer=0,adam=0,rollout=0,new_checkpoints=0))
 finally:
  signal.setitimer(signal.ITIMER_REAL,0)
  print(encode(dict(**counts,usage=usage(),duration=elapsed()-start)))
