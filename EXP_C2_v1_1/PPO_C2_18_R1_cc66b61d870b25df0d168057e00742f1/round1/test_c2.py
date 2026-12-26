"""Kiểm môi trường bằng lệnh định trước. Không có policy."""
from dataclasses import asdict
from decimal import Decimal as D, localcontext
import importlib.util
import json
import math
import os
from pathlib import Path
import random
import sys

import numpy as np
import pytest

import oracle
import proxy as p
from geometry import Box, segment

ROOT = Path(__file__).resolve().parents[1]
CFG = json.loads((ROOT/'scenes.json').read_text())
BOUNDS = CFG['boxes']
BOX = {k: Box(*v) if v else None for k,v in BOUNDS.items()}
MID = BOX['mid']
T = 2e-12
FT = 2e-10
OBS = 6e-8
spec = importlib.util.spec_from_file_location("frozen_r1",ROOT/'r1'/'proxy.py')
r1 = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = r1
spec.loader.exec_module(r1)
r1.CASES['C2'] = [CFG['start'],CFG['goal']]


def env(k,seed=CFG['seed']):
    e=p.Proxy('C2')
    obs,info=e.reset(seed=seed,options={'box':BOX[k]})
    assert info=={'tick':0} and e.state.p==tuple(CFG['start']) and e.goal==tuple(CFG['goal'])
    return e,obs


def commands(name,sign=1):
    for count,x,y,w in CFG[name] if isinstance(name,str) else name:
        for _ in range(count):
            yield np.array([x,y*sign,w*sign],np.float32)


def equal(x,y,t=T):
    np.testing.assert_allclose(x,y,atol=t,rtol=0,equal_nan=False)


def test_empty():
    for case in r1.CASES:
        for script in (['straight','around','cutoff'] if case=='C2' else
                       [[[12,1,-.5,1],[14,-.5,1,-1],[120,0,0,0]]]):
            a,b=p.Proxy(case),r1.Proxy(case)
            u,v=a.reset(seed=840),b.reset(seed=840)
            assert u[0].tobytes()==v[0].tobytes() and u[1]==v[1]
            assert asdict(a.state)==asdict(b.state)
            for cmd in commands(script):
                u,v=a.step(cmd),b.step(cmd)
                assert u[0].tobytes()==v[0].tobytes() and u[1:]==v[1:]
                assert asdict(a.state)==asdict(b.state)
                if u[2] or u[3]:
                    break


@pytest.mark.parametrize("k",list(BOX))
def test_lidar(k):
    poses=[(-.95,0,0),(-.95,.12,0),(-.95,-.12,0),(.95,0,math.pi),
           (-.95,-.5,math.pi/2),(-.95,.12,-math.pi/2),(-3.7,-3.7,.395),
           (.7,2.1,-1.243),(-.95,.97,-math.pi/4),(-.95,.97,0),(-.95,-.73,0)]
    # Tia chạm góc trái trên theo hướng −45°.
    for pose in poses:
        raw=p.rays(pose,BOX[k])
        ref,sectors=oracle.laser(pose,BOUNDS[k])
        assert raw.shape==(360,)
        equal(raw,ref)
        bins,c=p.sectors(p.ANGLES,raw,(.1,8.))
        equal(bins,sectors)
        equal(c,max(0.,min(ref)-.23))
        if pose==poses[0]:
            equal((raw[180],bins[36],raw[0]),(.85,.10625,3.05) if BOX[k] else (4.95,4.95/8,3.05))
    assert np.isinf(p.rays(poses[6],BOX[k])).any()


