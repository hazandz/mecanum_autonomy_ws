"""Proxy 2D cô lập. Thời gian nguyên 10 ms, SI, trục y trái."""
from math import cos, sin, hypot, dist, fsum
from dataclasses import dataclass, replace
from decimal import Decimal, localcontext
from pathlib import Path
import json
import numpy as np
import gymnasium as gym
from geometry import Box, segment, validate

CASES = json.loads(Path(__file__).with_name("fixtures.json").read_text())
_pair = json.loads(Path(__file__).resolve().parents[1].joinpath("scenes.json").read_text())
CASES[_pair["pair"]] = [_pair["start"], _pair["goal"]]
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


def _decimal(x):
    return Decimal(str(x))


# Với lệnh float32 nhỏ nhất (~1e-45), hệ số .2 và dt=.01,
# bình phương dịch chuyển một tick có thể nhỏ cỡ 1e-96.
# 160 chữ số giữ cả hạng này và phần có nghĩa của hai thừa số
# float64 khi so với ngưỡng SI. Không nới ngưỡng theo sai số.
PRECISION = 160


def _distance(xy, goal):
    with localcontext(prec=PRECISION):
        return sum((_decimal(x)-_decimal(g))**2 for x,g in zip(xy,goal)).sqrt()


def _sweep(p, v, target, h=.01, box=None):
    """Giữ x,y thập phân qua các tick. Góc giữa đoạn vẫn dùng sin, cos như advance."""
    edge = _decimal(BORDER)
    require(max(map(abs,p[:2])) <= edge, "pose")
    dt = _decimal(h)
    speeds = tuple(map(_decimal, v))
    limits = tuple(_decimal(a)*dt for a in A)
    nxt = tuple(min(u+dv, max(u-dv, _decimal(want)))
                for u,dv,want in zip(speeds,limits,target))
    a,b,w = ((u+z)/2 for u,z in zip(speeds,nxt))
    avg = np.array([a,b,w], dtype=float)
    issued = tuple(map(float,nxt))
    mid = p[2]+avg[2]*h/2
    c,s = _decimal(cos(mid)),_decimal(sin(mid))
    end = (p[0]+dt*(a*c-b*s), p[1]+dt*(a*s+b*c), p[2]+avg[2]*h)
    if box is not None:
        first, _ = segment(p, end, box)
        if first is None:
            return end, issued, avg, 1., False
        stop = tuple(p[i]+(end[i]-p[i])*first for i in (0,1))
        yaw = p[2]+(end[2]-p[2])*float(first)
        return (*stop, yaw), issued, avg, float(first), True
    hits = []
    for i in (0,1):
        if abs(p[i]) == edge:
            hits.append((Decimal(0),i,p[i]))
        elif abs(end[i]) >= edge:
            wall = edge.copy_sign(end[i])
            hits.append(((wall-p[i])/(end[i]-p[i]),i,wall))
    if not hits:
        return end, issued, avg, 1., False
    frac,axis,wall = min(hits)
    stop = [p[i]+(end[i]-p[i])*frac for i in (0,1)]
    stop[axis] = wall
    stop.append(p[2]+(end[2]-p[2])*float(frac))
    return tuple(stop), issued, avg, float(frac), True


def move(p, v, target, h=.01):
    q,issued,avg,f,hit = _sweep((_decimal(p[0]),_decimal(p[1]),p[2]),v,target,h)
    return tuple(map(float,q)),issued,avg,f,hit


