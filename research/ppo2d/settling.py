"""Phép chấm thuần cho fixture. Không có đường gọi policy."""
import math as m
from dataclasses import dataclass
from physics import advance, extrema, local, rot
from limiter import require

@dataclass(frozen=True)
class Tail:
    ns: float = 0
    near_ns: float = 0
    pure: bool = False
    link: tuple = ()

    def check_chain(self):
        if self.link and self.link[0]:
            require(getattr(self,'_proof',None)==(repr(self),getattr(self,'_start',None)),'thời gian giữ')
            require(0<=self.ns<=min(10**9,self.link[1]*10000000),'tuổi phiên')

    def success(self):
        self.check_chain()
        return self.ns >= 10**9

    def attributed(self):
        return self.pure is True and bool(self.link) and self.success()

def exceeds(a,b,r):
    # So chính xác trên các giá trị biểu diễn, kể cả phép trừ tọa độ.
    from fractions import Fraction as F
    return sum((F(x)-F(y))**2 for x,y in zip(a,b,strict=True))>F(r)**2

def suffix(p,v,goal,radius,dt):
    # Chia theo cực trị, tìm lần vào cuối trên đoạn đơn điệu.
    x,y=local(p,goal)
    u,k,w=v
    nodes=[0.,*sorted(extrema(-w*(x*u+y*k),u*u+k*k-w*(y*u-x*k),w,dt)),dt]
    def outside(t):
        return exceeds(advance(p,v,t)[:2],goal,radius)
    if outside(dt):
        return 0.
    for i in reversed(range(len(nodes)-1)):
        if outside(nodes[i]):
            a,b=nodes[i:i+2]
            for _ in range(58):
                t=(a+b)*.5
                if outside(t): a=t
                else: b=t
            return dt-b
    return dt

def extend(prev,p,v,goal,*,health=True,contact=False,assisted=False,ns=10000000,proof=None):
    require(type(ns) is int and 0<ns<=10000000 and health is True and
            all(map(m.isfinite,(*p,*v,*goal))),'hạ tầng')
    require(type(contact) is type(assisted) is bool,'cờ')
    import limiter as q23
    pure=False
    link=()
    # Dấu hình học không cấp quyền quy nguyên nhân.
    if proof is None:
        require(not prev.link or prev.link[0]==0,'thiếu vết')
        if prev.link:
            require(prev.link[1]==tuple(p),'đứt quỹ đạo')
        link=(0,advance(p,v,ns/1e9))
    else:
        require(type(proof) is tuple and len(proof)==9,'vết')
        epoch,tick,source,authority,safety,watchdog,last,q,target=proof
        require(type(epoch) is type(tick) is type(last) is int and
                0<epoch<2**63 and 0<=tick<12000 and ns==10000000 and
                authority is True and type(safety) is type(watchdog) is bool
                and source in ('PPO_Q23','STOP'),'quyền')
        require(type(q) is tuple and len(q)==3 and all(type(pair) is tuple and
                q23.valid(i,*pair) for i,pair in enumerate(q)),'Q23')
        require(type(target) is tuple and len(target)==3 and all(type(x) is int
                and abs(x)<=u for x,u in zip(target,q23.U)),'đích lệnh')
        if tick:
            prev.check_chain()
            require(prev.link[:2]==(epoch,tick) and prev.link[2:4]==(tuple(p),tuple(goal)),
                    'đứt quỹ đạo')
            old,prior,old_target,blocked=prev.link[4:]
            require(not blocked and (tick%10==0 or target==old_target),'đứt lệnh')
        else:
            require(repr(prev)==repr(Tail()),'khởi đầu')
            old,prior=q23.REST,0
        updated=tick>0 and tick%2==0
        expected=q23.update(old,target,(tick-prior)*10000000) if updated else old
        require(last==(tick if updated else prior) and q==expected and
                tuple(v)==q23.velocity(q),'issued')
        assisted |= safety or watchdog or source!='PPO_Q23'
        pure=(tick==0 or prev.pure) and not assisted and not contact
        link=(epoch,tick+1,advance(p,v,.01),tuple(goal),q,last,target,contact)
    def bind(result):
        if proof is not None:
            # Chỉ có trong RAM. Phục hồi phải tính lại từ chuỗi đã kiểm.
            start=tick*ns+ns-result.ns
            if result.ns and prev.ns and not assisted and result.ns==min(1e9,prev.ns+ns):
                start=prev._start
            object.__setattr__(result,'_start',start)
            object.__setattr__(result,'_proof',(repr(result),start))
        return result
    if assisted:
        prev=Tail()
    if contact or exceeds(v[:2],(0,0),.03) or abs(v[2])>.05:
        return bind(Tail(0,0,pure,link))
    def tail(old,r):
        dt=ns/1e9
        t=suffix(p,v,goal,r,dt)
        return min(1e9,old+ns if t==dt else t*1e9)
    return bind(Tail(tail(prev.ns,.05),tail(prev.near_ns,.15),pure,link))

