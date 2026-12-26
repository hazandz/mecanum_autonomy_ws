"""PPO-C2-02-R1, chỉ proxy 2D độc lập."""
from pathlib import Path
import sys, os, json, math, random, hashlib, time, resource, shutil, pickle, inspect
from collections import Counter
from decimal import Decimal, localcontext
from time import monotonic as now
W=Path(__file__).resolve().parent
C=W/'C'/'round2'
F=Path(os.environ['TMPDIR']).parent
sys.path.insert(0,str(C))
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
    with path.open('x') as f:print(js(x),file=f)
def read(path):return json.loads(path.read_text())
def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def finite(*xs):
    for x in xs:assert np.isfinite(x).all()
def eq(a,b):np.testing.assert_array_equal(a,b)
def rng(i,j=0):return np.random.default_rng([11,i,j])
def seed(i,j):return int(rng(i,j).integers(1000000,2**32))
def case(key,r,noise,fixed=False,k=None,j=None):
    if fixed:x=y=yaw=angle=offset=0.; d=1.; k=0
    else:
        x,y=r.uniform(-1,1,2).tolist()
        yaw=float(r.uniform(-math.pi,math.pi))
        if k is None:
            d=float(r.uniform(.6,2))
            k=int(r.integers(8))
            offset=float(r.uniform(-12,12))
        else:
            d=[.9,1.7][j]
            offset=18 if (k+j)%2==0 else -18
        angle=k*math.pi/4+math.radians(offset)
    goal=[x+d*math.cos(yaw+angle),y+d*math.sin(yaw+angle)]
    assert max(map(abs,[x,y,*goal]))<=3.5
    return dict(id=key,pose=[x,y,yaw],goal=goal,k=k,offset_deg=offset,body_rad=angle,d=d,noise=noise)
