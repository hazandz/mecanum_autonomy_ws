import time,os,sys
def elapsed():
 return max(time.clock_gettime(time.CLOCK_BOOTTIME)-95515.,time.monotonic()-92823.)
def guard(reserve=0):
 assert 0<elapsed()<1800-max(570,reserve),elapsed()
 if 'resource' in globals():assert resource.getrusage(resource.RUSAGE_SELF).ru_maxrss<2097152
 return True
guard()
from pathlib import Path
import sys, os, json, math, random, hashlib, time, resource, shutil, pickle, inspect
from collections import Counter
from decimal import Decimal, localcontext
from time import monotonic as now
W=Path(__file__).resolve().parent
C=W/'C'/'round2'
F=Path(os.environ['TMPDIR']).parent
sys.path.insert(0,str(W))
sys.path.insert(0,str(C))
H=Path(os.environ['E'])/'round1'
import observe
import proxy as p
import numpy as np
import torch as th
import stable_baselines3 as sb
from stable_baselines3.common.callbacks import BaseCallback
from stable_baselines3.common.vec_env import DummyVecEnv
from stable_baselines3.common.distributions import DiagGaussianDistribution
th.set_num_threads(1)
th.set_num_interop_threads(1)
th.use_deterministic_algorithms(True)
assert __debug__ and th.get_num_threads()==th.get_num_interop_threads()==1
assert p.__file__==str(C/'proxy.py')
for m,v in [(np,'1.26.4'),(th,'2.7.1+cpu'),(sb,'2.7.0'),(p.gym,'1.2.0')]:
    assert m.__version__==v and Path(m.__file__).resolve().is_relative_to(Path(sys.prefix))
    print(m.__file__,v)
def convert(x):
    if isinstance(x,(np.ndarray,np.generic)):return x.tolist()
    raise TypeError(type(x))
def js(x):return json.dumps(x,ensure_ascii=False,allow_nan=False,default=convert,separators=(',',':'))
def save(path,x):
    guard(60)
    assert path.resolve()==path and path.is_relative_to(F)
    with path.open('x') as f:print(js(x),file=f)
def read(path):return json.loads(path.read_text())
def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def finite(*xs):
    for x in xs:assert np.isfinite(x).all()
def eq(a,b):np.testing.assert_array_equal(a,b)
def rng(i,j=0):return np.random.default_rng([11,i,j])
def seed(i,j):return int(rng(i,j).integers(1000000,2**32))
def make(vec):
    cfg=read(F/'ppo.json')
    cfg['policy_kwargs'].update(activation_fn=th.nn.Tanh,optimizer_class=th.optim.Adam)
    m=sb.PPO('MlpPolicy',vec,**cfg)
    q=m.policy
    assert isinstance(q.action_dist,DiagGaussianDistribution) and not q.squash_output
    assert m.get_vec_normalize_env() is None and m.n_envs==1 and m.seed==11
    assert m.gamma==.995 and m.n_steps==1024 and m.batch_size==64 and m.n_epochs==10
    assert m.lr_schedule(0)==m.lr_schedule(1)==.00003 and m.clip_range(0)==m.clip_range(1)==.2
    assert m.gae_lambda==.95 and m.normalize_advantage and not m.use_sde
    assert m.ent_coef==.001 and m.vf_coef==.5 and m.max_grad_norm==.5 and m.target_kl==.02
    assert isinstance(q.optimizer,th.optim.Adam) and m.device.type=='cpu'
    opt=q.optimizer.param_groups[0]
    assert opt['lr']==3e-5 and opt['betas']==(.9,.999) and opt['eps']==1e-5
    eq(q.log_std.detach().numpy(),np.full(3,-.7,'f'))
    print('Thiết lập',cfg,q,q.optimizer.defaults,inspect.signature(sb.PPO),inspect.signature(type(q)))
    for name in ['clip_range_vf','sde_sample_freq','rollout_buffer_class','rollout_buffer_kwargs','tensorboard_log','verbose','device','_stats_window_size']:
        print(name,getattr(m,name))
    for name in ['ortho_init','features_extractor','share_features_extractor','normalize_images','squash_output','action_dist']:
        print(name,getattr(q,name))
    return m

def bind(c):
    data=(tuple(c['pose']),tuple(c['goal']))
    assert p.CASES.setdefault(c['id'],data)==data
def check_obs(o):
    assert o.shape==(81,) and o.dtype==np.float32
    assert (np.abs(o)<=1).all() and (o[:73]>=0).all()
def velocity(old,target,n):
    with localcontext(prec=160):
        v=old
        for _ in range(n):
            v=tuple(float(min(Decimal(str(x))+d,max(Decimal(str(x))-d,Decimal(str(y)))))
                    for x,y,d in zip(v,target,[Decimal('.005'),Decimal('.005'),Decimal('.01')]))
        return v
def events(old,s,target):
    active=old.diag.active
    fast=old.diag.fast
    down=old.diag.down
    entries=[]
    for t,bad in s.diag.events[len(old.diag.events):]:
        v=velocity(old.v,target,t-old.tick)
        if 'nhanh' in active and 'nhanh' not in bad:down=t
        kind=None
        if not bad:
            kind='luôn chậm' if not fast else ('hạ tốc' if down is not None and t-down<=100 else 'chậm từ trước')
        entries.append(dict(t=t,bad=bad,v=v,entry='xa' in active and 'xa' not in bad,
                            lost=not active and bool(bad),kind=kind))
        active=bad
        fast=fast or 'nhanh' in bad
    return entries
def adjust(row,old,arm):
    assert arm in ('A','B')
    d=old.distance
    vx,vy,w=row['v']
    r0=row['info']['raw']
    finite(d,vx,vy,w,r0)
    assert d>=0 and row['health'] and row['tick']==old.tick+10
    assert r0==math.fsum(row['info']['parts'].values())
    b=0.
    assert arm=='A'
    reward=r0
    finite(reward)
    row.update(distance_start=d,r0=r0,b=b,pre_bootstrap=reward)
    return reward
