"""Chỉ sao chép các biến đã có của SB3. Không tính lại phân phối để ghi log."""
import inspect, textwrap, json, types, io, ast
import numpy as np
import torch as th
from stable_baselines3 import PPO

def instrument():
    src=textwrap.dedent(inspect.getsource(PPO.train))
    points={
        'actions = rollout_data.actions':'self.observer.begin(epoch,rollout_data)',
        'if self.target_kl is not None and approx_kl_div > 1.5 * self.target_kl:':'self.observer.capture(rollout_data,log_prob,advantages,approx_kl_div,clip_fraction,entropy_loss,loss,ratio)',
        'continue_training = False':'self.observer.end(True)',
        'self.policy.optimizer.step()':'self.observer.end(False)'}
    lines=[]
    for line in src.splitlines():
        tag=line.strip()
        if tag not in points:
            lines.append(line)
            continue
        extra=line[:len(line)-len(line.lstrip())]+points.pop(tag)
        lines.extend([line,extra] if tag.endswith('step()') else [extra,line])
    assert not points
    modified='\n'.join(lines)
    assert ast.dump(ast.parse(src))==ast.dump(ast.parse('\n'.join(l for l in lines if 'self.observer.' not in l)))
    scope=dict(PPO.train.__globals__)
    exec(compile(modified,'<SB3 2.7.0 + ghi log>','exec'),scope)
    return scope['train'],modified

class Observer:
    def __init__(self,m,cycle,stream,rows,guard,steps,rng):
        self.m,self.cycle,self.stream,self.rows=m,cycle,stream,rows
        self.guard,self.steps,self.rng=guard,steps,rng
        self.n=0
        self.cover=set()
        self.blocked=False
        self.used=0
        self.pending=None
    def attach(self):
        m=self.m
        buf=m.rollout_buffer
        old=buf._get_samples
        def samples(idx,*a,**kw):
            self.guard()
            if hasattr(self,'budget'):
                self.budget.take('mb',self.cycle,self.n+1)
            self.idx=idx.copy()
            return old(idx,*a,**kw)
        buf._get_samples=samples
        m.observer=self
        m.train=types.MethodType(instrument()[0],m)
    def detach(self):
        del self.m.rollout_buffer._get_samples,self.m.observer,self.m.train
    def begin(self,epoch,d):
        self.guard()
        assert not self.blocked and self.pending is None and self.n<160
        assert epoch==self.n//16 and len(set(self.idx.tolist()))==len(self.idx)==64
        if self.n%16==0:self.seen=set()
        assert not self.seen.intersection(self.idx)
        self.seen.update(self.idx)
        rows=[self.rows[k] for k in self.idx]
        for field,name in [('raw','actions'),('obs','observations'),('logp','old_log_prob'),('adv','advantages'),('ret','returns')]:
            assert np.array_equal([r[field] for r in rows],getattr(d,name).detach().numpy()),field
        self.n+=1
        self.before_rng=self.rng()
        self.pending=dict(cycle=self.cycle,epoch=epoch+1,batch=(self.n-1)%16+1,order=self.n,
                          ids=self.idx.tolist(),attempted=True,adam_before=self.steps(self.m))
    def capture(self,d,lp,adv,kl,cf,el,loss,ratio):
        self.guard()
        m=self.m
        lr=m.policy.optimizer.param_groups[0]['lr']
        assert lr==m.lr_schedule(m._current_progress_remaining)==3e-5
        self.pending.update(ratio=ratio.detach().tolist(),old=d.old_log_prob.detach().tolist(),new=lp.detach().tolist(),
            adv=d.advantages.detach().tolist(),normalized=adv.detach().tolist(),
            kl=float(kl),clip=cf,lr=lr,std=m.policy.log_std.detach().exp().tolist(),
            entropy=-el.detach().item(),loss=loss.detach().item())
        json.dumps(self.pending,allow_nan=False)
        assert self.before_rng==self.rng()
    def end(self,blocked):
        self.guard()
        p=self.pending
        assert blocked==(p['kl']>.03)
        n=self.steps(self.m)
        assert n==p['adam_before']+int(not blocked)
        assert self.before_rng==self.rng()
        p.update(adam_after=n,blocked=blocked,updated=not blocked)
        self.blocked=blocked
        if not blocked:
            self.cover.update(p['ids'])
            self.used+=1
        print(json.dumps(p,allow_nan=False,separators=(',',':')),file=self.stream)
        self.pending=None

def fixture(m,guard,steps,rng):
    from types import SimpleNamespace as NS
    from stable_baselines3.common.buffers import RolloutBuffer
    src=instrument()[1]
    assert src.count('self.observer.')==4
    print(src)
    def makebuf():
        buf=RolloutBuffer(1024,m.observation_space,m.action_space,device='cpu')
        buf.full=True
        buf.log_probs[:,0]=np.arange(1024)
        buf.advantages[:,0]=np.arange(1024)*.01
        return buf
    buf=makebuf()
    rows=[dict(raw=buf.actions[i,0],obs=buf.observations[i,0],logp=buf.log_probs[i,0],adv=buf.advantages[i,0],ret=buf.returns[i,0]) for i in range(1024)]
    original=m.rollout_buffer
    initial=np.random.get_state()
    expected=[x.old_log_prob.tolist() for _ in range(2) for x in makebuf().get(64)]
    after=rng()
    np.random.set_state(initial)
    m.rollout_buffer=buf
    count=[0]
    out=io.StringIO()
    obs=Observer(m,1,out,rows,guard,lambda _:count[0],rng)
    obs.attach()
    for epoch in range(2):
        for i,d in enumerate(buf.get(64)):
            assert d.old_log_prob.tolist()==expected[epoch*16+i]
            obs.begin(epoch,d)
            adv=(d.advantages-d.advantages.mean())/(d.advantages.std()+1e-8)
            v=adv.clone().requires_grad_()
            keep=v.detach().clone()
            blocked=(epoch,i)==(1,15)
            obs.capture(d,d.old_log_prob,v,.031 if blocked else .03,0.,th.tensor(1.),th.tensor(0.),th.ones_like(v))
            assert th.equal(v,keep) and v.grad is None and v.requires_grad
            count[0]+=int(not blocked)
            obs.end(blocked)
    obs.detach()
    m.rollout_buffer=original
    last=json.loads(out.getvalue().splitlines()[-1])
    assert after==rng() and obs.used==31 and len(obs.cover)==1024 and last['blocked'] and not last['updated']
    assert steps(m)==0 and all(q.grad is None for q in m.policy.parameters())
    print('Fixture hai epoch, thứ tự, RNG, ngưỡng KL, ID, độ phủ, trạng thái gradient đạt. Không gọi Adam.')
