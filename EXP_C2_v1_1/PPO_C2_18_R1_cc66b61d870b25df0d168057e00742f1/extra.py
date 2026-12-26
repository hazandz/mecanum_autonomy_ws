"""Kiểm riêng A01 và A02 trên hình học đặt trước."""
import math
from decimal import Decimal as D
import numpy as np
import pytest
import test_c2 as c
import oracle
from geometry import Box
from metrics import classify


def compare(pose,box=c.MID):
    bounds=tuple(z for pair in box.axes for z in pair)
    theta=np.deg2rad(c.p.ANGLES)+pose[2]
    got=box.returns(pose,theta)
    expected=oracle.edges(pose,bounds)
    assert np.array_equal(np.isfinite(got),np.isfinite(expected)),pose
    c.equal(got,expected)
    raw=c.p.rays(pose,box)
    ref,bins=oracle.laser(pose,bounds)
    c.equal(raw,ref)
    c.equal(c.p.sectors(c.p.ANGLES,raw,(.1,8.))[0],bins)
    return got,raw,bins


@pytest.mark.parametrize('s',[-1,1])
def test_edge(s):
    for a in [0.,1.0800249583553525e-15,2**-52,2**-70,2**-149,math.ulp(0.),2**-48]:
        for sign in [-1,1]:
            got,_,_=compare((-.95,s*.12,s*sign*a))
            assert bool(np.isfinite(got[180]))==(sign*a<=0)
    for x in [-.95,.95]:
        for y in [math.nextafter(.12,0),.12,math.nextafter(.12,1)]:
            got,_,_=compare((x,s*y,0.))
            assert bool(np.isfinite(got[180 if x<0 else 0]))==(y<=.12)
    # Dịch theo trục y từ dưới hộp, quay sát trục.
    for a in [math.nextafter(math.pi/2,0),math.pi/2,math.nextafter(math.pi/2,2)]:
        got,_,_=compare((s*.1,-.95,a))
        assert bool(np.isfinite(got[180]))==(s*(a-math.pi/2)>=0)


@pytest.mark.parametrize('s',[-1,1])
def test_corner(s):
    y0=-.37074772881118184
    for y in [math.nextafter(y0,-1),y0,math.nextafter(y0,0)]:
        for x in [-.95,.95]:
            got,_,_=compare((x,s*y,0.))
            idx=180+s*(30 if x<0 else 150)
            assert bool(np.isfinite(got[idx]))==(y<y0)
    # Góc tiếp xúc đúng dùng tọa độ nhị phân hữu hạn, kể cả khi quay ±90°.
    box=Box(0.,.25,-.25,.25)
    for yaw in [0.,s*math.pi/2]:
        for y in [math.nextafter(-.5,-1),-.5,math.nextafter(-.5,0)]:
            got,_,_=compare((-.75,s*y,yaw),box)
            idx=180+s*(45 if not yaw else -45)
            assert bool(np.isfinite(got[idx]))==(y<=-.5)
    for yaw in [-2**-80,0.,2**-80]:
        got,_,_=compare((-.75,-.5,yaw),box)
        assert bool(np.isfinite(got[225]))==(yaw<=0)


def test_nearest():
    # Cạnh gần, cạnh xa, tường. Một tia giữa nhóm 5 tia thấy hộp mảnh.
    for x in [.5,1.,2.]:
        y=x*math.tan(math.radians(2))
        box=Box(x,x+.01,y-.001,y+.001)
        got,raw,bins=compare((0.,0.,0.),box)
        assert np.flatnonzero(np.isfinite(got)).tolist()==[182]
        c.equal(raw[182],x/math.cos(math.radians(2)))
        c.equal(bins[36],raw[182]/8)
        assert raw[180]==4 and raw[182]<raw[181] and raw[182]<raw[183]


def test_more_angles():
    # Chọn đỉnh theo ước lượng float, quét cả hai phía bằng nextafter.
    for k in (1,5,12,17,29,31,39,44,45,46,50,57,60,68,73):
        y=.12-.85*math.tan(math.radians(k))
        for h in [math.nextafter(y,-4),y,math.nextafter(y,4)]:
            compare((-.95,h,0.))
    for yaw in [-.175,.376,math.nextafter(math.pi,0),math.nextafter(math.pi,4)]:
        compare((-.95,.12,yaw))


def measure(points,gap='.10',reason=None,hit=False,goal=('1.35','.70'),box=c.BOUNDS['mid']):
    row=[]
    old=(D('.33'),D('.70'))
    for t,(x,y) in enumerate(points,1):
        end=D(x),D(y)
        row.append((t,old,end,1.,hit,D(gap)))
        old=end
    return classify(row,goal,reason,box)


@pytest.mark.parametrize('z',[-1,0,1])
def test_limits(z):
    h=z*D('1e-18')
    start=('.35','.70')
    # Hạ y để đủ giảm d dù x còn thiếu. Đích nằm ngang với điểm cuối.
    a=measure([start,(D('.60')+h,'0')],goal=('1.35','0'))
    assert a['clean']==(z>=0)
    # d ban đầu 1, d cuối 0.75-h theo phương thẳng đứng, x luôn đủ.
    b=measure([start,('1.35',D('1.45')-h)])
    assert b['clean']==(z>=0)
    g=measure([start,('.60','.70')],gap=D('.10')+h)
    assert g['clean']==(z>=0)
    zone=measure([start,(D('1.20')+h,'.70')])
    assert (zone['zone']==2)==(z>=0) and not zone['goal']


def test_disjoint():
    pts=[('.35','.70'),('.599','0'),('.60','1.5')]
    assert not measure(pts,goal=('1.35','0'))['clean']
    # Giao liên tục ở y=0 cho d=1.02, tick đầu ở y=0.70 cho d lớn hơn.
    rows=[(1,(D('.33'),D(0)),(D('.35'),D('.7')),1.,False,D('.35')),
          (2,(D('.35'),D('.7')),(D('.60'),D('.55')),1.,False,D('.35'))]
    m=classify(rows,(1.35,0),None,c.BOUNDS['mid'])
    assert m['clean'] and m['advance_tick']==2 and not m['goal'] and m['zone'] is None


def test_exclusions():
    points=[('.33','.70'),('.35','.70'),('.60','.70')]
    ok=measure(points)
    assert (ok['pass_tick'],ok['advance_tick'],ok['clean'])==(2,3,True)
    for opt in [dict(box=None),dict(hit=True),dict(reason='collision'),dict(reason='OOB')]:
        assert not measure(points,**opt)['clean']
    for end in [('.33','.70'),('4','.70')]:
        assert not measure(points+[end])['clean']
    with pytest.raises(ValueError):
        classify([],('.95',0),None,c.BOUNDS['mid'])
    with pytest.raises(ValueError):
        classify([(1,2)],('.95',0),None,c.BOUNDS['mid'])