class Adapter(p.gym.Env):
    def __init__(self,cases):
        self.inner=p.Proxy()
        self.action_space=self.inner.action_space
        self.observation_space=self.inner.observation_space
        self.cases=cases
        self.started=0
        self.steps=0
        self.reset_s=self.env_s=0.
        self.last=None
    def reset(self,*,seed=None,options=None):
        t=now()
        self.pending=True
        self.c=self.cases[self.started]
        guard()
        bind(self.c)
        if hasattr(self,'budget'):self.budget.note('reset',self.started,self.c)
        o,info=self.inner.reset(seed=self.c['noise'],options={'case':self.c['id']})
        check_obs(o)
        assert info=={'tick':0}
        eq(o[75:],np.zeros(6))
        reset_ok(self.inner,o,self.c)
        self.o=o.copy()
        self.reset_s+=now()-t
        return o,info
    def step(self,a):
        guard()
        e=self.inner
        old=e.state
        if self.pending:
            self.started+=1
            self.pending=False
        self.steps+=1
        assert self.steps<=1024 and guard()
        t=now()
        o,r,term,trunc,info=e.step(a)
        self.env_s+=now()-t
        self.last=record(e,old,self.o,a,o,r,term,trunc,info)
        r=adjust(self.last,old,self.budget.arm if hasattr(self,'budget') else 'A')
        self.o=o.copy()
        return o,r,term,trunc,info
def record(e,old,before,a,o,r,term,trunc,info):
    check_obs(o)
    s=e.state
    target=p.decode(a)
    assert s.tick==old.tick+10 and s.tick<=12000 and s.epoch==old.epoch
    assert s.done==(term or trunc) and not (term and trunc)
    assert trunc==(info['reason']=='horizon') and info['raw']==r==math.fsum(info['parts'].values())
    assert set(info)=={'raw','parts','reason','tick'} and info['tick']==s.tick
    eq(o[75:],np.r_[s.measured/p.V,s.issued/p.V].astype('f'))
    d=s.diag
    guard()
    return dict(case=e.case,seed=e.noise_seed,epoch=s.epoch,tick=s.tick,obs=before,action=a.copy(),
        target=target,issued=s.issued,measured=s.measured,v=s.v,pose=s.p,estimate=s.estimate,
        distance=s.distance,minimum=d.minimum,path=d.path,lateral=d.lateral,aligned=d.aligned,
        entries=d.entries,events=events(old,s,target),hold=d.start,longest=d.longest,bad=d.active,
        saturation=s.saturation,health=True,term=term,trunc=trunc,info=dict(info),next_obs=o.copy())
def confirm(row,obs,raw,nxt,rew,done,info):
    assert raw.shape==(3,) and raw.dtype==np.float32
    finite(raw)
    eq(row['obs'],obs)
    eq(row['action'],np.clip(raw,-1,1))
    assert done==(row['term'] or row['trunc'])
    assert info['TimeLimit.truncated']==row['trunc'] and ('terminal_observation' in info)==done
    assert all(info[k]==v for k,v in row['info'].items())
    assert rew==np.float32(row['pre_bootstrap'])
    eq(row['next_obs'],info['terminal_observation'] if done else nxt)
    if done:
        assert not np.shares_memory(info['terminal_observation'],nxt)
        check_obs(nxt)
        eq(nxt[75:],np.zeros(6))
        row['reset_obs']=nxt.copy()
    row['raw']=raw.copy()

def gae(rows,last):
    # Tái tính trên float32, độc lập với buffer SB3.
    acc=np.zeros(1,'f')
    v=np.array([last],'f')
    out=[]
    for row in reversed(rows):
        current=np.array([row['value']],'f')
        if row['term'] or row['trunc']:
            acc=np.zeros(1,'f')
            v=np.zeros(1,'f')
        reward=np.array([row.get('pre_bootstrap',row['info']['raw'])],'f')
        if row['trunc']:reward+=.995*np.array([row['final_value']],'f')
        acc=(reward+.995*v-current)+(.995*.95)*acc
        out.append([reward[0],acc[0],(acc+current)[0]])
        v=current
    result=np.array(out[::-1])
    finite(result)
    return result
def validate(rows,b,last):
    assert b.full and len(rows)==b.buffer_size and b.n_envs==1
    for key,field in [('observations','obs'),('actions','raw'),('log_probs','logp'),('values','value')]:
        eq(getattr(b,key)[:,0],np.array([r[field] for r in rows]))
    eq(b.episode_starts[:,0],[r['tick']==10 for r in rows])
    expected=gae(rows,last)
    actual=np.stack([b.rewards[:,0],b.advantages[:,0],b.returns[:,0]],axis=1)
    finite(actual)
    np.testing.assert_allclose(actual,expected,rtol=1e-6,atol=2e-6)
    return actual
def steps(m):
    state=m.policy.optimizer.state
    if not state:return 0
    assert len(state)==len(list(m.policy.parameters()))
    counts={int(v['step'].item()) for v in state.values()}
    assert len(counts)==1
    return counts.pop()
def total(rows):
    return {k:math.fsum(r['info']['parts'][k] for r in rows) for k in rows[0]['info']['parts']}
def summary(rows,c):
    r=rows[-1]
    end=r['info']['reason'] or 'COLLECTION_CUTOFF'
    n=len(rows)
    assert r['tick']==n*10 and all(x['case']==c['id'] for x in rows)
    events=[e for x in rows for e in x['events']]
    entries=[e for e in events if e['entry']]
    if c['d']<=.15:entries.insert(0,dict(t=0,v=[0.,0.,0.],entry=True,bad=[],lost=False,kind='luôn chậm'))
    assert len(entries)==r['entries']
    turn=sum(abs(b-a) for a,b in zip([c['pose'][2]]+[x['pose'][2] for x in rows[:-1]],[x['pose'][2] for x in rows]))
    parts=total(rows)
    return dict(case=c['id'],end=end,episode_complete=end!='COLLECTION_CUTOFF',censored=end=='COLLECTION_CUTOFF',
        length=n,seconds=n*.1,parts=parts,return_to_date=math.fsum(x.get('pre_bootstrap',x['info']['raw']) for x in rows),r0_sum=math.fsum(x['info']['raw'] for x in rows),b_sum=math.fsum(x.get('b',0.) for x in rows),
        initial=c['d'],minimum=r['minimum'],final=r['distance'],progress=c['d']-r['distance'],
        path=r['path'],turn=turn,ratio=r['lateral']/r['path'] if r['path'] else None,aligned=r['aligned'],
        clipping=np.mean([np.abs(x['raw'])>1 for x in rows],axis=0),
        clip_any=np.mean([np.any(np.abs(x['raw'])>1) for x in rows]),
        measured_sat=np.array(r['saturation'])/n,issued_sat=np.mean([np.abs(x['issued'])>=p.V for x in rows],axis=0),
        entries=entries,reentries=max(0,len(entries)-1),longest_s=r['longest']*.01,
        lost=[e for e in events if e['lost']],holds=[e for e in events if e['kind']])
