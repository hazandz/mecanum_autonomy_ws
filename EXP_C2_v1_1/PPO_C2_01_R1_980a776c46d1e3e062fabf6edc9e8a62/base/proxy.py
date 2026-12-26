"""Proxy 2D cô lập. Thời gian nguyên 10 ms, SI, trục y trái."""
from math import cos, sin, hypot, dist, fsum
from dataclasses import dataclass, replace
from decimal import Decimal
from pathlib import Path
import json
import numpy as np
import gymnasium as gym

CASES = json.loads(Path(__file__).with_name("fixtures.json").read_text())
V = np.array([.25, .20, .80])
A = np.array([.50, .50, 1.])
BORDER = 3.77
ANGLES = np.arange(-180, 180)
ZERO = (0., 0., 0.)


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def decode(action):
    require(type(action) is np.ndarray and action.shape == (3,) and
            action.dtype == np.float32 and np.isfinite(action).all() and
            (np.abs(action) <= 1).all(), "action")
    return action * V


def advance(p, twist, h):
    x, y, yaw = p
    a, b, w = twist
    mid = yaw + w*h/2
    return (x+h*(a*cos(mid)-b*sin(mid)), y+h*(a*sin(mid)+b*cos(mid)), yaw+w*h)


def move(p, v, target, h=.01):
    """Nội suy trên đoạn quét. Trả cả vận tốc phát và phần thời gian đã đi."""
    require(max(map(abs,p[:2])) <= BORDER, "pose")
    # Khi đích nằm trong khoảng, giữ đích chính xác để tránh sai số khi đảo dấu.
    delta = target-v
    nxt = np.where(np.abs(delta)<=A*h,target,np.array(v)+np.clip(delta,-A*h,A*h))
    avg = (np.array(v)+nxt)/2
    end = advance(p, avg, h)
    hits = []
    for i in (0, 1):
        if abs(p[i]) == BORDER:
            hits.append((0., i, p[i]))
        # Sai số cộng dồn ở mép khi đi ra, tối đa 4 ULP (~1,8e-15 m).
        elif abs(end[i])>=BORDER or (abs(end[i])>abs(p[i]) and
                                     BORDER-abs(end[i])<=4*np.spacing(BORDER)):
            wall = BORDER if end[i] > 0 else -BORDER
            hits.append((min(1.,(wall-p[i])/(end[i]-p[i])), i, wall))
    if not hits:
        return end, tuple(nxt), avg, 1., False
    frac, axis, edge = min(hits)
    stop = [x+(y-x)*frac for x,y in zip(p,end)]
    stop[axis] = edge
    return tuple(stop), tuple(nxt), avg, frac, True


def rays(p):
    x, y, yaw = p
    a = np.deg2rad(ANGLES)+yaw
    def wall(z, direction):
        return np.divide(np.where(direction>0,4-z,-4-z), direction,
                         out=np.full(360,np.inf), where=direction!=0)
    r = np.minimum(wall(x,np.cos(a)),wall(y,np.sin(a)))
    return np.where(r>8,np.inf,r)


@dataclass(frozen=True)
class Sample:
    epoch: int
    tick: int
    data: tuple


def sectors(angles, ranges, limits):
    require(limits == (.10,8.) and np.array_equal(angles,ANGLES), "lưới")
    r = np.asarray(ranges)
    require(r.shape==(360,) and (r>=.10).all() and np.isfinite(r).any()
            and ((r<=8)|np.isposinf(r)).all(), "tia")
    clipped = np.minimum(r,8)
    return clipped.reshape(72,5).min(axis=1)/8, max(0.,float(clipped.min())-.23)


def reference(p, goal):
    x,y,yaw = p
    dx,dy = goal[0]-x,goal[1]-y
    d = hypot(dx,dy)
    if d == 0:
        return (0.,0.,1.)
    return (min(1.,d/10), (dy*cos(yaw)-dx*sin(yaw))/d, (dx*cos(yaw)+dy*sin(yaw))/d)


def assemble(epoch,tick,goal,scan,odom,command):
    for s in (scan,odom,command):
        require((s.epoch,s.tick)==(epoch,tick), "epoch/tick")
    laser,c = sectors(*scan.data)
    estimate,measured = odom.data
    require(len(estimate)==3 and len(goal)==2 and np.isfinite((*estimate,*goal)).all(),"odom")
    for triple in (measured,command.data):
        require(np.shape(triple)==(3,) and (np.abs(triple)<=V).all(),"twist")
    obs = np.concatenate((laser,reference(estimate,goal),measured/V,command.data/V)).astype(np.float32)
    require(obs.shape==(81,) and np.isfinite(obs).all() and (np.abs(obs)<=1).all(),"obs")
    return obs,c


def measure(seed,case,tick,v):
    rng = np.random.default_rng([tick,*case.encode(),seed])
    noisy = v+rng.normal(0,[.002,.002,.005])
    return tuple(np.clip(noisy,-V,V)), tuple((np.abs(noisy)>V).astype(int))


def terms(delta,c,issued,previous,reason):
    u = (np.asarray(issued)-previous)/V
    return dict(progress=float(np.clip(2*delta,-1,1)),time=-.10*.1,
                clearance=-.20*max(0.,(.30-c)/.30),
                smooth=float(np.clip(-.005*np.dot(u,u)/.1,-1,0)),
                terminal={"collision":-15.,"goal":15.,"stuck":-3.}.get(reason,0.))


def stuck(hist):
    if len(hist)!=101 or any(b[0]-a[0]!=10 for a,b in zip(hist,hist[1:])):
        return False
    if Decimal(str(hist[0][2]))-Decimal(str(hist[-1][2]))>=Decimal(".1"):
        return False
    return all(hypot(x-a,y-b)<.1 for i,(_, (x,y),_) in enumerate(hist)
               for _,(a,b),_ in hist[:i])


