from pilot import *
import pytest
from decimal import Decimal as Dec
def test_split():
 train,ev=plan['train'],plan['eval']
 assert len(ev)==len({t['key'] for t in ev})==16
 assert len({tuple(t['start']) for t in ev})==8
 assert {(t['x'],t['y'],t['deg']) for t in ev}==set(itertools.product([-.05,.05],[-.1,.1],[-10,-5,5,10]))
 assert {tuple(t['start']) for t in train}.isdisjoint({tuple(t['start']) for t in ev})
 assert all(abs(t['deg'])<10 and t['deg'] not in (-5,5) and t['x']==t['y']==0 and t['seed']==11 for t in train)
 assert all(set(t['group'] for t in train[i:i+4])==set(groups) for i in range(0,len(train),4))
 for r in train[:4]+ev:
  x,y=r['x'],r['y']
  assert r['start']==[-.95,y,math.radians(r['deg'])] and r['goal']==[.95,y]
  for g in groups:
   b=box(r,g)
   p.validate(r['start'],r['goal'],b)
   if g=='empty':
    assert b is None
    continue
   assert segment(r['start'],r['goal'],b)[0] is not None
   assert abs(b.xmin-x+.1)<1e-15 and abs(b.xmax-x-.1)<1e-15
   assert (b.ymin==-3.8 if g=='bottom' else abs(b.ymin-y+.12)<1e-15)
   assert (b.ymax==3.8 if g=='top' else abs(b.ymax-y-.12)<1e-15)
   for sign in [-1,1]:
    route=[r['start'],[-.95,y+sign*.7],[.95,y+sign*.7],r['goal']]
    assert all(segment(a,z,b)[1]>=Dec('.10') for a,z in zip(route,route[1:]))==(g=='mid' or (g=='top')==(sign==-1))
def test_resets():
 rows=[dict(plan['train'][i],key='fixture'+str(i)) for i in range(2)]
 register(rows)
 env=p.Proxy()
 c=init_counts()
 zero=np.zeros(3,'f')
 for r in rows:
  obs=[]
  for g in groups:
   e=Episode(env,r,g,g,False,g!='empty')
   x=e.x()
   obs.append(x.tobytes())
   assert e.obs[72:].tobytes()==x[72:].tobytes()
   assert (e.obs.tobytes()==x.tobytes())==(g=='empty')
   e.step(c,x,zero,zero)
   assert e.obs[72:].tobytes()==e.x()[72:].tobytes()
   if g=='empty':sig=e.x().tobytes()
   else:
    same(sig,e.x().tobytes())
    with pytest.raises(AssertionError):identity(env,r,'empty')
   assert e.close('cutoff')['censored']
   if g=='empty':
    with pytest.raises(AssertionError):identity(env,r,'top')
 with pytest.raises(AssertionError):same('a','b')
 assert len(set(obs))==1
 assert len({p.measure(t['seed'],t['key'],10,p.ZERO)[0] for t in plan['eval']})==16
def test_contact():
 r=dict(plan['train'][0],key='fixed',deg=0,start=[-.95,0.,0.])
 register([r])
 env=p.Proxy()
 c=init_counts()
 a=np.array([1.,0.,0.],'f')
 for g in ['top','bottom']:
  e=Episode(env,r,g,g,True)
  for i in range(28):e.step(c,e.x(),a,a)
  assert e.reason=='collision' and e.close()['gap']==0
def test_scan():
 a=np.full(360,np.inf)
 with pytest.raises(ValueError):p.sectors(p.ANGLES,a,(.1,8.))
 a[3]=8.
 assert np.all(p.sectors(p.ANGLES,a,(.1,8.))[0]==1)
def test_labels():
 def label(x):
  points=[(Dec(str(k)),Dec(0)) for k in [0,*x]]
  rows=[(i,a,b,1,False,Dec('.1')) for i,(a,b) in enumerate(zip(points,points[1:]),1)]
  return classify(rows,(.95,0),'cutoff',[0,.15,0,1])
 r=label([.35,.39,.64,.8])
 assert r['clean_zone'] and r['pass_tick']==2 and not r['goal']
 assert not label([.39,.64,.8,.38])['clean']
 assert not label([.39,.63])['clean']
def test_kl_grad():
 assert kl_test(th.tensor([.3]))[1] and not kl_test(th.tensor([.1]))[1]
 v=th.tensor([3.],requires_grad=True)
 (v*v).sum().backward()
 a,b=gradients([v])
 assert a==6 and .4999<b<=.500001 and v.item()==3
 v.grad.fill_(float('nan'))
 with pytest.raises(RuntimeError):gradients([v])
def test_bootstrap():
 v=lambda s:s[0]
 assert bootstrap(-15,True,False,None,v)==-15
 assert bootstrap(1,False,True,[3],v)==1+.995*3
 assert bootstrap(1,False,False,None,v)==1
 from stable_baselines3.common.buffers import RolloutBuffer
 env=p.Proxy()
 b=RolloutBuffer(2,env.observation_space,env.action_space,device='cpu',gamma=.995,gae_lambda=.95)
 b.rewards[:,0]=[1,2]
 b.episode_starts[:,0]=[True,True]
 b.compute_returns_and_advantage(th.tensor([4.]),np.array([False]))
 assert np.allclose(b.returns[:,0],[1,2+.995*4])
def test_limits():
 for k,n in [('train',20480),('eval',48000),('attempt',3200),('adam',3200),('cases',160)]:
  c={k:n-1}
  reserve(c,k,n)
  with pytest.raises(AssertionError):reserve(c,k,n)
 for train in [True,False]:
  with pytest.raises(AssertionError):guard(init_counts(),train,1200 if train else 300)
def test_gate():
 for g in forces:
  a=[dict(group=g,id=i,steps=12,reason='collision',clean=False,verified=True) for i in range(8)]
  assert gate(a)[1] and not gate(a[:-1])[1]
  for mod in [dict(steps=0),dict(reason='collection'),dict(verified=False),dict(clean=True,reason='horizon')]:
   assert not gate(a[:-1]+[dict(a[-1],**mod)])[1]
def test_summary():
 data={(arm,r['key'],g):dict(clean=False,clean_zone=False,zone=None,reason='cutoff',gap=.2) for arm in ['last','F','swap'] for r in plan['eval'] for g in (forces if arm=='swap' else groups)}
 for (a,k,g),row in data.items():
  if a=='last':row.update(zone=1,clean=g!='empty',clean_zone=g!='empty')
 assert summary(data)['signal'] and summary(data)['drop']==32
 data['last','ev01','top']['reason']='collision'
 assert not summary(data)['signal']