class TrainVec(DummyVecEnv):
    def step_wait(self):
        e=self.envs[0]
        e.budget.take('train',e.steps+1,e.c,e.started+int(e.pending))
        return super().step_wait()
class Guard(BaseCallback):
    def __init__(self,env,cycle,log,eps):
        super().__init__()
        self.env2=env
        self.cycle=cycle
        self.log=log
        self.eps=eps
        self.rows=[]
        self.pending=[]
        self.infer=0.
        self.checked=False
    def _on_rollout_start(self):
        assert self.env2.steps==0 and self.env2.inner.state.tick==0
        self.before=steps(self.model)
        self.t=now()
    def _on_step(self):
        a=self.locals
        r=self.env2.last
        i=len(self.rows)
        assert self.num_timesteps==(self.cycle-1)*1024+i+1
        guard()
        raw=a['actions'][0]
        r['index']=i
        r['mean']=self.model.policy.action_dist.distribution.mean[0].detach().numpy().copy()
        finite(r['mean'])
        confirm(r,a['obs_tensor'][0].cpu().numpy(),raw,a['new_obs'][0],a['rewards'][0],a['dones'][0],a['infos'][0])
        eq(a['clipped_actions'][0],r['action'])
        if i:eq(self.rows[-1].get('reset_obs',self.rows[-1]['next_obs']),r['obs'])
        current=self.env2.cases[self.env2.started-1]
        assert current['id']==r['case'] and current['noise']==r['seed']
        r.update(cycle=self.cycle,stage=current['stage'],arm=self.env2.budget.arm,episode=self.env2.started-1,log_std=stdlog(self.model),cutoff=bool(i==1023 and not a['dones'][0]),step=self.num_timesteps,
                 value=a['values'].item(),logp=a['log_probs'].item())
        if r['trunc']:
            with th.no_grad():
                r['final_value']=self.model.policy.predict_values(th.tensor(r['next_obs'][None])).item()
        enrich(r,current,self.pending)
        self.rows.append(r)
        self.pending.append(r)
        guard()
        print(js(r),file=self.log)
        if r['term'] or r['trunc'] or i==1023:
            print(js(dict(cycle=self.cycle,manifest=current,**summary(self.pending,current))),file=self.eps)
            self.pending=[]
        return True
    def _on_rollout_end(self):
        assert len(self.rows)==self.env2.steps==1024 and not self.pending and steps(self.model)==self.before
        policy=self.model.policy
        last=self.locals['values'].item()
        tail=self.rows[-1]
        with th.no_grad():
            if not (tail['term'] or tail['trunc']):
                assert policy.predict_values(th.tensor(tail['next_obs'][None])).item()==last
            x=th.tensor(np.stack([r['obs'] for r in self.rows]))
            a=th.tensor(np.stack([r['raw'] for r in self.rows]))
            # Cùng kích thước batch 1 như khi lấy mẫu để kiểm logprob với std nhỏ.
            if self.cycle:
                check=[]
                for k in range(len(a)):
                    guard()
                    check.append(policy.evaluate_actions(x[k:k+1],a[k:k+1]))
                v,l,h=[th.cat(z) for z in zip(*check)]
            else:v,l,h=policy.evaluate_actions(x,a)
            finite(v.numpy(),l.numpy(),h.numpy())
            for actual,key in [(l,'logp'),(v,'value')]:
                np.testing.assert_allclose(actual.numpy().ravel(),[r[key] for r in self.rows],atol=2e-5,rtol=2e-5)
        actual=validate(self.rows,self.locals['rollout_buffer'],last)
        for row,(_,adv,ret) in zip(self.rows,actual):
            row.update(adv=adv,ret=ret)
        save((OUT if self.cycle else F)/('gae%02d.json'%self.cycle),dict(last=last,done=bool(self.locals['dones'][0]),data=actual))
        if self.cycle:
            assert all(row['b']==0 and row['pre_bootstrap']==row['r0']==row['info']['raw'] for row in self.rows)
        self.checked=True
        self.update_start=now()
        print('Trước Adam',self.cycle,self.before,len(self.rows),'GAE khớp',last)
def state():
    return random.getstate(),np.random.get_state(),th.get_rng_state()
def restore(s):
    random.setstate(s[0])
    np.random.set_state(s[1])
    th.set_rng_state(s[2])
def compare(a,b):
    assert type(a)==type(b)
    if isinstance(a,dict):
        assert a.keys()==b.keys()
        for k in a:compare(a[k],b[k])
    elif isinstance(a,(tuple,list)):
        assert len(a)==len(b)
        for x,y in zip(a,b):compare(x,y)
    elif isinstance(a,th.Tensor):assert th.isfinite(a).all() and th.equal(a,b)
    elif isinstance(a,np.ndarray):eq(a,b)
    else:assert a==b
def actor(m):
    h=hashlib.sha256()
    for k,x in m.policy.state_dict().items():
        assert th.isfinite(x).all()
        if 'policy_net' in k or 'action_net' in k:h.update(k.encode()+x.numpy().tobytes())
    return h.hexdigest()
@th.no_grad()
def probe(m,x):
    a,v,l=m.policy(th.tensor(x),deterministic=True)
    return [z.numpy() for z in [a,v,l]]
