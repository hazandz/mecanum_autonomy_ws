"""Biên policy chỉ nhận gói đo cục bộ đã gắn phiên."""
from dataclasses import dataclass
import math as m
import numpy as np
import lidar as L
from physics import local
from limiter import require

SRC='SIMPLE_2D_360_V1'
G=L.Geometry(360,.1,8.,-m.pi,m.pi,m.tau/360)
PROFILE=L.ScanProfile(SRC,G,False,0.,0,L.HealthLimits(0.,359/360,0.,1.),False,1,L.AngleRule.FULL_TURN)
V=(.25,.2,.8)
ANGLES=tuple(m.radians(i) for i in range(-180,180))
OFFSET=-.031765

def rays(p,box=None):
    a=p[2]
    x,y=p[0]+OFFSET*m.cos(a),p[1]+OFFSET*m.sin(a)
    def slab(z,d,l,r):
        if d==0:
            return (-m.inf,m.inf) if l<=z<=r else (m.inf,-m.inf)
        return ((l-z)/d,(r-z)/d) if d>0 else ((r-z)/d,(l-z)/d)
    def cast(t):
        u,v=m.cos(a+t),m.sin(a+t)
        s=min(slab(x,u,-4,4)[1],slab(y,v,-4,4)[1])
        if box:
            l,r=slab(x,u,*box[:2])
            b,h=slab(y,v,*box[2:])
            if 0<=max(l,b)<=min(r,h):
                s=min(s,max(l,b))
        return float(s) if s<=8 else m.inf
    return tuple(map(cast,ANGLES))

@dataclass(frozen=True)
class Sample:
    epoch:int
    tick:int
    ns:int
    data:tuple
    source:str

def classify(values,now,**changes):
    fields=dict(source=SRC,frame='lidar_frame',stamp_ns=now,geometry=G,ranges=values,
                generation=1,source_verified=True,blind_sectors=frozenset())
    fields.update(changes)
    result=L.classify_scan(L.Scan(**fields),PROFILE,now_ns=now)
    require(result.sectors is not None,result.reasons)
    return result.sectors

def reference(p,goal):
    x,y=local(p,goal)
    d=m.hypot(x,y)
    beta=m.atan2(y,x) if d else 0.
    return min(d/10,1.),m.sin(beta),m.cos(beta)

def assemble(epoch,tick,goal,scan,odom,command,*,contact_tick=None):
    require(type(scan) is type(odom) is type(command) is Sample,'mẫu')
    now=tick*10000000
    cutoff=tick if contact_tick is None else contact_tick+1
    require(contact_tick is None or tick-10<=contact_tick<tick,'mốc chạm')
    issued_ns=max(0,(cutoff-1)//2*20000000)
    require(type(epoch) is int and epoch>0 and type(tick) is int and tick>=0 and tick%10==0,'phiên')
    for packet,src,stamp in ((scan,SRC,now),(odom,'FK',now),(command,'Q23',issued_ns)):
        require(type(packet) is Sample and packet.source==src and
                all(type(t) is int for t in (packet.epoch,packet.tick,packet.ns)) and
                (packet.epoch,packet.tick,packet.ns)==(epoch,stamp//10000000,stamp),'nguồn hoặc mốc')
    sectors=classify(scan.data,now)
    p,measured=odom.data
    require(len(p)==3 and len(goal)==2 and all(map(m.isfinite,(*p,*goal))),'pose')
    twist=tuple(x/y for x,y in zip(measured,V,strict=True))
    tail=twist+command.data
    require(len(tail)==6 and all(-1<=r<=1 for r in tail),'miền đo hoặc lệnh')
    obs=np.asarray(sectors+reference(p,goal)+tail,dtype=np.float32)
    require(obs.shape==(81,) and np.isfinite(obs).all(),'81D')
    obs.setflags(write=False)
    clearance=max(0.,min(m.hypot(OFFSET+min(8.,r)*m.cos(a),min(8.,r)*m.sin(a))
                         for r,a in zip(scan.data,ANGLES,strict=True))-.35)
    return obs,clearance
