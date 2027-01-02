"""Khung C03, giao dịch đồng bộ. Tọa độ thật chỉ ở phía mô phỏng và chấm."""
from dataclasses import dataclass
from decimal import Decimal
from math import dist,isfinite
from pathlib import Path
from random import Random
import json
import numpy as np
import gymnasium as gym
import limiter as lim
from limiter import require
from physics import advance,encoder,gap,settled,sweep
from sensor import SRC,Sample,assemble,rays
from settling import Tail,extend,score,exceeds

CASES=json.loads(Path(__file__).with_name('fixtures.json').read_text())
PAIR=json.loads(Path(__file__).with_name('scenes.json').read_text())
CASES[PAIR['pair']]=[PAIR['start'],PAIR['goal']]
CASES['oob']=[[0,0,0],[0,1]]
CASES['loop']=[[0,0,0],[2,2]]
CASES['last4']=[[3.6448,0,0],[2,0]]
CASES['last0']=[[3.6438,0,0],[2,0]]
ZERO=(0.,0.,0.)
ROOM=(-4.,4.,-4.,4.)

def inside(p,area):
    l,r,b,t=area
    return l<=p[0]<=r and b<=p[1]<=t

def scene(case,name):
    # Chỉ tạo ca biên tổng hợp từ số mm nguyên, không sinh tập train/V.
    if isinstance(case,tuple):
        domain,mm=case
        require(domain=='C0_FIXTURE' and name=='empty' and type(mm) is int
                and 65<=mm<=120,'miền C0')
        return ZERO,(mm/1000.,0.),(),ROOM
    require(case in CASES and name in PAIR['boxes'],'ID')
    p,g=map(tuple,CASES[case])
    area=(-.05,.05,-2.,2.) if case=='oob' else ROOM
    box=tuple(PAIR['boxes'][name] or ())
    require(len(p)==3 and len(g)==2 and all(map(isfinite,(*p,*g,*box))) and
            inside(g,area) and inside(p,area) and all(abs(a)<4 for a in g),'cảnh')
    if box:
        l,r,b,t=box
        require(-4<l<r<4 and -4<b<t<4 and not inside(g,box),'hộp hoặc đích')
    require(gap(p,box)[0]>0,'chồng lấn')
    return p,g,box,area

def stuck(hist):
    if len(hist)!=101:
        return False
    require(all(b[0]-a[0]==10 for a,b in zip(hist,hist[1:])),'clock')
    return (Decimal(str(hist[0][2]))-Decimal(str(hist[-1][2]))<Decimal('.1') and
            all(dist(a[1],b[1])<.1 for i,a in enumerate(hist) for b in hist[:i]))

def finish(contact,success,oob,frozen,tick):
    for test,name in zip((contact,success,oob,frozen,tick>=12000),
                         ('collision','goal','OOB','stuck','horizon')):
        if test:
            return name,name!='horizon',name=='horizon'
    return None,False,False

@dataclass(frozen=True)
class State:
    epoch:int
    tick:int
    p:tuple
    estimate:tuple
    distance:float
    history:tuple
    limiter:tuple=lim.REST
    issued_tick:int=0
    hold:Tail=Tail(pure=False)
    contact:tuple=()
    done:bool=False
    instantaneous:tuple=ZERO
    within_5cm:int=0

def observe(s,goal,box,measured,contact_tick=None):
    def tag(t,data,src):
        return Sample(s.epoch,t,t*10000000,data,src)
    packets=(tag(s.tick,rays(s.p,box),SRC),tag(s.tick,(s.estimate,measured),'FK'),
             tag(s.issued_tick,lim.norm(s.limiter),'Q23'))
    return assemble(s.epoch,s.tick,goal,*packets,contact_tick=contact_tick),packets

from weakref import WeakKeyDictionary
from settling import suffix

# Tách khỏi __dict__ phiên. Không phải neo bền qua mất tiến trình.
_sources=WeakKeyDictionary()