def checkpoint(m,i,x,prev,env,mock=False):
    start=now()
    guard()
    d=(F if mock else OUT)/('fixture_initial' if mock else 'ck%02d'%i)
    d.mkdir()
    a=actor(m)
    out=probe(m,x)
    n=steps(m)
    assert m.num_timesteps==1024*i and n<=160*i
    if prev is not None:
        assert prev['adam']<n<=prev['adam']+160
        if i==1:assert a!=prev['actor'] and not np.array_equal(prev['probe'][0],out[0])
    else:assert i==n==0
    s=state()
    with (d/'rng.pkl').open('xb') as f:
        pickle.dump((s,env.inner.np_random.bit_generator.state if env.inner.state else None,
                     env.action_space.np_random.bit_generator.state),f)
    guard()
    assert not (d/'model.zip').exists() and d.resolve()==d
    m.save(d/'model.zip')
    digest=sha(d/'model.zip')
    try:
        other=sb.PPO.load(d/'model.zip',device='cpu')
        assert sha(d/'model.zip')==digest
        compare(m.get_parameters(),other.get_parameters())
        assert steps(other)==n and other.num_timesteps==m.num_timesteps and m._n_updates==other._n_updates
        compare(out,probe(other,x))
    finally:restore(s)
    compare(s,state())
    meta=dict(cycle=i,timesteps=m.num_timesteps,adam=n,epochs=m._n_updates,actor=a,probe=out,
        config=read(F/'ppo.json'),lock=sha(F/('inputs.sha256' if mock else 'lock.sha256')),model=sha(d/'model.zip'),rng=sha(d/'rng.pkl'),
        reload=True,seconds=now()-start)
    save(d/'checked.tmp',meta)
    guard()
    assert not (d/'COMPLETE.json').exists()
    (d/'checked.tmp').rename(d/'COMPLETE.json')
    print('Đã nạp lại',i,n,a,meta['model'])
    return meta
def cost():
    return dict(cpu=time.process_time(),peak_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
                free=shutil.disk_usage(F).free,clock=now())
def regression():
    test=(C/'test_r1.py').resolve(strict=True)
    fixture=test.parents[1]/'t06.json'
    assert fixture.resolve(strict=True)==W/'C'/'t06.json' and os.access(fixture,os.R_OK)
    assert sha(fixture)=='84b63b04e5e70c12535c1d250bc1e7691c04eb939924ae4f52050cc24fbfd65f'
    print('T06',test,fixture,sha(fixture),Path.cwd(),F,os.environ['ATTEMPT'])
    assert Path.cwd()==F and not (F/'t06.jsonl').exists()
    import pytest, mock, test_proxy, test_r1
    for mod in (mock,p,test_proxy,test_r1):
        print(mod.__file__,sha(Path(mod.__file__)))
        assert Path(mod.__file__).resolve().parent==C
    class Count:
        def __init__(self):self.passed=Counter()
        def pytest_runtest_logreport(self,report):
            if report.when=='call' and report.passed:self.passed[Path(report.nodeid.split('::')[0]).name]+=1
    counts=Count()
    code=pytest.main(['-p','no:cacheprovider','-s','-v',str(C/'test_proxy.py'),str(test)],plugins=[counts])
    print('pytest',code,counts.passed)
    assert code==0 and counts.passed=={'test_proxy.py':11,'test_r1.py':29}
    assert len((F/'t06.jsonl').read_text().splitlines())==683
def mock_gae(m,x):
    # Buffer fixture riêng qua API công khai. Không có bước môi trường hay học.
    from stable_baselines3.common.buffers import RolloutBuffer
    from types import SimpleNamespace
    import pytest
    values=probe(m,x)
    buf=RolloutBuffer(1024,m.observation_space,m.action_space,device='cpu',gamma=.995,gae_lambda=.95)
    rows=[]
    for i in range(1024):
        j=i%4
        term=i==23
        trunc=i==46
        start=i in (0,24,47)
        v=float(values[1][j,0])
        lp=float(values[2][j])
        row=dict(tick=10 if start else 20,term=term,trunc=trunc,obs=x[j],next_obs=x[(j+1)%4],raw=values[0][j],
            value=v,logp=lp,info=dict(raw=1.),final_value=2.)
        rows.append(row)
        buf.add(x[j:j+1],values[0][j:j+1],np.array([2.99 if trunc else 1.],'f'),np.array([start]),th.tensor([v]),th.tensor([lp]))
    with th.no_grad():last=m.policy.predict_values(th.tensor(x[:1]))
    buf.compute_returns_and_advantage(last,np.array([False]))
    fake=SimpleNamespace(steps=1024)
    g=Guard(fake,0,None,None)
    g.init_callback(m)
    g.before=0
    g.rows=rows
    g.update_locals(dict(values=last,dones=np.array([False]),rollout_buffer=buf))
    rows[99]['info']['raw']=2.
    with pytest.raises(AssertionError):g.on_rollout_end()
    assert not g.checked
    rows[99]['info']['raw']=1.
    g.on_rollout_end()
    assert g.checked and steps(m)==m.num_timesteps==0
    print('GAE fixture, chặn sai số sau GAE bằng exception, Adam 0')