def phi(d,h):
    return 3*m.expm1(-d/1.5)+.5*h

def score(a,d,pre,h,v,w,c,last,issued,reason):
    require(reason in (None,'goal','collision','stuck','OOB','horizon') and
            len(last)==len(issued)==3 and min(a,d,c,v)>=0 and
            all(m.isfinite(x) for x in (a,d,pre,h,v,w,c,*last,*issued)) and
            all(abs(x)<=1 for x in (*last,*issued)) and
            0<=pre<=1 and 0<=h<=1,'dữ liệu thưởng')
    sat=lambda x:min(1,max(0,x))
    C=sat((.30-c)/.30)
    S=sum((x-y)**2 for x,y in zip(issued,last))
    g=sat((.20-d)/.15)
    E=.75*sat((v-.03)/.22)+.25*sat((abs(w)-.05)/.75)
    L=.01+.01*d/(d+.1)+.02*C+.05*S+.02*g*E
    A=max(-1,min(1,2*(a-d)))-.01-.2*C-min(1,.05*S)+dict(goal=15,collision=-15,stuck=-3).get(reason,0)
    terminal=reason not in (None,'horizon')
    R=(15 if reason=='goal' else -15) if terminal else -L
    next_phi=0 if terminal else phi(d,h)
    return dict(A=A,V1=R+.995*next_phi-phi(a,pre),S=S,L=L,C=C,gE=g*E,
                R=R,old_phi=phi(a,pre),next_phi=next_phi)

def timeout_target(raw,reason,terminal_value=None,*,key,seen):
    require(type(key) is tuple and len(key)==2 and
            all(type(x) is int and 0<x<2**63 for x in key) and key[1]<=1200,'ID')
    require(reason in (None,'goal','collision','stuck','OOB','horizon'),'reason')
    require(type(seen) is set and key not in seen,'bootstrap lặp')
    require(type(raw) in (int,float) and m.isfinite(raw),'reward')
    if reason=='horizon':
        require(type(terminal_value) in (int,float) and m.isfinite(terminal_value),'thiếu V cuối')
        raw=raw+.995*terminal_value
        require(m.isfinite(raw),'bootstrap')
    else:
        require(terminal_value is None,'sai cờ')
    seen.add(key)
    return raw

class Goal:
    def __init__(self):
        self.binding=None
        self.epoch=0
        self.last=-1

    def bind(self,identity,stamp,frame,q,pose,pose_stamp):
        self.binding=None
        require(type(identity) is type(stamp) is type(pose_stamp) is int and
                self.epoch<identity<2**63 and 0<=stamp<2**63,'đích')
        require(frame in ('odom','base_link') and stamp==pose_stamp and len(q)==2
                and len(pose)==3 and all(map(m.isfinite,(*pose,*q))),'đích')
        g=tuple(q) if frame=='odom' else tuple(a+b for a,b in zip(pose,rot(pose[2],*q)))
        require(all(map(m.isfinite,g)),"đích")
        self.epoch,self.last=identity,stamp
        self.pose=tuple(pose)
        self.binding=(identity,stamp,g)
        return g

    def at(self,identity,t,p,continuous=True,*,ref=None):
        if (continuous is not True or not self.binding or type(identity) is not int
                or type(t) is not int or identity!=self.binding[0]
                or not self.last<=t<2**63 or len(p)!=3 or not all(map(m.isfinite,p))):
            self.binding=None
            raise ValueError('mất phiên')
        result=local(p,self.binding[2])
        if ref is not None and ref!=result:
            self.binding=None
            raise ValueError('tham chiếu')
        require(t!=self.last or self.pose==tuple(p),"pose xung đột")
        self.pose=tuple(p)
        self.last=t
        return result

def research_score(arm,a,d,pre,h,v,w,c,last,issued,reason):
    """A/B chỉ ở nhánh nghiên cứu C. V1 giữ nguyên thứ tự phép toán."""
    require(arm in ('A','B'),'nhánh thưởng')
    s=score(a,d,pre,h,v,w,c,last,issued,reason)
    if arm=='A':
        return s
    if reason not in (None,'horizon') or d>=.20:
        s['V2']=s['V1']
        s['base_V2']=s['R']
        return s
    sat=lambda x:min(1,max(0,x))
    g=sat((.20-d)/.15)
    ev=sat((v-.03)/.22)
    ew=sat((abs(w)-.05)/.75)
    l0=.01+.01*d/(d+.10)+.02*s['C']+.05*s['S']
    base=-l0-g*(.040*ev+.080*ew)+.005*h
    s.update(base_V2=base,V2=base+.995*s['next_phi']-s['old_phi'])
    return s