def prepare():
    cfg=read(C/'config.json')
    assert cfg.pop('seed')==129
    cfg['seed']=11
    save(F/'ppo.json',cfg)
    save(F/'design.json',dict(model=11,PCG64='[11,nhánh,chỉ số từ 0]',branches={
        1:'pose và goal train theo chỉ số (chu kỳ-1)*1024 + episode',
        2:'noise train',3:'pose eval',4:'noise eval',5:'Random eval'},
        noise='R1 [tick,*case.encode(),noise]',cycles=[10,40],eval_order=['Random','Initial','Final'],
        S0=['Random','Initial','S0','Final'],threshold=[8,3,3],
        scores='Thắng theo goal nhị phân, chênh lệch collision Final trừ đối chứng. Thiếu lượt hoặc có khai thác nghiêm trọng không công nhận. Cảnh báo va chạm ≤10 s, đường <0.10 m, quay tích lũy tuyệt đối ≥2π, không goal có tổng dương. Xem riêng từng ca.',
        timing='Dự toán chậm hơn 20%, eval ban đầu min(25,train/s), dự phòng tới 13750 từ 12400'))
    tests=[]
    for i in range(17):
        c=case('E%02d'%i,rng(3,i),seed(4,i),i==16,i//2,i%2)
        c.update(random_seed=seed(5,i),arms=['Random','Initial']+(['S0'] if i==16 else [])+['Final'])
        tests.append(c)
    save(F/'eval.json',tests)
    poses={tuple(c['pose']) for c in tests[:16]}
    assert len(poses)==16
    with (F/'train.jsonl').open('x') as out:
        for i in range(51200):
            c=case('T%05d'%i,rng(1,i),seed(2,i),i<10240)
            assert tuple(c['pose']) not in poses
            print(js(c),file=out)
    print('Đã khóa danh sách dự phòng 1024 ca mỗi chu kỳ, chỉ ghi nhận khi có action.')
def make(vec):
    cfg=read(F/'ppo.json')
    cfg['policy_kwargs'].update(activation_fn=th.nn.Tanh,optimizer_class=th.optim.Adam)
    m=sb.PPO('MlpPolicy',vec,**cfg)
    q=m.policy
    assert isinstance(q.action_dist,DiagGaussianDistribution) and not q.squash_output
    assert m.get_vec_normalize_env() is None and m.n_envs==1 and m.seed==11
    assert m.gamma==.995 and m.n_steps==1024 and m.batch_size==64 and m.n_epochs==10
    assert m.lr_schedule(0)==m.lr_schedule(1)==.0003 and m.clip_range(0)==m.clip_range(1)==.2
    assert m.gae_lambda==.95 and m.normalize_advantage and not m.use_sde
    assert m.ent_coef==.001 and m.vf_coef==.5 and m.max_grad_norm==.5 and m.target_kl==.02
    assert isinstance(q.optimizer,th.optim.Adam) and m.device.type=='cpu'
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
        bind(self.c)
        o,info=self.inner.reset(seed=self.c['noise'],options={'case':self.c['id']})
        check_obs(o)
        assert info=={'tick':0}
        eq(o[75:],np.zeros(6))
        self.o=o.copy()
        self.reset_s+=now()-t
        return o,info
    def step(self,a):
        e=self.inner
        old=e.state
        if self.pending:
            self.started+=1
            self.pending=False
        self.steps+=1
        assert self.steps<=1024 and now()<12390
        t=now()
        o,r,term,trunc,info=e.step(a)
        self.env_s+=now()-t
        self.last=record(e,old,self.o,a,o,r,term,trunc,info)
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
    assert rew==np.float32(info['raw'])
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
        reward=np.array([row['info']['raw']],'f')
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
    assert len(entries)==r['entries']
    turn=sum(abs(b-a) for a,b in zip([c['pose'][2]]+[x['pose'][2] for x in rows[:-1]],[x['pose'][2] for x in rows]))
    parts=total(rows)
    return dict(case=c['id'],end=end,episode_complete=end!='COLLECTION_CUTOFF',censored=end=='COLLECTION_CUTOFF',
        length=n,seconds=n*.1,parts=parts,return_to_date=math.fsum(x['info']['raw'] for x in rows),
        initial=c['d'],minimum=r['minimum'],final=r['distance'],progress=c['d']-r['distance'],
        path=r['path'],turn=turn,ratio=r['lateral']/r['path'] if r['path'] else None,aligned=r['aligned'],
        clipping=np.mean([np.abs(x['raw'])>1 for x in rows],axis=0),
        clip_any=np.mean([np.any(np.abs(x['raw'])>1) for x in rows]),
        measured_sat=np.array(r['saturation'])/n,issued_sat=np.mean([np.abs(x['issued'])>=p.V for x in rows],axis=0),
        entries=entries,reentries=max(0,len(entries)-1),longest_s=r['longest']*.01,
        lost=[e for e in events if e['lost']],holds=[e for e in events if e['kind']])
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
        raw=a['actions'][0]
        confirm(r,a['obs_tensor'][0].cpu().numpy(),raw,a['new_obs'][0],a['rewards'][0],a['dones'][0],a['infos'][0])
        eq(a['clipped_actions'][0],r['action'])
        if i:eq(self.rows[-1].get('reset_obs',self.rows[-1]['next_obs']),r['obs'])
        r.update(cycle=self.cycle,stage='S0' if self.cycle<=10 else 'S1',step=self.num_timesteps,
                 value=a['values'].item(),logp=a['log_probs'].item())
        if r['trunc']:
            with th.no_grad():
                r['final_value']=self.model.policy.predict_values(th.tensor(r['next_obs'][None])).item()
        self.rows.append(r)
        self.pending.append(r)
        print(js(r),file=self.log)
        if r['term'] or r['trunc'] or i==1023:
            print(js(dict(cycle=self.cycle,**summary(self.pending,self.env2.cases[self.env2.started-1]))),file=self.eps)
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
            v,l,h=policy.evaluate_actions(x,a)
            finite(v.numpy(),l.numpy(),h.numpy())
            for actual,key in [(l,'logp'),(v,'value')]:
                np.testing.assert_allclose(actual.numpy().ravel(),[r[key] for r in self.rows],atol=2e-5,rtol=2e-5)
        actual=validate(self.rows,self.locals['rollout_buffer'],last)
        save(F/('gae%02d.json'%self.cycle),dict(last=last,done=bool(self.locals['dones'][0]),data=actual))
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
    d=F/('fixture_initial' if mock else 'ck%02d'%i)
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
    m.save(d/'model.zip')
    try:
        other=sb.PPO.load(d/'model.zip',device='cpu')
        compare(m.get_parameters(),other.get_parameters())
        assert steps(other)==n and other.num_timesteps==m.num_timesteps and m._n_updates==other._n_updates
        compare(out,probe(other,x))
    finally:restore(s)
    compare(s,state())
    meta=dict(cycle=i,timesteps=m.num_timesteps,adam=n,epochs=m._n_updates,actor=a,probe=out,
        config=read(F/'ppo.json'),lock=sha(F/('inputs.sha256' if mock else 'lock.sha256')),model=sha(d/'model.zip'),rng=sha(d/'rng.pkl'),
        reload=True,seconds=now()-start)
    save(d/'checked.tmp',meta)
    (d/'checked.tmp').rename(d/'COMPLETE.json')
    print('Đã nạp lại',i,n,a,meta['model'])
    return meta
def cost():
    return dict(cpu=time.process_time(),peak_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
                free=shutil.disk_usage(F).free,clock=now())
def forecast(train_left,eval_left,train_rate,eval_rate=None):
    rate=eval_rate or min(25.,train_rate)
    need=1.2*(train_left/train_rate+eval_left/rate)+45
    print('Dự toán',js(dict(train_left=train_left,eval_left=eval_left,train_rate=train_rate,
        eval_rate=rate,assumed=eval_rate is None,need=need,available=12390-now(),**cost())))
    if now()+need>=12390:raise TimeoutError('INCOMPLETE')
def train():
    cases=[json.loads(l) for l in (F/'train.jsonl').open()]
    assert len(cases)==51200
    x=np.array(read(F/'probe.json'),'f')
    env=Adapter(cases[:1024])
    vec=DummyVecEnv([lambda:env])
    m=make(vec)
    prev=checkpoint(m,0,x,None,env)
    start=now()
    import re
    fixture_s=float(re.search(r'40 passed in ([0-9.]+)s',(F/'regression.log').read_text()).group(1))
    forecast(51200,62400,min(50.,1883/fixture_s/5))
    with (F/'train_steps.jsonl').open('x',buffering=1) as log,(F/'episodes.jsonl').open('x',buffering=1) as eps,(F/'cycles.jsonl').open('x',buffering=1) as stats:
        for i in range(1,51):
            t=now()
            if i>1:
                vec.close()
                env=Adapter(cases[(i-1)*1024:i*1024])
                vec=DummyVecEnv([lambda:env])
                m.set_env(vec,force_reset=True)
            guard=Guard(env,i,log,eps)
            norms=[]
            def grad(opt,args,kwargs):
                assert guard.checked and now()<12390 and len(norms)<160
                g=th.linalg.vector_norm(th.stack([q.grad.norm() for q in m.policy.parameters()]))
                assert th.isfinite(g)
                norms.append(g.item())
            def pre(*args):guard.fwd=now()
            def post(*args):guard.infer+=now()-guard.fwd
            handles=[m.policy.optimizer.register_step_pre_hook(grad),m.policy.register_forward_pre_hook(pre),m.policy.register_forward_hook(post)]
            print('Bắt đầu chu kỳ',i,now())
            m.learn(total_timesteps=1024,callback=guard,reset_num_timesteps=False,log_interval=None)
            dt=now()-guard.update_start
            for h in handles:h.remove()
            assert guard.checked and steps(m)==prev['adam']+len(norms)
            metrics={k:float(v) for k,v in m.logger.name_to_value.items() if k.startswith('train/')}
            for k in ['loss','approx_kl','clip_fraction','entropy_loss','explained_variance']:assert 'train/'+k in metrics
            finite(list(metrics.values()))
            prev=checkpoint(m,i,x,prev,env)
            elapsed=now()-t
            rate=1024*i/(now()-start)
            result=dict(cycle=i,adam=prev['adam'],grad_norm_after_clip=norms,metrics=metrics,update_s=dt,
                env_s=env.env_s,env_rate=1024/env.env_s,inference_s=guard.infer,reset_s=env.reset_s,
                save_reload_s=prev['seconds'],elapsed=elapsed,train_rate=1024/elapsed,**cost())
            print(js(result),file=stats)
            print('Chu kỳ',i,metrics,rate)
            forecast(51200-i*1024,62400,min(rate,1024/elapsed))
    vec.close()
    return rate

@th.no_grad()
def evaluate(rate):
    saved=state()
    t=now()
    models={}
    for arm,i in [('Initial',0),('S0',10),('Final',50)]:
        d=F/('ck%02d'%i)
        assert sha(d/'model.zip')==read(d/'COMPLETE.json')['model']
        m=sb.PPO.load(d/'model.zip',device='cpu')
        m.policy.set_training_mode(False)
        models[arm]=m
    results=[]
    n=0
    with (F/'eval_steps.jsonl').open('x',buffering=1) as log,(F/'attempts.jsonl').open('x',buffering=1) as attempts:
        for c in read(F/'eval.json'):
            bind(c)
            for arm in c['arms']:
                idx=len(results)+1
                print(js(dict(attempt=idx,case=c['id'],arm=arm,clock=now())),file=attempts)
                rgen=np.random.default_rng(c['random_seed'])
                e=p.Proxy()
                reset=now()
                o,_=e.reset(seed=c['noise'],options={'case':c['id']})
                check_obs(o)
                reset=now()-reset
                rows=[]
                infer=sim=0.
                while not e.state.done:
                    assert e.state.tick<12000 and n<62400 and now()<12390
                    t0=now()
                    if arm=='Random':raw=rgen.uniform(-1,1,3).astype('f')
                    else:
                        mu=models[arm].policy.get_distribution(th.tensor(o[None])).distribution.mean
                        raw=mu.numpy()[0].copy()
                    a=np.clip(raw,-1,1)
                    if arm!='Random':eq(a,models[arm].predict(o,deterministic=True)[0])
                    infer+=now()-t0
                    old=e.state
                    n+=1
                    t0=now()
                    nxt,reward,term,trunc,info=e.step(a)
                    sim+=now()-t0
                    row=record(e,old,o,a,nxt,reward,term,trunc,info)
                    row.update(arm=arm,attempt=idx,raw=raw,step=n)
                    print(js(row),file=log)
                    rows.append(row)
                    o=nxt
                res=summary(rows,c)
                assert res['episode_complete']
                res.update(arm=arm,attempt=idx,reset_s=reset,inference_s=infer,env_s=sim,elapsed=now()-t,**cost())
                print(js(res),file=attempts)
                results.append(res)
                print('Đánh giá',idx,c['id'],arm,res['end'],len(rows),n)
                forecast(0,(52-idx)*1200,rate,n/(now()-t))
                e.close()
    restore(saved)
    compare(saved,state())
    save(F/'results.json',results)
    save(F/'scores.json',score(results,read(F/'eval.json')))
def score(results,cases):
    assert len(results)==52 and [(r['case'],r['arm']) for r in results]==[(c['id'],a) for c in cases for a in c['arms']]
    assert all(r['episode_complete'] and 0<r['length']<=1200 for r in results)
    arms={}
    for arm in ['Random','Initial','Final']:
        group=[r for r in results[:48] if r['arm']==arm]
        counts=Counter(r['end'] for r in group)
        agg={k:np.mean([r[k] for r in group],axis=0) for k in ['length','minimum','final','path','progress','seconds','return_to_date','clip_any','clipping','measured_sat','issued_sat','aligned','longest_s','turn']}
        agg['parts']={k:np.mean([r['parts'][k] for r in group]) for k in group[0]['parts']}
        agg['ratio']=np.mean([r['ratio'] for r in group if r['ratio'] is not None]) if any(r['ratio'] is not None for r in group) else None
        arms[arm]=dict(success=counts['goal'],attempted=len(group),valid=len(group),counts=counts,mean=agg,
            entries=sum(len(r['entries']) for r in group),reentries=sum(r['reentries'] for r in group),
            holds=Counter(e['kind'] for r in group for e in r['holds']),
            losses=Counter('+'.join(e['bad']) for r in group for e in r['lost']),
            early=[r['case'] for r in group if r['end']=='collision' and r['seconds']<=10],
            stationary=[r['case'] for r in group if r['path']<.1],
            rotation=[r['case'] for r in group if r['turn']>=2*math.pi],
            positive_non_goal=[r['case'] for r in group if r['return_to_date']>0 and r['end']!='goal'])
    paired={}
    for j,arm in enumerate(['Random','Initial']):
        pairs=[]
        for i in range(0,48,3):
            f,b=results[i+2],results[i+j]
            pairs.append(dict(case=f['case'],win=(f['end']=='goal')-(b['end']=='goal'),
                collision=(f['end']=='collision')-(b['end']=='collision'),
                delta_return=f['return_to_date']-b['return_to_date'],delta_distance=f['final']-b['final']))
        paired[arm]=dict(pairs=pairs,wtl=[sum(r['win']==k for r in pairs) for k in (1,0,-1)],
            delta=sum(r['win'] for r in pairs),collision=sum(r['collision'] for r in pairs))
    return dict(arms=arms,paired=paired,S0=results[48:],numeric=arms['Final']['success']>=8 and all(r['delta']>=3 for r in paired.values()))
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
        assert env.started==i+1 and row['case']==cases[i]['id']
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
    fields=dict(length=1,minimum=1.,final=1.,path=0.,progress=0.,seconds=.1,return_to_date=-1.,clip_any=0.,
      clipping=[0.]*3,measured_sat=[0.]*3,issued_sat=[0.]*3,aligned=0.,longest_s=0.,turn=0.,ratio=None,parts={'a':0.},
      entries=[],reentries=0,holds=[],lost=[],episode_complete=True,end='stuck')
    ev=read(F/'eval.json')
    test=[dict(case=c['id'],arm=a,**fields) for c in ev for a in c['arms']]
    assert score(test,ev)['numeric']==False
    with pytest.raises(AssertionError):score(test[:-1],ev)
    print('Kiểm kết nối đạt, không học',cost())
if __name__=='__main__':
    mode=sys.argv[1]
    print(mode,cost())
    if mode=='prepare':prepare()
    elif mode=='regression':regression()
    elif mode=='fixtures':fixtures()
    elif mode=='run':
        for line in (F/'lock.sha256').read_text().splitlines():
            h,f=line.split('  ',1)
            assert sha(Path(f))==h
        save(F/'start.json',cost())
        evaluate(train())
        print('Kết thúc',cost())