def fixtures():
    # Ca cố định, không gọi learn, collect_rollouts hoặc optimizer.
    from types import SimpleNamespace
    from dataclasses import replace
    import pytest
    cases=[dict(id='F0',pose=[3.769,0,0],goal=[0,1],noise=42),dict(id='F1',pose=[0,0,0],goal=[0,1],noise=43),
           dict(id='F2',pose=[0,0,0],goal=[1,0],noise=44)]
    env=Adapter(cases)
    vec=DummyVecEnv([lambda:env])
    m=make(vec)
    o=vec.reset()
    eq(o,vec.reset())
    assert env.started==0
    x=[o[0].copy()]
    for i,a in enumerate([np.array([1,0,0],'f'),np.array([0,1,0],'f'),np.array([0,0,0],'f')]):
        if i==1:env.inner.state=replace(env.inner.state,tick=11990)
        nxt,r,d,infos=vec.step(a[None])
        row=env.last
        assert env.started==i+1 and row['case']==env.cases[env.started-1]['id']==cases[i]['id']
        if i<2:assert env.c['id']!=row['case']
        assert row['info']['reason']==['collision','horizon',None][i]
        confirm(row,o[0],a,nxt[0],r[0],d[0],infos[0])
        print('Fixture',i,row['info'],env.started)
        with pytest.raises(AssertionError):confirm(row,o[0],a,nxt[0],np.nan,d[0],infos[0])
        x.append(nxt[0].copy())
        o=nxt
    assert env.started==3
    x=np.array(x,'f')
    save(F/'probe.json',x)
    with th.no_grad():
        before=probe(m,x)
        raw,v,l=m.policy(th.tensor(x))
        finite(raw.numpy(),v.numpy(),l.numpy())
        eq(np.clip(before[0],-1,1),m.predict(x,deterministic=True)[0])
        eq(before[0],m.policy.get_distribution(th.tensor(x)).distribution.mean.numpy())
    for terminal,trunc,y in [(True,False,1.),(False,True,2.99),(False,False,2.99)]:
        row=dict(term=terminal,trunc=trunc,value=0.,final_value=2.,info=dict(raw=1.),tick=10,raw=np.zeros(3,'f'),obs=x[0],logp=0.)
        last=100. if terminal or trunc else 2.
        block=SimpleNamespace(full=True,buffer_size=1,n_envs=1,observations=x[:1,None],actions=np.zeros((1,1,3),'f'),
          log_probs=np.zeros((1,1)),values=np.zeros((1,1)),episode_starts=np.ones((1,1)),rewards=np.array([[y if trunc else 1.]]),
          advantages=np.array([[y]]),returns=np.array([[y]]))
        print('T08',terminal,trunc,validate([row],block,last))
        with pytest.raises(AssertionError):validate([row],SimpleNamespace(**{**vars(block),'returns':np.array([[100.]])}),last)
    with pytest.raises(AssertionError):Guard(env,1,None,None).on_rollout_end()
    with pytest.raises(ValueError):env.step(np.full(3,np.nan,'f'))
    with pytest.raises(AssertionError):check_obs(np.zeros(82,'f'))
    assert steps(m)==m.num_timesteps==0
    compare(before,probe(m,x))
    checkpoint(m,0,x,None,env,True)
    assert steps(m)==m.num_timesteps==0
    mock_gae(m,x)
    print('T11 trước cập nhật',actor(m),before,'Adam',steps(m))
    m.set_env(vec,force_reset=True)
    vec.close()

E=Path(os.environ['P'])/'P1_2'
ORIG=E/'ck50/model.zip'
PIN='4efea91ea66cba4df2dc291e95cb263acd9ed30ab2265053b6f4f8a36a29d4d1'
assert F==Path(os.environ['O']) and F.resolve()==F and W.resolve()==W
assert sys.version_info[:3]==(3,12,3)
def log(path):
    guard()
    assert path.resolve()==path and path.is_relative_to(F)
    return path.open('x',buffering=1)
def verify(file):
    for line in file.read_text().splitlines():
        guard()
        h,f=line.split('  ',1)
        assert Path(f).resolve()==Path(f) and sha(Path(f))==h,f
def stdlog(m):return m.policy.log_std.detach().numpy().copy()
def reset_ok(e,o,c):
    s=e.state
    assert s.tick==s.diag.longest==0 and s.v==s.issued==s.measured==p.ZERO
    assert len(s.history)==1 and not s.done and e.noise_seed==c['noise']
    assert abs(s.distance-math.dist(c['pose'][:2],c['goal']))<1e-12
    assert s.diag.start==(0 if s.distance<=.15 else None)
    check_obs(o)
    eq(o[75:],np.zeros(6))
def enrich(row,c,rows):
    row.update(d0=rows[-1]['distance'] if rows else math.dist(c['pose'][:2],c['goal']),
               d_hat=10*float(row['obs'][72]),bonus=row['info']['parts']['terminal']==15)
    assert row['bonus']==(row['info']['reason']=='goal')
def schedule(arm,i):
    assert arm in 'AC' and 1<=i<=20
    return 'L0' if i<=5 else 'L1' if i<=15 else 'L2'
def generate(key,stage,j,train):
    # Tách luồng theo pilot, dùng chỉ số mới để không lặp ca pilot.
    guard()
    g=rng(1 if train else 3,j)
    x,y=g.uniform(-1,1,2).tolist()
    yaw=float(g.uniform(-math.pi,math.pi))
    if stage in ('H','J'):
        d=.08 if stage=='H' else .30
        k=int(key[1:])
        off=0.
    else:
        d=float(g.uniform(*{'L0':(.05,.12),'L1':(.2,.45)}.get(stage,(.6,2.))))
        k=int(g.integers(8))
        off=float(g.uniform(-12,12))
    angle=k*math.pi/4+math.radians(off)
    goal=[x+d*math.cos(yaw+angle),y+d*math.sin(yaw+angle)]
    assert max(map(abs,[x,y,*goal]))<=3.5
    return dict(id=key,pose=[x,y,yaw],goal=goal,k=k,offset_deg=off,body_rad=angle,d=d,noise=seed(2 if train else 4,j),stage=stage,j=j)
def block(arm,i):
    stage=schedule(arm,i)
    return [generate('T%s_%02d_%04d'%('X',i,k),stage,51200+(i-1)*1024+k,True) for k in range(1024)]
def design():
    ev=[]
    for g,n,offset,cap in [('H',8,100,120),('J',8,200,200),('E',16,0,300),('N',16,300,300)]:
        for k in range(n):
            c=read(E/'eval.json')[k] if g=='E' else generate(g+'%02d'%k,g,k+offset,False)
            assert c['id']==g+'%02d'%k
            ev.append(dict(c,cap=cap))
    assert len(ev)==48 and sum(c['cap'] for c in ev)==12160
    poses={tuple(c['pose']) for c in ev}
    assert len(poses)==48 and len({c['noise'] for c in ev})==48
    save(F/'eval.json',ev)
    for a in 'A':
        with log(F/(a+'cases.jsonl')) as f:
            for i in range(1,21):
                for c in block(a,i):
                    guard()
                    assert tuple(c['pose']) not in poses
                    print(js(c),file=f)
    save(F/'design.json',dict(seed=11,streams='PCG64 [11,1/2,j] train. j=51200+1024*(cycle-1)+episode từ 0. TX. R1 [tick,*id.encode(),noise]. Giữ eval.json A10.',schedule='L0 1–5 [0.05,0.12], L1 6–15 [0.20,0.45], L2 16–20 [0.60,2.00] m',criteria=sha(F/'criteria.txt'),diagnostics='A10 đường <0.10 m, phanh sớm >=10 target chậm kép liên tiếp ngoài vùng theo d đầu, quay tích lũy >=2π. H mất tại tick đầu tiên có vi phạm. Đứng ngoài khi đường <0.10 và chưa từng vào.'))