def physical_tail(rows,goal):
    total=0
    for t,p,v,hit,proof in reversed(rows):
        if hit or proof[2:6]!=('PPO_Q23',True,False,False) or exceeds(v[:2],(0,0),.03) or abs(v[2])>.05:
            break
        dt=suffix(p,v,goal,.05,.01)
        if dt!=.01:
            value=dt*1e9
            for _ in range(total//10000000):value+=10000000
            return value
        total+=10000000
    return total

class Fixture(gym.Env):
    metadata={'render_modes':[]}
    def __init__(self,case='origin',branch='A'):
        require(branch in ('A','B','C'),'nhánh')
        self.branch=branch
        self.default=case
        self.state=None
        self._epoch=0
        self._record=None
        self.action_space=gym.spaces.Box(-1.,1.,(3,),np.float32)
        self.observation_space=gym.spaces.Box(np.r_[np.zeros(73),-np.ones(8)].astype('f'),np.ones(81,'f'))

    def reset(self,*,seed=None,options=None):
        opts={} if options is None else options
        require(type(opts) is dict and set(opts)<={'case','box'},'options')
        case=opts.get('case',self.default)
        name=opts.get('box','empty')
        p,g,box,area=self.layout(case,name)
        if self in _sources:
            require(self._epoch==_sources[self][0],'phiên lùi')
        epoch=self._epoch+1
        super().reset(seed=seed)
        key=seed if seed is not None else int(self.np_random.integers(2**63))
        rng=Random(key)
        bias=self.bias or tuple(rng.gauss(0.,s) for s in (.005,.005,.010))
        estimate=tuple(a+b for a,b in zip(p,bias))
        d=dist(p[:2],g)
        s=State(epoch,0,p,estimate,d,((0,p[:2],d),))
        (obs,_),packets=observe(s,g,box,encoder(ZERO,.01)[1])
        self.terms=None
        self.session=(epoch,case,name,g,box,area)
        self.last_command=packets[2]
        self.profile=(case,name,key,'Random MT19937 gauss',bias,SRC)
        self.goal,self.box,self.area=g,box,area
        self.state,self.packets,self.last_ticks,self.diagnostic=s,packets,(),None
        self._epoch=epoch
        self._record=self._snapshot()
        _sources[self]=(epoch,self._record,())
        return obs,{'tick':0}

    layout=staticmethod(scene)
    bias=None

    def _snapshot(self):
        s=self.state
        return repr((self._epoch,self.branch,self.profile,self.session,self.goal,self.box,
                     self.area,s,getattr(s.hold,'_start',None),self.packets,self.last_command))

    def _check(self):
        require(self in _sources and self.state is not None,'phiên khóa')
        epoch,record,rows=_sources[self]
        require(epoch==self._epoch and record==self._record==self._snapshot(),'lịch sử giữ')
        require(len(rows)==min(100,self.state.tick) and
                (not rows or rows[-1][0]+1==self.state.tick),'mất nhịp')
        self.state.hold.check_chain()

    def restore_trace(self,actions,expected):
        # Dữ liệu trơ đã ghim. Chỉ dựng lại từ reset, không gán đuôi H từ đĩa.
        from dataclasses import asdict
        from util import serial
        from copy import deepcopy
        try:
            self._check()
            require(self.state.tick==0,'chỉ từ đầu phiên')
            tmp=deepcopy(self)
            _sources[tmp]=_sources[self]
            for a in actions:
                tmp.step(a)
            tmp._check()
            require(serial(asdict(tmp.state))==serial(expected),'lệch lịch sử')
            self._check()
            _sources[self]=_sources[tmp]
            self.__dict__=vars(tmp).copy()
            return self.state
        except BaseException:
            _sources.pop(self,None)
            self.state=self.terms=self._record=None
            raise

    reward_arm=None

    def reward(self,*args):
        if self.reward_arm is None:
            parts=score(*args)
            return parts['A' if self.branch=='A' else 'V1'],parts
        from settling import research_score
        require(self.branch=='C','chỉ nhánh C')
        parts=research_score(self.reward_arm,*args)
        return parts['V1' if self.reward_arm=='A' else 'V2'],parts

    def step(self,action):
        old=self.state
        if old is None or old.done:
            raise gym.error.ResetNeeded('Cần reset')
        from copy import deepcopy
        self._check()
        old=deepcopy(old)
        target=lim.decode(action)
        self._check()
        require((old.epoch,*self.profile[:2],self.goal,self.box,self.area)==self.session,'phiên cảnh')
        require(self.packets[2] is self.last_command and self.last_command.data==lim.norm(old.limiter)
                and old.issued_tick==self.last_command.tick,'lệnh không khớp')
        require(old.history[-1]==(old.tick,old.p[:2],old.distance),'lịch sử')
        require(self.packets[1].data[0]==old.estimate,'pose tại cutoff')
        require(old.tick==0 or old.hold.link[:5]==(old.epoch,old.tick,old.p,self.goal,old.limiter),
                'phiên, pose hoặc lệnh')
        assemble(old.epoch,old.tick,self.goal,*self.packets)
        p,est,q,last,hold=old.p,old.estimate,old.limiter,old.issued_tick,old.hold
        records=[]
        events=[]
        physics=list(_sources[self][2])
        contact=()
        contact_tick=None
        try:
            for t in range(old.tick,old.tick+10):
                if not contact and t and t%2==0:
                    q=lim.update(q,target,(t-last)*10000000)
                    last=t
                v=ZERO if contact else lim.velocity(q)
                dt,hit=(0.,None) if contact else sweep(p,v,self.box)
                if not contact:
                    proof=(old.epoch,t,'PPO_Q23',True,False,False,last,q,target)
                    physics.append((t,p,v,bool(hit),proof))
                    hold=extend(hold,p,v,self.goal,contact=bool(hit),proof=proof)
                events.append((p,v,hold.ns,bool(hit),not contact))
                p=advance(p,v,dt)
                if hit:
                    contact_tick=t
                    contact=(t/100+dt,hit,p)
                delta,measured=encoder(v,dt)
                est=advance(est,measured,.01)
                records.append((t,last,q,dt,delta,measured,p))
            tick=old.tick+10
            d=dist(p[:2],self.goal)
            hist=old.history[-100:]+((tick,p[:2],d),)
            self._check()
            hold.check_chain()
            physics=tuple(physics[-100:])
            if not contact:
                require(hold.ns==physical_tail(physics,self.goal),'đuôi không có chứng cứ')
            reason,term,trunc=finish(contact,hold.attributed(),not inside(p,self.area),stuck(hist),tick)
            s=State(old.epoch,tick,p,est,d,hist,q,last,hold,contact,term or trunc,
                    ZERO if contact else lim.velocity(q),old.within_5cm+int(not exceeds(p[:2],self.goal,.05)))
            (obs,c),packets=observe(s,self.goal,self.box,measured,contact_tick)
            self._check()
            hold.check_chain()
            reward,result=self.reward(old.distance,d,old.hold.ns/1e9,hold.ns/1e9,
                         dist(v[:2],ZERO[:2]),v[2],c,lim.norm(old.limiter),lim.norm(q),reason)
            info=dict(tick=tick,reason=reason,dt_step=.1,travel_s=sum(x[3] for x in records),
                      parts=result,T5=reason=='goal',attribution=None,local_q23=hold.attributed())
        except Exception as exc:
            self.diagnostic=(old.epoch,old.tick,contact,str(exc))
            raise
        self._check()
        self.events=events
        self.state,self.last_ticks,self.packets,self.terms=s,tuple(records),packets,result
        self.last_command=packets[2]
        self._record=self._snapshot()
        _sources[self]=(self._epoch,self._record,physics)
        return obs,reward,term,trunc,info