def rays(p, box=None):
    x, y, yaw = p
    a = np.deg2rad(ANGLES)+yaw
    def wall(z, direction):
        return np.divide(np.where(direction>0,4-z,-4-z), direction,
                         out=np.full(360,np.inf), where=direction!=0)
    r = np.minimum(wall(x,np.cos(a)),wall(y,np.sin(a)))
    if box is not None:
        r = np.minimum(r, box.returns(p, a))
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
    points = [(_decimal(x),_decimal(y)) for _,(x,y),_ in hist]
    limit2 = Decimal(".01")
    return all((x-a)**2+(y-b)**2 < limit2 for i,(x,y) in enumerate(points)
               for a,b in points[:i])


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
        far = _decimal(d) > Decimal(".15")
        with localcontext(prec=PRECISION):
            fast = sum(_decimal(x)**2 for x in v[:2]) > Decimal(".0009")
        bad = tuple(k for k,b in (("xa",far),("nhanh",fast),
                                    ("quay",abs(v[2])>.05),("contact",contact),
                                    ("lỗi",not healthy)) if b)
        events = self.events
        if t==0 or bad!=self.active:
            events += ((t,bad),)
        down = t if "nhanh" in self.active and not fast else self.down
        start = kind = None
        if not bad:
            start = t if self.start is None else self.start
            kind = self.kind if self.start is not None else (
                "luôn chậm" if not self.fast else
                "hạ tốc" if down is not None and t-down<=100 else "chậm từ trước")
        return replace(self,minimum=min(float(d),self.minimum),active=bad,start=start,
                       longest=max(self.longest,0 if start is None else t-start),
                       entries=self.entries+int(not far and (t==0 or "xa" in self.active)),
                       events=events,fast=self.fast or fast,down=down,kind=kind)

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
    # Phần dư khi xuất pose float, chỉ dùng trong tích phân vật lý.
    residual: tuple = (Decimal(0), Decimal(0))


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
        box = (options or {}).get("box")
        super().reset(seed=seed)
        case = (options or {}).get("case",self.default)
        p,g = map(tuple,CASES[case])
        require(max(map(abs,p[:2]))<BORDER and np.isfinite((*p,*g)).all(),"manifest")
        validate(p, g, box)
        epoch = 1 if self.state is None else self.state.epoch+1
        distance = _distance(p[:2],g)
        estimate = tuple(float(x) for x in p)
        s = State(epoch,0,p,estimate,float(distance),((0,p[:2],distance),),
                  Diagnostics().sample(0,distance,ZERO))
        obs,_ = observe(epoch,0,g,rays(p) if box is None else rays(p,box),estimate,ZERO,ZERO)
        self.noise_seed = seed if seed is not None else int(self.np_random.integers(2**32))
        self.case,self.goal,self.state = case,g,s
        self.box, self.last_ticks = box, ()
        return obs,{"tick":0}

    def step(self,action):
        with localcontext(prec=PRECISION):
            return self._step(action)

    def _step(self,action):
        old = self.state
        if old is None or old.done:
            raise gym.error.ResetNeeded("Cần reset")
        target = decode(action)
        p,v,diag = old.p,old.v,old.diag
        tick = old.tick+10
        exact = (_decimal(p[0])+old.residual[0],_decimal(p[1])+old.residual[1],p[2])
        records = []
        success = False
        for t in range(old.tick+1,tick+1):
            before = exact
            if self.box is None:
                exact,issued,avg,f,hit = _sweep(exact,v,target)
            else:
                exact,issued,avg,f,hit = _sweep(exact,v,target,box=self.box)
            # Chỉ đo quãng thực đi, va chạm kết thúc ngay tại biên.
            gap = Decimal(0) if hit else segment(before,exact,self.box)[1]
            records.append((t,before[:2],exact[:2],f,hit,gap))
            q = tuple(map(float,exact))
            diag = diag.travel(p,q,avg,.01*f,self.goal)
            p,v = q,ZERO if hit else issued
            distance = _distance(exact[:2],self.goal)
            diag = diag.sample(t,distance,issued,hit)
            # Chốt cục bộ tới commit, vẫn quét tiếp để ưu tiên va chạm.
            if diag.start is not None and t-diag.start >= 100:
                success = True
            if hit:
                break
        d = float(distance)
        measured,sat = measure(self.noise_seed,self.case,tick,v)
        estimate = advance(old.estimate,(np.array(old.measured)+measured)/2,.1)
        hist = old.history[-100:]+((tick,exact[:2],distance),)
        residual = tuple(x-_decimal(y) for x,y in zip(exact[:2],p))
        reason,term,trunc = finish(hit,success,outside(*p[:2]),stuck(hist),tick)
        new = State(old.epoch,tick,p,estimate,d,hist,diag,v,issued,measured,
                    tuple(np.add(old.saturation,sat)),hit,term or trunc,residual)
        obs,c = observe(old.epoch,tick,self.goal,rays(p) if self.box is None else rays(p,self.box),estimate,measured,issued)
        parts = terms(old.distance-d,c,issued,old.issued,reason)
        raw = fsum(parts.values())
        require(np.isfinite(raw) and abs(raw-sum(parts.values()))<=1e-6,"reward")
        info = dict(tick=tick,reason=reason,raw=raw,parts=parts)
        self.last_ticks = tuple(records)
        self.state = new
        return obs,raw,term,trunc,info