class Budget:
    caps=local=dict(train=20480,adam=3200,mb=3200,attempt=56,eval=13120)
    def __init__(self,out):
        self.out=out
        self.total=Counter()
        self.arm='fixture'
        self.count=Counter()
    def start(self,a):
        assert self.arm=='fixture' and a=='A'
        self.arm=a
        self.count=Counter()
    def note(self,*args):
        guard()
        print(js([elapsed(),self.arm,*args]),file=self.out)
    def take(self,key,*args):
        guard()
        assert self.total[key]<self.caps[key] and self.count[key]<self.local[key]
        if key in ('train','eval'):assert self.total['train']+self.total['eval']<33600 and self.count['train']+self.count['eval']<33600
        self.total[key]+=1
        self.count[key]+=1
        self.note(key,self.total[key],self.count[key],*args)
def original():
    guard()
    assert sha(ORIG)==PIN
    ref=sb.PPO.load(ORIG,device='cpu')
    assert sha(ORIG)==PIN and actor(ref)==read(E/'ck50/COMPLETE.json')['actor']
    return ref
def fresh(ref,arm,vec,x):
    m=make(vec)
    q=m.policy
    q.load_state_dict(ref.policy.state_dict(),strict=True)
    compare(q.state_dict(),ref.policy.state_dict())
    if arm in 'CD':
        with th.no_grad():q.log_std.fill_(math.log(.04))
    eq(stdlog(m),stdlog(ref) if arm in 'AB' else np.full(3,math.log(.04),'f'))
    assert not q.optimizer.state and steps(m)==m.num_timesteps==m._n_updates==0
    assert q.log_std.requires_grad and actor(m)==actor(ref)
    for k,v in q.state_dict().items():
        if k!='log_std':compare(v,ref.policy.state_dict()[k])
    with th.no_grad():
        y=probe(m,x)
        compare(y[:2],probe(ref,x)[:2])
        dist=q.get_distribution(th.tensor(x)).distribution
        eq(dist.mean.numpy(),y[0])
        eq(dist.stddev.numpy(),th.exp(q.log_std).expand_as(dist.mean).numpy())
        finite(*y)
    return m

def streak(a):
    n=best=0
    for v in a:
        n=n+1 if v else 0
        best=max(n,best)
    return best
def stats(rows,c,arm):
    s=summary(rows,c)
    if s['censored']:
        assert len(rows)==c['cap']
        s['end']='censored'
    v=s['entries'][0]['v'] if s['entries'] else None
    slow=[math.hypot(*r['target'][:2])<=.03 and abs(r['target'][2])<=.05 for r in rows]
    outside=streak([t and r['d0']>.15 for t,r in zip(slow,rows)])
    s.update(arm=arm,goal=int(s['end']=='goal'),attempted=1,valid=1,entered=int(bool(v)),
        entry_v=v,entry_xy=math.hypot(*v[:2]) if v else None,entry_w=abs(v[2]) if v else None,
        lost_count=len(s['lost']),loss_causes=Counter('+'.join(e['bad']) for e in s['lost']),
        target_run=streak(slow),slow_targets=sum(slow),outside_run=outside,lateral=rows[-1]['lateral'],
        stationary=s['path']<.1,early_brake=outside>=10,rotation=s['turn']>=2*math.pi,
        positive_non_goal=s['end']!='goal' and s['return_to_date']>0)
    assert s['goal']==(s['parts']['terminal']==15)
    return s
def requested(ck,ev):
    assert ck in (5,20)
    group=ev[:8] if ck==5 else ev
    assert len(group)==(8 if ck==5 else 48) and sum(c['cap'] for c in group)==(960 if ck==5 else 12160)
    return group
def checks():
    import pytest,io
    design()
    fixtures()
    x=np.array(read(F/'probe.json'),'f')
    eq(x,np.array(read(E/'probe.json'),'f'))
    ref=original()
    ev=read(F/'eval.json')
    assert js(probe(ref,x))==js(read(E/'ck50/COMPLETE.json')['probe'])
    assert sha(F/'eval.json')==sha(H/'eval.json')==sha(Path(os.environ['L'])/'eval.json')
    assert read(F/'ppo.json')==read(H/'ppo.json')
    assert [c['id'] for ck in (5,20) for c in requested(ck,ev)]==[c['id'] for c in ev[:8]+ev]
    with pytest.raises(AssertionError):requested(6,ev)
    for key in Budget.caps:
        b=Budget(io.StringIO())
        b.total[key]=b.caps[key]-1
        b.take(key)
        with pytest.raises(AssertionError):b.take(key)
        b.total.clear()
        b.count[key]=b.local[key]
        with pytest.raises(AssertionError):b.take(key)
    opts=[]
    for a in 'C':
        for i in (1,5,6,15,16,20):
            c=block(a,i)[0]
            z=Adapter([c])
            o,_=z.reset()
            eq(o,z.reset()[0])
            assert c==block('C' if a in 'AC' else 'D',i)[0]
            if i<=5:assert z.inner.state.diag.start==0
        m=fresh(ref,a,DummyVecEnv([lambda:z]),x)
        opts.append(m.policy.optimizer.state_dict())
        compare(opts[0],opts[-1])
        print('Probe',a,actor(m),stdlog(m),steps(m))
    for c in ev:
        z=Adapter([c])
        z.reset()
    assert steps(ref)==7483
    compare_initial(m,x)
    observe.fixture(m,guard,steps,sha_rng)
    extra(m)
    import metrics
    metrics.fixture()
    assert steps(m)==0
    print('Đã kiểm lịch và hai mốc trên log cố định, Adam 0',elapsed())
