"""Ca bổ sung cho R1. Tọa độ m, tốc độ m/s và rad/s, tick 10 ms."""
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
import json
import math
import os

import numpy as np
import pytest
import proxy as p
from test_proxy import act, fresh, Z, check


def terminal(e, result, name, amount):
    obs,r,term,trunc,info = result
    assert (term,trunc,info["reason"]) == (True,False,name)
    assert info["parts"]["terminal"] == amount and r==math.fsum(info["parts"].values())
    old=e.state
    with pytest.raises(p.gym.error.ResetNeeded):
        e.step(Z)
    assert e.state is old


@pytest.mark.parametrize("sign",[1,-1])
@pytest.mark.parametrize("offset",[0.,-3.04e-13,3.04e-13,.0005])
def test_A01(monkeypatch,sign,offset):
    monkeypatch.setitem(p.CASES,"biên",[[0,sign*offset,0],[2,0]])
    e=fresh("biên")
    rows=[]
    sweep=p._sweep
    def trace(*args):
        result=sweep(*args)
        rows.append(result)
        return result
    monkeypatch.setattr(p,"_sweep",trace)
    action=act(0,sign*.5,0)
    # Sau 20 tick đạt .10, mỗi tick tiếp theo thêm .001.
    expected=3780+int(offset<0)
    fraction=1-offset*1000 if offset>=0 else -offset*1000
    for j in range(1,(expected+9)//10+1):
        result=e.step(action)
        if j==2:
            assert e.state.v==(0,sign*.1,0)
            check("tăng tốc",e.state.p[1],sign*(offset+.01),1e-16)
        if j*10<expected:
            assert result[2:4]==(False,False) and result[-1]["parts"]["terminal"]==0
        if j>=377:
            print("A01",sign,offset,j,e.state.p,result[-1])
    print("tick kỳ vọng/thực",expected,len(rows),"trước/chạm",rows[-2:])
    assert len(rows)==expected and sum(r[-1] for r in rows)==1
    check("phần tick",rows[-1][3],fraction,2e-16)
    assert abs(rows[-2][0][1])<Decimal("3.77")
    assert e.state.p==(0,sign*3.77,0) and e.state.v==p.ZERO
    assert e.state.issued==(0,sign*.1,0) and np.array_equal(result[0][78:],action)
    terminal(e,result,"collision",-15)


def test_A01_first():
    # Hai giao điểm 1/4 và 1/2 tick. Khoảng hở một số float vẫn phải được giữ.
    for sign in (1,-1):
        v=np.array([.2,.2,0])*sign
        q,_,_,f,hit=p.move((sign*3.7695,sign*3.769,0),v,v)
        print("hai cạnh",q,f,hit)
        assert hit and f==.25 and q==(sign*3.77,sign*3.7695,0)
        for x in (math.nextafter(3.769,0),3.769,math.nextafter(3.769,4)):
            u=np.array([sign*.1,0,0])
            r=p.move((sign*x,0,0),u,u)
            print("sát mép",x,r,"chuẩn",x>=3.769)
            assert r[-1]==(x>=3.769)


@pytest.mark.parametrize("n,scale",[(5,1.),(10,np.nextafter(np.float32(.5),np.float32(0))),
                                     (10,.5),(10,np.nextafter(np.float32(.5),np.float32(1)))])
def test_A02(n,scale):
    # Hai sườn đối xứng, diện tích bằng vận tốc đỉnh nhân thời gian lệnh.
    expected=.2*float(scale)*n/10
    e=fresh()
    for j in range(1,101):
        r=e.step(act(0,scale,0) if j<=n else Z)
        if j<100:
            assert not r[2] and not r[3] and not r[-1]["parts"]["terminal"]
        if j in (99,100):
            print("A02",scale,n,j,len(e.state.history),e.state.p,r[-1])
    h=e.state.history
    assert len(h)==101 and h[0][0]==0 and h[-1][0]==1000 and e.state.distance>=2
    check("đường kính",e.state.p[1],expected,5e-17)
    assert (e.state.p[1]<.1)==(scale<.5)
    if n==5 or scale==.5:
        assert e.state.p[1]==.1
    if scale>=.5:
        assert not e.state.done and r[-1]["parts"]["terminal"]==0
        r=e.step(Z)
        assert e.state.history[0][0]==10
        print("trượt",e.state.history[0],e.state.history[-1],r[-1])
    terminal(e,r,"stuck",-3)


def test_A02_strict():
    h=[(10*i,(0,0),1.) for i in range(101)]
    assert not p.stuck(h[:-1]) and not p.stuck(h[:60]+[(599,(0,0),1.)]+h[61:])
    for d in [math.nextafter(.9,0),.9,math.nextafter(.9,1)]:
        h[-1]=(1000,(0,0),d)
        print("mẫu tổng hợp, giảm d",d,p.stuck(h),"chuẩn",d>.9)
        assert p.stuck(h)==(d>.9)
    for x in (math.nextafter(.1,0),.1,math.nextafter(.1,1)):
        h[17]=(170,(x,0),1.)
        print("đường kính",x,p.stuck(h),"chuẩn",x<.1)
        assert p.stuck(h)==(x<.1)


def settle11():
    e=fresh("settle")
    for i in range(11):
        assert not e.step(act(1,0,0) if not i else Z)[2]
    assert e.state.diag.start==14 and e.state.diag.longest==96
    return e


@pytest.mark.parametrize("wall_tick",[None,114,117])
def test_A03(monkeypatch,wall_tick):
    if wall_tick:
        # Sau pha nghỉ x tăng .005. Thêm .0004 đến tick 114, .001225 đến 117.
        x=3.7646 if wall_tick==114 else 3.764
        monkeypatch.setitem(p.CASES,"settle",[[x,0,0],[x,0]])
    samples={}
    sample=p.Diagnostics.sample
    def trace(self,t,d,v,*args,**kw):
        diag=sample(self,t,d,v,*args,**kw)
        samples[t]=(d,v,diag.start,diag.longest,diag.active)
        return diag
    monkeypatch.setattr(p.Diagnostics,"sample",trace)
    e=settle11()
    r=e.step(act(1,0,0))
    print("A03",wall_tick,[(t,samples[t]) for t in (13,14,15,*range(111,max(samples)+1))],r[-1])
    assert samples[14][1][0]==.03 and samples[113][3]==99
    if wall_tick:
        assert max(samples)==wall_tick and e.state.contact
        terminal(e,r,"collision",-15)
    else:
        assert max(samples)==120 and samples[116][1][0]==.03 and samples[117][2] is None
        terminal(e,r,"goal",15)
    if wall_tick!=114:
        assert min(t for t,s in samples.items() if s[3]>=100)==114
    e.reset(seed=42,options={"case":"origin"})
    assert e.step(Z)[-1]["reason"] is None


def test_A03_abort(monkeypatch):
    e=settle11()
    old=e.state
    with monkeypatch.context() as patch:
        def fail(*args):
            assert args[-1]=="goal"
            raise RuntimeError("hủy sau khi chốt")
        patch.setattr(p,"terms",fail)
        with pytest.raises(RuntimeError,match="hủy sau khi chốt"):
            e.step(act(1,0,0))
    assert e.state is old
    # Đổi health tại tick 114, chỉ đủ 99 khoảng. Không được dùng latch của lần hủy.
    sample=p.Diagnostics.sample
    def gap(self,t,d,v,contact=False):
        return sample(self,t,d,v,contact,healthy=t!=114)
    monkeypatch.setattr(p.Diagnostics,"sample",gap)
    r=e.step(act(1,0,0))
    print("hủy và thiếu 1",e.state.diag,r[-1])
    assert not e.state.done and e.state.diag.longest==99 and r[-1]["parts"]["terminal"]==0
    for i in range(11):
        r=e.step(Z)
        if i<10:
            assert not e.state.done
    assert e.state.diag.start==124
    terminal(e,r,"goal",15)


def test_A03_limits():
    for d,v,w in [(.15,.03,.05),(.15,.03,-.05),(math.nextafter(.15,1),0,0),
                  (0,math.nextafter(.03,1),0),(0,0,math.nextafter(.05,1))]:
        s=p.Diagnostics().sample(1,d,(v,0,w))
        print("ngưỡng",d,v,w,s.active)
        assert (s.start==1)==(d<=.15 and v<=.03 and abs(w)<=.05)


def closed_form(k,j):
    """Độc lập với proxy. Đơn vị tọa độ 1/400 m, vận tốc 1/20 m/s."""
    y=4*j if k>=4 else (4-(max(0,2-j))**2)
    vy=2 if k>=4 else max(0,2-j)
    x,vx=1504,0
    if k in (1,2):
        n=20 if k==1 else 70
        if j<=5:
            x-=j*j
            vx=-j
        elif j<=n:
            x-=10*j-25
            vx=-5
        else:
            vx=-max(0,n+5-j)
            x-=10*n-vx*vx
    if k==5:
        x+=j*j
        vx=j
    return x/400,y/400,vx/20,vy/20,math.sqrt((x-800)**2+y*y)/400,(1508-max(abs(x),abs(y)))/400


def independent(k,j):
    x,y,vx,vy,d,c=closed_form(k,j)
    _,_,a,b,prev,_=closed_form(k,j-1)
    # Bước 19 cách điểm dừng .0875, bước 18 cách .1125.
    # Bước 70 bắt đầu hãm, tick 744 đủ chậm, tick 844 đủ giữ.
    n,name=[(119,"stuck"),(85,"goal"),(100,"stuck"),(377,"collision"),(2,"collision")][k-1]
    reason=name if j==n else None
    cost={"stuck":-3,"goal":15,"collision":-15,None:0}[reason]
    return reason,[max(-1,min(1,2*(prev-d))),-.01,-max(0,.3-c)*2/3,
                   max(-1,-.05*((4*(vx-a))**2+(5*(vy-b))**2)),cost]


def test_T06_five():
    cfg=json.loads(Path(__file__).resolve().parents[1].joinpath("t06.json").read_text())
    keys=["progress","time","clearance","smooth","terminal"]
    assert cfg["gamma"]==.995 and len(cfg["scripts"])==5
    noise={}
    with (Path(os.environ["TMPDIR"]).parent/"t06.jsonl").open("x") as log:
        for k,(length,first,rest) in enumerate(cfg["scripts"],1):
            e=p.Proxy(cfg["case"])
            e.reset(seed=cfg["seed"])
            assert e.state.p==tuple(cfg["start"]) and e.goal==tuple(cfg["goal"])
            v=tuple(cfg["initial_v_measured_issued"])
            assert np.array_equal(np.array(v)/[.25,.2,.8],cfg["previous_u"])
            e.state=replace(e.state,v=v,issued=v,measured=v)
            rows=[]
            for j in range(1,1201):
                a=act(*(first if j<=length else rest))
                obs,r,term,trunc,info=e.step(a)
                s=e.state
                clearance=max(0.,3.77-max(map(abs,s.p[:2])))
                oracle=independent(k,j)
                real=[info["parts"][key] for key in keys]
                exp=closed_form(k,j)
                fields=[*s.p[:2],*s.issued[:2],s.distance,clearance]
                err=max(abs(x-y) for x,y in zip(fields+real+[r],list(exp)+oracle[1]+[sum(oracle[1])]))
                # Kiểm cả nhiễu trước bão hòa nhờ tái sinh từ khóa tick.
                z=np.random.default_rng([10*j,*b"wall",42]).normal(0,[.002,.002,.005])
                assert np.array_equal(noise.setdefault(j,z),z)
                assert np.array_equal(np.clip(s.v+z,[-.25,-.2,-.8],[.25,.2,.8]),s.measured)
                row=dict(k=k,j=j,action=a.tolist(),pose=s.p,issued=s.issued,v=s.v,
                         measured=s.measured,noise=z.tolist(),distance=s.distance,clearance=clearance,
                         term=term,trunc=trunc,info=info,expected=exp,oracle=oracle,error=err)
                print(json.dumps(row,ensure_ascii=False),file=log)
                rows.append(row)
                assert err<1e-12 and oracle[0]==info["reason"] and term==(oracle[0]!=None) and not trunc
                assert (s.v==p.ZERO if oracle[0]=="collision" else s.v==s.issued)
                if term or trunc or (k==4 and j==100):
                    result=dict(k=k,j=j,reason=info["reason"],d=s.distance,
                                cmin=min(t["clearance"] for t in rows),
                                cmin_with_start=min(.01,min(t["clearance"] for t in rows)),
                                error=max(t["error"] for t in rows))
                    for label,g in (("raw",1),("discount",.995)):
                        subtotals={key:math.fsum(g**i*t["info"]["parts"][key] for i,t in enumerate(rows)) for key in keys}
                        total=math.fsum(g**i*t["info"]["raw"] for i,t in enumerate(rows))
                        ref=math.fsum(g**i*sum(t["oracle"][1]) for i,t in enumerate(rows))
                        result[label]=dict(**subtotals,total=total,oracle=ref,error=abs(total-ref))
                        assert abs(total-ref)<1e-10 and abs(total-sum(subtotals.values()))<1e-10
                    print("T06_R1",json.dumps(result))
                    if (k,j) in ((4,100),(5,2)):
                        check("prefix",result["discount"]["total"],cfg["prefix"][str(k)][1],1e-12)
                    if term or trunc:
                        break
            assert term and not trunc


@pytest.mark.parametrize("lateral",[0.,2**-25,-2**-25,2**-149])
def test_A03_distance_components(monkeypatch,lateral):
    # x=.15 sau 6 bước và giảm tốc. y=.02*lateral, d²=.0225+y².
    e=fresh("settle")
    for j in range(1,22):
        r=e.step(act(int(j<=6),lateral if j==1 else 0,0))
        if j==11:
            print("A03 d",lateral,e.state.p,e.state.history[-1],e.state.diag)
            assert e.state.p[0]==.15 and (e.state.p[1]==0)==(lateral==0)
            assert e.state.diag.start==(104 if lateral==0 else None)
            if lateral:
                assert (110,("xa",)) in e.state.diag.events
        if j<21:
            assert not e.state.done
    print("bước 21",lateral,r[-1])
    if lateral:
        assert not e.state.done and r[-1]["parts"]["terminal"]==0
    else:
        terminal(e,r,"goal",15)
    # Kiểm cùng biên từ mẫu reset.
    monkeypatch.setitem(p.CASES,"mốc",[[.15,.02*lateral,0],[0,0]])
    e=fresh("mốc")
    assert e.state.diag.start==(None if lateral else 0)
    for _ in range(10):
        r=e.step(Z)
    print("reset",lateral,r[-1])
    assert r[-1]["reason"]==(None if lateral else "goal")


@pytest.mark.parametrize("lateral",[0.,2**-28,2**-30,-2**-30,2**-149])
def test_A03_speed_components(lateral):
    # Tick 14 có v²=.0009+(.2*lateral)². Tick 115 v²=2*.025²>.0009.
    e=fresh("settle")
    for a in [act(1,0,0),act(0,lateral,0)]+[Z]*9:
        assert not e.step(a)[2]
    print("A03 v",lateral,e.state.diag)
    assert e.state.diag.start==(15 if lateral else 14)
    r=e.step(act(1,1,0))
    print("bước 12",lateral,e.state.diag,r[-1])
    assert e.state.diag.longest==(99 if lateral else 100)
    if lateral:
        assert not e.state.done and r[-1]["parts"]["terminal"]==0
    else:
        terminal(e,r,"goal",15)