def outside(x,y):
    return not (-4<x<4 and -4<y<4)


def finish(contact,success,oob,frozen,tick):
    for test,name in zip((contact,success,oob,frozen,tick>=12000),
                         ("collision","goal","OOB","stuck","horizon")):
        if test:
            return name,name!="horizon",name=="horizon"
    return None,False,False


@dataclass(frozen=True)
class Diagnostics:
    """Kênh kín, không đóng gói trong observation hay info."""
    minimum: float = float("inf")
    active: tuple = ()
    start: int | None = None
    longest: int = 0
    entries: int = 0
    events: tuple = ()
    fast: bool = False
    down: int | None = None
    kind: str | None = None
    path: float = 0.
    lateral: float = 0.
    aligned: float = 0.

    @property
    def ratio(self):
        return self.lateral/self.path if self.path else None

    def sample(self,t,d,v,contact=False,healthy=True):
        speed = hypot(*v[:2])
        bad = tuple(k for k,b in (("xa",d>.15),("nhanh",speed>.03),
                                    ("quay",abs(v[2])>.05),("contact",contact),
                                    ("lỗi",not healthy)) if b)
        events = self.events
        if t==0 or bad!=self.active:
            events += ((t,bad),)
        down = t if "nhanh" in self.active and speed<=.03 else self.down
        start = kind = None
        if not bad:
            start = t if self.start is None else self.start
            kind = self.kind if self.start is not None else (
                "luôn chậm" if not self.fast else
                "hạ tốc" if down is not None and t-down<=100 else "chậm từ trước")
        return replace(self,minimum=min(d,self.minimum),active=bad,start=start,
                       longest=max(self.longest,0 if start is None else t-start),
                       entries=self.entries+int(d<=.15 and (t==0 or "xa" in self.active)),
                       events=events,fast=self.fast or speed>.03,down=down,kind=kind)

    def travel(self,p,q,avg,duration,goal):
        # Góc giữa đoạn, không cộng phần đứng sau va chạm.
        mid = tuple((a+b)/2 for a,b in zip(p,q))
        s = reference(mid,goal)[1] if mid[:2]!=tuple(goal) else 0.
        return replace(self,path=self.path+dist(p[:2],q[:2]),
                       lateral=self.lateral+abs(avg[1])*duration,
                       aligned=self.aligned+avg[1]*s*duration)


@dataclass(frozen=True)
class State:
    epoch: int
    tick: int
    p: tuple
    estimate: tuple
    distance: float
    history: tuple
    diag: Diagnostics
    v: tuple = ZERO
    issued: tuple = ZERO
    measured: tuple = ZERO
    saturation: tuple = (0,0,0)
    contact: bool = False
    done: bool = False


def observe(epoch,tick,goal,ranges,estimate,measured,issued):
    def tag(*data):
        return Sample(epoch,tick,data)
    return assemble(epoch,tick,goal,tag(ANGLES,ranges,(.1,8.)),
                    tag(estimate,measured),tag(*issued))


class Proxy(gym.Env):
    def __init__(self,case="origin"):
        self.default = case
        self.state = None
        self.action_space = gym.spaces.Box(-1.,1.,(3,),np.float32)
        self.observation_space = gym.spaces.Box(np.r_[np.zeros(73),-np.ones(8)].astype("f"),
                                                 np.ones(81,"f"))

    def reset(self,*,seed=None,options=None):
        super().reset(seed=seed)
        case = (options or {}).get("case",self.default)
        p,g = map(tuple,CASES[case])
        require(max(map(abs,p[:2]))<BORDER and np.isfinite((*p,*g)).all(),"manifest")
        epoch = 1 if self.state is None else self.state.epoch+1
        d = dist(p[:2],g)
        estimate = tuple(float(x) for x in p)
        s = State(epoch,0,p,estimate,d,((0,p[:2],d),),Diagnostics().sample(0,d,ZERO))
        obs,_ = observe(epoch,0,g,rays(p),estimate,ZERO,ZERO)
        self.noise_seed = seed if seed is not None else int(self.np_random.integers(2**32))
        self.case,self.goal,self.state = case,g,s
        return obs,{"tick":0}

    def step(self,action):
        old = self.state
        if old is None or old.done:
            raise gym.error.ResetNeeded("Cần reset")
        target = decode(action)
        p,v,diag = old.p,old.v,old.diag
        tick = old.tick+10
        for t in range(old.tick+1,tick+1):
            q,issued,avg,f,hit = move(p,v,target)
            diag = diag.travel(p,q,avg,.01*f,self.goal)
            p,v = q,ZERO if hit else issued
            d = dist(p[:2],self.goal)
            diag = diag.sample(t,d,issued,hit)
            if hit:
                break
        measured,sat = measure(self.noise_seed,self.case,tick,v)
        estimate = advance(old.estimate,(np.array(old.measured)+measured)/2,.1)
        hist = old.history[-100:]+((tick,p[:2],d),)
        success = diag.start is not None and tick-diag.start>=100
        reason,term,trunc = finish(hit,success,outside(*p[:2]),stuck(hist),tick)
        new = State(old.epoch,tick,p,estimate,d,hist,diag,v,issued,measured,
                    tuple(np.add(old.saturation,sat)),hit,term or trunc)
        obs,c = observe(old.epoch,tick,self.goal,rays(p),estimate,measured,issued)
        parts = terms(old.distance-d,c,issued,old.issued,reason)
        raw = fsum(parts.values())
        require(np.isfinite(raw) and abs(raw-sum(parts.values()))<=1e-6,"reward")
        info = dict(tick=tick,reason=reason,raw=raw,parts=parts)
        self.state = new
        return obs,raw,term,trunc,info