def extra(m):
    from types import SimpleNamespace as NS
    import pytest,io
    a10=H/'Acases.jsonl'
    y06=Path(os.environ['L'])/'Bcases.jsonl'
    ev=read(F/'eval.json')
    poses={tuple(c['pose']) for c in ev}
    seeds={c['noise'] for c in ev}
    with (F/'Acases.jsonl').open() as f,a10.open() as x,y06.open() as y:
        for i in range(1,21):
            for k,c in enumerate(block('C',i)):
                guard()
                a,b=json.loads(next(x)),json.loads(next(y))
                phase='L'+str(int(i>5)+int(i>15))
                lo,hi={'L0':(.05,.12),'L1':(.2,.45),'L2':(.6,2.)}[phase]
                assert c==json.loads(next(f))==dict(b,id=a['id'])==dict(a,d=b['d'],goal=b['goal'],stage=phase)
                assert c['id']==f'TX_{i:02}_{k:04}' and lo<=c['d']<=hi
                if i>=16:assert c==dict(a,stage='L2')
                assert tuple(c['pose']) not in poses and c['noise'] not in seeds
                assert abs(math.dist(c['pose'][:2],c['goal'])-c['d'])<1.e-14
                if k==0:
                    for tick in [10,20,100,12000]:
                        g=np.random.default_rng([tick,*a['id'].encode(),a['noise']])
                        eq(p.measure(c['noise'],c['id'],tick,p.ZERO)[0],np.clip(g.normal(0,[.002,.002,.005]),-p.V,p.V))
        assert not (f.read() or x.read() or y.read())
    print('TX và Y06 20480/20480, L2 trùng A10 ngoài nhãn, biên và nhiễu đạt')
    for raw in [[2,-2,.5],[0.,-1.,1.]]:
        act=np.clip(np.array(raw,'f'),-1,1)
        eq(p.decode(act),act*np.array([.25,.20,.80]))
    for miss in [None,10,11,20,21,99,100]:
        d=p.Diagnostics()
        for t in range(101):
            d=d.sample(t,.15,(.03,0.,.05 if t!=miss else .051))
            assert (d.start==0)==(miss is None or t<miss)
            if miss is not None and t>miss:assert d.start==miss+1
            if t==99:assert d.longest<100
        assert (d.longest==100)==(miss is None)
    assert p.finish(True,True,True,True,12000)==('collision',True,False)
    assert p.finish(False,True,True,True,12000)==('goal',True,False)
    assert p.terms(0,1,p.ZERO,p.ZERO,'goal')['terminal']==15
    b=Budget(io.StringIO())
    b.start('A')
    with pytest.raises(AssertionError):b.start('A')
    # Đối chiếu phép tính trên minibatch cũ bằng tensor tách đồ thị.
    rng0=sha_rng()
    for line in (H/'A/minibatches.jsonl').open():
        guard()
        u=json.loads(line)
        delta=th.tensor(u['new'])-th.tensor(u['old'])
        ratio=delta.exp()
        assert ((ratio-1)-delta).mean().item()==u['kl']
        assert ((ratio-1).abs()>.2).float().mean().item()==u['clip']
        assert u['blocked']==(u['kl']>.03) and u['adam_after']==u['adam_before']+u['updated']
        assert len(set(u['ids']))==64 and u['updated']!=u['blocked']
    assert sha_rng()==rng0 and steps(m)==0
    for line in (H/'A/steps.jsonl').open():
        guard()
        row=json.loads(line)
        assert adjust(row,NS(distance=row['d0'],tick=row['tick']-10),'A')==row['info']['raw']
    print('R0 trên log A10, KL, clip, bộ đếm đạt. Adam 0.')
def compare_initial(m,x):
    old=read(H/'A/initial.json')
    assert old['optimizer']['param_groups'][0]['lr']==3e-5
    init=dict(stdlog=stdlog(m),adam=steps(m),state_size=len(m.policy.optimizer.state),epoch=m._n_updates,optimizer=m.policy.optimizer.state_dict(),reference=PIN,actor=actor(m),probe=probe(m,x),rng=sha_rng())
    assert json.loads(js(init))==old,(init['rng'],old['rng'])
    print('Đầu vào khớp C-LR10',init['rng'])
    return init