def test_grid():
    assert list(p.ANGLES)==list(range(-180,180))
    for j in range(360):
        raw=np.full(360,np.inf)
        raw[j]=.1
        s,c=p.sectors(p.ANGLES,raw,(.1,8.))
        assert c==0 and s[j//5]==.0125 and (s==1).sum()==71
    for value in [math.nan,math.nextafter(.1,0),math.nextafter(8,9),-math.inf]:
        with pytest.raises(ValueError):
            p.sectors(p.ANGLES,np.r_[value,np.ones(359)],(.1,8.))
    with pytest.raises(ValueError):
        p.sectors(p.ANGLES,np.full(360,np.inf),(.1,8.))
    assert np.all(p.sectors(p.ANGLES,np.full(360,8.),(.1,8.))[0]==1.)
    for h in (-1,1):
        equal(p.rays((-.95,h*.12,0),MID)[180],.85)
        equal(p.rays((-.95,h*math.nextafter(.12,1),0),MID)[180],4.95)
        equal(p.rays((-.95,h*.97,0),MID)[180-h*45],math.sqrt(2)*.85)


def test_ray_mirror():
    for k,m in [('top','bottom'),('mid','mid')]:
        a=p.rays((-.63,.4,.257),BOX[k])
        b=p.rays((-.63,-.4,-.257),BOX[m])
        reflected=b[(-np.arange(360))%360]
        equal(a,reflected)
        # Phản chiếu giữ tia −180, không thể chỉ đảo 72 giá trị min.
        equal(p.sectors(p.ANGLES,a,(.1,8.))[0],reflected.reshape(72,5).min(1)/8)


def test_thin(monkeypatch):
    phi=math.radians(22.5)
    x,y=.23001*math.cos(phi),.23001*math.sin(phi)
    box=Box(x,x+.000001,y,y+.000001)
    monkeypatch.setitem(p.CASES,'mảnh',[[0,0,0],[-1,0]])
    e=p.Proxy('mảnh')
    obs=e.reset(seed=15,options={'box':box})[0]
    equal(p.rays((0,0,0),box),p.rays((0,0,0)))
    out=e.step(np.array([1,0,0],'f'))
    assert out[4]['reason']=='collision' and out[4]['parts']['clearance']==0
    assert len(e.last_ticks)==1 and e.last_ticks[0][4]
    equal(e.state.p[0],x-math.sqrt(.23**2-y*y))
    assert e.state.v==p.ZERO and obs[:72].min()>=.5


def check_seg(a,b,box,first,gap):
    t,c=segment(a,b,box)
    assert (first is None)==(t is None),(a,b,first,t)
    if t is not None:
        assert abs(float(t)-float(first))<=FT,(a,b,first,t)
    assert abs(float(c)-float(gap))<=T,(a,b,gap,c)


def test_faces():
    for x in (math.nextafter(.33,0),.33,math.nextafter(.33,1)):
        for sign in (1,-1):
            check_seg((sign*x,0),(sign*x,0),MID,0 if x<=.33 else None,x-.33)
            check_seg((sign*.332,0),(sign*x,0),MID,1 if x<=.33 else None,x-.33)
    check_seg((.3,.32),(.3,.32),MID,None,math.sqrt(.08)-.23)
    check_seg((-.331,0),(-.329,0),MID,.5,-.001)
    check_seg((.11,.35),(.09,.35),MID,.5,0)
    check_seg((-.5,0),(.5,0),MID,.17,-.23)
    check_seg((3.77,0),(3.77,0),MID,0,0)
    check_seg((3.769,0),(3.771,0),MID,.5,-.001)
    # Góc trên bên phải, chạy đồng thời về phía tường và về phía hộp.
    for delta,expect in [(-.0005,.25),(0.,.5),(.0005,.5)]:
        z=float(D('0.231')+D(str(delta)))
        check_seg((3.769,0),(3.771,.002),Box(3.5,3.9,z,1),expect,
                  min(-.001,z-.232))


def test_grazing():
    with localcontext(prec=80):
        for eps in map(D,['0','1e-12','-1e-12','1e-18','-1e-18','-1e-6']):
            r=D('.23')+eps
            x,y=D('.1')+r*3/5,D('.12')+r*4/5
            a=(x-D('.0008'),y+D('.0006'))
            b=(x+D('.0008'),y-D('.0006'))
            assert (r*r+D('.000001'))>D('.0529')
            f=None if eps>0 else D('.5')-(D('.0529')-r*r).sqrt()/D('.002')
            check_seg(a,b,MID,f,eps)
            check_seg(b,a,MID,f,eps)


def test_real_tick_corner(monkeypatch):
    # Dịch (+25,−25) µm ngay tick một, hai đầu ngoài nhưng giữa cắt cung.
    a=.1+.2299999998/math.sqrt(2)-.0000125
    b=.12+.2299999998/math.sqrt(2)+.0000125
    monkeypatch.setitem(p.CASES,'lướt',[[a,b,0],[1,1]])
    e=p.Proxy('lướt')
    e.reset(seed=41,options={'box':MID})
    assert all(math.hypot(a+u-.1,b-u-.12)>.23 for u in (0,.000025))
    result=e.step(np.array([1,-1,0],'f'))
    with localcontext(prec=70):
        x,y=D(str(a))-D('.1'),D(str(b))-D('.12')
        u=(y-x-(D('.1058')-(x+y)**2).sqrt())/2
        f=float(u/D('.000025'))
    assert result[4]['reason']=='collision' and len(e.last_ticks)==1
    equal(e.last_ticks[0][3],f,FT)
    equal(e.state.p[:2],(a+.000025*f,b-.000025*f))


def test_random_geometry():
    rng=random.Random(1822)
    hits=0
    for i in range(2000):
        bounds=BOUNDS[['mid','top','bottom','empty'][i%4]]
        a=tuple(rng.uniform(-3.76,3.76) for _ in range(2))
        b=tuple(rng.uniform(-4.2,4.2) for _ in range(2))
        first,gap=oracle.path(a,b,bounds)
        hits+=int(first is not None)
        check_seg(a,b,Box(*bounds) if bounds else None,first,gap)
    print("2000 đoạn, số chạm",hits)
    assert 100<hits<1900

@pytest.mark.parametrize('bad',[
    (-.1,.1,-3.8,3.8),(-.1,.1,-3.54,3.54),
    (-.72,.1,-.12,.12),(-.1,.72,-.12,.12),
    (-1,.1,-.12,.12),(-.1,1,-.12,.12),(-5,-4,0,1),
    (.1,.1,0,1),(.1,.2,math.nan,1),(.1,.2,1,-1)])
def test_reject(bad):
    e,obs=env('mid')
    old=e.state
    with pytest.raises(ValueError):
        e.reset(seed=1,options={'box':Box(*bad)})
    assert e.state is old and e.box==MID


def test_reset(monkeypatch):
    e,_=env('mid')
    for k in ['mid','empty','bottom','top','mid','empty']:
        for _ in range(3):
            e.step(np.array([1,.75,-1],'f'))
        epoch=e.state.epoch
        obs,info=e.reset(seed=CFG['seed'],options={'box':BOX[k]})
        other,same=env(k)
        assert e.state.epoch==epoch+1 and e.last_ticks==()
        assert e.state.v==e.state.issued==e.state.measured==p.ZERO
        assert not obs[75:].any() and obs.tobytes()==same.tobytes()
        equal(obs[:72],oracle.laser(CFG['start'],BOUNDS[k])[1],OBS)
        assert info=={'tick':0}
        a=np.array([.5,-.5,.2],'f')
        assert e.step(a)[0].tobytes()==other.step(a)[0].tobytes()
    for g in [[0,3.77],[4,0],[math.inf,0]]:
        monkeypatch.setitem(p.CASES,'ngoài',[[0,0,0],g])
        with pytest.raises(ValueError):
            e.reset(options={'case':'ngoài'})
    with pytest.raises(ValueError):
        e.reset(options={'box':[MID,MID]})


def test_pair():
    group=[env(k) for k in BOX]
    for j in range(21):
        if j:
            a=np.array([.5,.25,-.25],'f')
            results=[e.step(a) for e,_ in group]
            assert all(set(r[4])=={'tick','reason','raw','parts'} for r in results)
            frames=[r[0] for r in results]
            z=np.random.default_rng([10*j,67,50,3481]).normal(0,[.002,.002,.005])
            for e,_ in group:
                assert np.array_equal(e.state.measured,np.clip(e.state.v+z,[-.25,-.2,-.8],[.25,.2,.8]))
        else:
            frames=[o for _,o in group]
        assert len({o[72:].tobytes() for o in frames})==1
        assert len({o[:72].tobytes() for o in frames})==4
        assert len({(e.state.p,e.state.estimate,e.state.v,e.state.issued) for e,_ in group})==1
        for k,(e,_),o in zip(BOX,group,frames):
            assert o.shape==(81,) and o.dtype==np.float32 and e.observation_space.contains(o)
            equal(o[:72],oracle.laser(e.state.p,BOUNDS[k])[1],OBS)
    assert not np.array_equal(env('mid',91)[0].step(a)[0][75:78],env('mid',92)[0].step(a)[0][75:78])


@pytest.mark.parametrize("cmd",[(0,1,0),(1,1,0),(0,0,1),(1,1,1)])
def test_motion(cmd):
    # Khi chưa bão hòa, vận tốc trung bình tick k là a*(k+1/2)*dt.
    x,y,yaw=-.95,0.,0.
    left,_=env('top')
    right,_=env('bottom')
    for j in range(4):
        for k in range(10*j,10*j+10):
            t=(k+.5)*.01
            mid=cmd[2]*(k*k+(k+1)**2)*.000025
            x+=.005*t*(cmd[0]*math.cos(mid)-cmd[1]*math.sin(mid))
            y+=.005*t*(cmd[0]*math.sin(mid)+cmd[1]*math.cos(mid))
            yaw+=cmd[2]*t*.01
        left.step(np.array(cmd,'f'))
        right.step(np.array([cmd[0],-cmd[1],-cmd[2]],'f'))
        equal(left.state.p,(x,y,yaw))
        equal(right.state.p,(x,-y,-yaw))
        equal(left.state.v,np.array(cmd)*[.05,.05,.1]*(j+1))
        equal(p.rays(left.state.p,left.box),p.rays(right.state.p,right.box)[(-np.arange(360))%360])


from metrics import classify


def run(k,script,sign=1):
    e,_=env(k)
    rows=[]
    worst=0.
    beam_min=math.inf
    rewards=[]
    for j,a in enumerate(commands(script,sign),1):
        assert j<=300
        pose=e.state.p
        issued=e.state.issued
        o,r,term,trunc,i=e.step(a)
        s=e.state
        assert i['tick']==10*j and not trunc
        assert len(e.last_ticks)==10 or s.contact
        for t,start,end,f,hit,gap in e.last_ticks:
            assert t==len(rows)+1
            assert not rows or start==rows[-1][2]
            _,ref=oracle.path(tuple(map(float,start)),tuple(map(float,end)),BOUNDS[k])
            assert abs(float(gap)-ref)<=T and ref>=-T
            if hit:
                assert abs(ref)<=T and term and i['reason']=='collision'
            worst=max(worst,abs(float(gap)-ref))
            rows.append((t,start,end,f,hit,gap))
        raw,bins=oracle.laser(s.p,BOUNDS[k])
        equal(o[:72],bins,OBS)
        c=max(0.,min(raw)-.23)
        beam_min=min(beam_min,c)
        delta=math.dist(pose[:2],(.95,0))-math.dist(s.p[:2],(.95,0))
        smooth=sum(((u-v)/cap)**2 for u,v,cap in zip(s.issued,issued,(.25,.20,.80)))
        components=[max(-1,min(1,2*delta)),-.01,-(2/3)*max(0.,.30-c),
                    max(-1,-.05*smooth),{None:0,'collision':-15,'goal':15}[i['reason']]]
        equal(list(i['parts'].values()),components)
        equal(r,sum(components))
        rewards.append(r)
        if term:
            break
    m=classify(rows,CFG['goal'],i['reason'],BOUNDS[k])
    record=dict(scene=k,script=script,sign=sign,actions=j,ticks=len(rows),
                last_fraction=rows[-1][3],last_pose=s.p,reason=i['reason'],
                budget_stop=not term,beam_clearance=beam_min,max_error=worst,
                raw_sum=math.fsum(rewards),hold=s.diag.longest,**m)
    print('C2_PATH',json.dumps(record))
    assert m['goal']==(s.diag.longest>=100) and s.done==term
    return record


@pytest.mark.parametrize('k',list(BOX))
def test_straight(k):
    m=run(k,'straight')
    if k=='empty':
        assert m['goal'] and m['actions']==91 and m['zone']
        equal(m['last_pose'],(.95,0,0))
        equal(m['gap'],2.82)
        assert m['pass_tick'] is None and not m['clean'] and not m['clean_zone']
    else:
        assert m['reason']=='collision' and m['ticks']==273 and m['actions']==28
        assert m['last_fraction']==1 and not m['clean'] and m['zone'] is None
        equal(m['last_pose'],(-.33,0,0))


@pytest.mark.parametrize('k',['mid','top','bottom'])
@pytest.mark.parametrize('sign',[1,-1])
def test_around(k,sign):
    m=run(k,'around',sign)
    if (k,sign) in [('top',1),('bottom',-1)]:
        assert m['reason']=='collision' and m['ticks']==663 and not m['clean']
        equal(m['last_pose'],(-.33,.7*sign,0))
    else:
        assert m['clean_zone'] and m['goal'] and m['actions']==169
        assert m['pass_tick']<m['advance_tick']<m['zone']
        equal(m['gap'],.35)
        equal(m['last_pose'],(.95,0,0))


def test_labels():
    short=run('mid','short')
    assert short['pass_tick'] and short['advance_tick'] is None and not short['clean']
    partial=CFG['short']+[[10,0,-1,0],[4,0,0,0]]
    m=run('mid',partial)
    assert m['clean'] and not m['clean_zone'] and not m['goal'] and m['zone'] is None
    for script in ['back',partial+[[10,0,1,0],[4,0,0,0]]+CFG['back'][-2:]]:
        m=run('mid',script)
        assert m['returned'] and not m['clean'] and not m['clean_zone']
    assert m['advance_tick']
    region=run('mid','region')
    assert region['clean_zone'] and not region['goal'] and region['budget_stop']
    tight=run('mid','tight')
    assert not tight['clean'] and tight['reason']=='collision'
    cutoff=run('mid','cutoff')
    assert cutoff['budget_stop'] and cutoff['actions']==300 and cutoff['reason'] is None


@pytest.mark.parametrize('n',[44,45,46])
def test_margin(n):
    script=[[n,0,.5,0],[4,0,0,0],[76,1,0,0],[5,0,0,0],[n,0,-.5,0],[20,0,0,0]]
    m=run('mid',script)
    equal(m['gap'],n*.01-.35)
    assert m['clean']==m['clean_zone']==(n>=45)
    assert m['zone'] and m['goal']


def test_collision_before_goal(monkeypatch):
    # Cùng chuyển động ca A03, thay tường bằng mặt hộp.
    monkeypatch.setitem(p.CASES,'sát',[[0,0,0],[0,0]])
    e=p.Proxy('sát')
    e.reset(seed=10,options={'box':Box(.236,.4,-.2,.2)})
    for action in commands([[1,1,0,0],[10,0,0,0],[1,1,0,0]]):
        out=e.step(action)
    assert out[4]['reason']=='collision' and out[4]['parts']['terminal']==-15
    assert e.state.diag.longest>=100 and e.last_ticks[-1][0]==117
    equal(e.state.p,(.006,0,0))



@pytest.mark.parametrize("sign",[1,-1])
def test_tangent_exact(sign):
    # Tia ±45° tới cạnh x=−0.1. Nếu hụt hộp, tia tới tường y trước.
    for y in (-.730000000000001,math.nextafter(-.73,-1),-.73,
              math.nextafter(-.73,0),-.729999999999999,-.72999999999999):
        wall=min(4.95,4-y)
        distance=.85 if y<=-.73 else wall
        for yaw,idx in [(0,180+45*sign),(math.pi/2,90+45*sign)]:
            equal(p.rays((-.95,sign*y,yaw),MID)[idx],distance*math.sqrt(2))