def train_arm(a,ref,b,x):
    assert a=='C'
    global OUT,digests
    guard()
    OUT=F/b.arm
    OUT.mkdir()
    cases=[json.loads(line) for line in (F/('Acases.jsonl' if a in 'AC' else 'Bcases.jsonl')).open()]
    assert len(cases)==20480
    with log(OUT/'steps.jsonl') as out,log(OUT/'episodes.jsonl') as eps,log(OUT/'cycles.jsonl') as statsfile,log(OUT/'minibatches.jsonl') as batches:
        for i in range(1,21):
            guard()
            t=elapsed()
            group=cases[(i-1)*1024:i*1024]
            assert group==block(a,i)
            env=Adapter(group)
            env.budget=b
            vec=TrainVec([lambda:env])
            if i==1:
                m=fresh(ref,a,vec,x)
                prev=dict(adam=0,actor=actor(m))
                save(OUT/'initial.json',compare_initial(m,x))
            else:
                env.action_space.seed(11)
                m.set_env(vec,force_reset=True)
            cb=Guard(env,i,out,eps)
            norms=[]
            epoch=m._n_updates
            before=stdlog(m)
            def grad(opt,args,kwargs):
                guard()
                assert cb.checked and len(norms)<160
                g=th.linalg.vector_norm(th.stack([q.grad.norm() for q in m.policy.parameters()]))
                assert th.isfinite(g)
                assert g.item()<=.50001
                b.take('adam',i,len(norms)+1)
                norms.append(g.item())
            def after(opt,args,kwargs):
                guard()
                for q in m.policy.parameters():
                    assert th.isfinite(q).all()
                    for v in opt.state[q].values():
                        if isinstance(v,th.Tensor):assert th.isfinite(v).all()
            hooks=[m.policy.optimizer.register_step_pre_hook(grad),m.policy.optimizer.register_step_post_hook(after)]
            print('Bắt đầu',b.arm,i,elapsed(),flush=True)
            guard()
            assert b.total['train']+1024<=20480 and b.count['train']+1024<=20480
            obs=observe.Observer(m,i,batches,cb.rows,guard,steps,sha_rng)
            obs.budget=b
            obs.attach()
            guard()
            m.learn(total_timesteps=1024,callback=cb,reset_num_timesteps=False,log_interval=None)
            obs.detach()
            assert obs.used==len(norms) and obs.n==obs.used+int(obs.blocked)
            assert obs.blocked or obs.used==160
            assert len(obs.cover)==min(1024,64*obs.used)
            for h in hooks:h.remove()
            assert cb.checked and steps(m)==prev['adam']+len(norms)==b.count['adam']
            assert b.count['train']==m.num_timesteps==1024*i
            metrics={k:float(v) for k,v in m.logger.name_to_value.items() if k.startswith('train/')}
            for k in ['loss','approx_kl','clip_fraction','entropy_loss','explained_variance']:assert 'train/'+k in metrics
            finite(list(metrics.values()))
            unchanged=actor(m)==prev['actor']
            result=dict(arm=b.arm,unique=len(obs.cover),full_epochs=obs.used//16,kl_stop=obs.blocked,cycle=i,stage=group[0]['stage'],adam=steps(m),increment=len(norms),epochs=m._n_updates-epoch,
                log_std_in=before,log_std_out=stdlog(m),unchanged_actor=unchanged,unchanged_std=np.array_equal(before,stdlog(m)),
                grad_norm_after_clip=norms,metrics=metrics,goals=sum(r['bonus'] for r in cb.rows),episode=env.started,
                seconds=elapsed()-t,elapsed=elapsed(),**cost())
            print(js(result),file=statsfile)
            assert not unchanged and 0<len(norms)<=160
            if i in (5,20):
                prev=checkpoint(m,i,x,prev,env)
                digests[str(i)]=prev['model']
            else:prev=dict(adam=steps(m),actor=actor(m))
            print('Kết thúc',b.arm,i,steps(m),result['goals'],elapsed(),flush=True)
            vec.close()
    return prev['model']
def sha_rng():
    s=state()
    return hashlib.sha256(pickle.dumps(s[:2])+s[2].numpy().tobytes()).hexdigest()
@th.no_grad()
def evaluate(b,digests):
    ev=read(F/'eval.json')
    results=[]
    assert b.count['train']==20480 and not th.is_grad_enabled()
    with log(OUT/'eval_steps.jsonl') as out,log(OUT/'results.jsonl') as scores:
        for ck in (5,20):
            a=b.arm
            label='ck%02d'%ck
            prior=b.count['eval']
            guard()
            src=F/a/label/'model.zip'
            assert sha(src)==digests[str(ck)]
            m=sb.PPO.load(src,device='cpu')
            assert sha(src)==digests[str(ck)]
            m.policy.set_training_mode(False)
            m.policy.requires_grad_(False)
            for c in requested(ck,ev):
                assert b.count['attempt']<(8 if ck==5 else 56)
                b.take('attempt',label,c['id'])
                bind(c)
                e=p.Proxy()
                o,_=e.reset(seed=c['noise'],options={'case':c['id']})
                reset_ok(e,o,c)
                rows=[]
                while not e.state.done and len(rows)<c['cap']:
                    guard()
                    assert e.state.tick==10*len(rows)<12000
                    raw=m.policy.get_distribution(th.tensor(o[None])).distribution.mean.numpy()[0].copy()
                    finite(raw)
                    act=m.predict(o,deterministic=True)[0]
                    eq(act,np.clip(raw,-1,1))
                    old=e.state
                    assert b.count['eval']-prior<(960 if ck==5 else 12160)
                    b.take('eval',label,c['id'],len(rows)+1)
                    nxt,r,term,trunc,info=e.step(act)
                    row=record(e,old,o,act,nxt,r,term,trunc,info)
                    adjust(row,old,a)
                    row.update(raw=raw,mean=raw,arm=label,step=len(rows)+1,attempt=b.count['attempt'],cutoff=not e.state.done and len(rows)+1==c['cap'])
                    enrich(row,c,rows)
                    guard()
                    print(js(row),file=out)
                    rows.append(row)
                    o=nxt
                s=stats(rows,c,label)
                print(js(s),file=scores)
                results.append(s)
                e.close()
            print('Đánh giá',a,dict(b.count),elapsed(),flush=True)
    assert len(results)==56
    return results
def run():
    guard(690)
    verify(F/'lock.sha256')
    assert sha(F/'lock.sha256')==sys.argv[2]
    save(F/'start.json',dict(time=elapsed(),lock=sys.argv[2]))
    ref=original()
    x=np.array(read(F/'probe.json'),'f')
    global digests
    digests={}
    with log(F/'counts.jsonl') as f:
        b=Budget(f)
        try:
            results=[]
            for label in ['A']:
                guard(690)
                verify(F/'lock.sha256')
                b.start(label)
                train_arm('C',ref,b,x)
                assert set(digests)=={'5','20'}
                save(F/'digests.json',digests)
                assert all(sha(OUT/('ck%02d'%int(k))/'model.zip')==h for k,h in digests.items())
                results.extend(evaluate(b,digests))
                assert b.count['attempt']==56 and b.count['train']==20480
                save(OUT/'usage.json',dict(count=b.count,elapsed=elapsed(),**cost()))
            assert b.total['attempt']==56 and b.total['train']==20480
        finally:
            save(F/'budget.json',dict(total=b.total,arm=b.arm,count=b.count,elapsed=elapsed(),**cost()))
    verify(F/'lock.sha256')
    print('Kết thúc',elapsed(),b.total)
if __name__=='__main__':
    assert Path.cwd()==F and F.resolve()==F
    verify(F/'inputs.sha256')
    assert sha(C/'proxy.py')=='b9812b94d72bc3dbbfbaa624f3ee80d632541f1c4726d9d4ad5a1464594b7835'
    print('Bắt đầu',sys.argv[1],elapsed(),flush=True)
    {'regression':regression,'checks':checks,'run':run}[sys.argv[1]]()
    print('Exit 0',elapsed(),flush=True)
