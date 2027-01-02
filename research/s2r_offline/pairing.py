"""Đối chiếu sau resize. Không suy ngược gói phần cứng."""
import math,numpy as np,lidar
from x3 import node_count
EPS=1.e-6

def reduce_min(sec,r):
    out=np.full(72,np.inf)
    np.minimum.at(out,sec,r)
    return out

def bins(angle,s):
    return np.ceil((angle.astype('f')-np.float32(s.angle_min))/np.float32(s.angle_increment)).astype(int)

def pair(s,c):
    if s.header!=c.header or s.header.frame_id!='lidar_frame' or s.header.stamp.sec<=0:
        raise ValueError('không cùng vòng')
    n=node_count(s)
    k=len(s.ranges)
    if not n or k<2 or (s.angle_min,s.angle_max,s.angle_increment,s.range_min,s.range_max)!=tuple(map(float,np.float32([-math.pi,math.pi,float(np.float32(math.tau))/(k-1),.1,8]))):
        raise ValueError('lưới hoặc thời gian')
    if [u.name for u in c.channels]!=['intensities','stamps'] or any(len(u.values)!=len(c.points) for u in c.channels):
        raise ValueError('kênh')
    xyz=np.array([(p.x,p.y,p.z) for p in c.points]).reshape(-1,3)
    quality,t=[np.array(u.values) for u in c.channels]
    if not all(np.isfinite(v).all() for v in (xyz,quality,t)) or xyz[:,2].any():
        raise ValueError('điểm')
    idx=np.rint(t.astype(float)/s.time_increment).astype(int)
    if not (np.all((idx>=0)&(idx<k)) and (np.diff(idx)>0).all() and np.array_equal(idx.astype('f')*np.float32(s.time_increment),t)):
        raise ValueError('thứ tự')
    keep=idx<n
    pad=int((~keep).sum())
    if n<k and (pad or n-1 in idx):
        if pad!=k-n or n-1 not in idx or np.any(xyz[-pad-1:]!=xyz[-1]) or np.any(quality[-pad-1:]!=quality[-1]):
            raise ValueError('đệm')
    x,y=xyz[keep,:2].T
    ang=np.arctan2(y,x)
    r=np.hypot(x,y)
    if ((r<s.range_min-EPS)|(r>s.range_max+EPS)).any():
        raise ValueError('miền')
    lo,hi=bins(ang-EPS,s),bins(ang+EPS,s)
    b=bins(ang,s)
    sure=(lo==hi)&(b>=0)&(b<k)&(abs(ang)<math.pi-EPS)
    unknown=np.zeros(k,bool)
    for u in (lo,hi):
        unknown[u[~sure].clip(0,k-1)]=True
    if (abs(ang)>=math.pi-EPS).any():
        unknown[[0,1,-1]]=True
    good=sure & ~unknown[b.clip(0,k-1)]
    wire=np.array(s.ranges,float)
    if not np.all((wire==0)|((wire>=s.range_min)&(wire<=s.range_max))):
        raise ValueError('ô')
    last=np.zeros(k)
    minimum=np.full(k,np.inf)
    # Ghi theo thứ tự driver, chỉ so trên ô không có ứng viên sát biên.
    for j,v in zip(b[good],r[good]):
        last[j]=v
    np.minimum.at(minimum,b[good],r[good])
    err=np.abs(last-wire)
    mismatch=((err>EPS)&~unknown)
    collision=int(good.sum()-np.count_nonzero(last))
    zero=int((wire==0).sum())
    grid=max(k-n,0)
    missing=min(n,k)-len(r)
    other=zero-grid-missing-collision
    # Các ô chưa giải được hoặc không tái hiện đúng luôn giữ trạng thái chưa rõ.
    if mismatch.any() or other<0:
        raise ValueError('không tái hiện')
    wangle=s.angle_min+s.angle_increment*np.arange(k)
    ids=np.array([lidar._sector(v) for v in wangle])
    w=reduce_min(ids[wire>0],wire[wire>0])
    left=np.array([lidar._sector(v-EPS) for v in ang],int)
    right=np.array([lidar._sector(v+EPS) for v in ang],int)
    valid=(left==right)&(r>=s.range_min)&(r<=s.range_max)
    alt=reduce_min(left[valid],r[valid])
    near=(last>minimum+2*EPS)
    timing=np.abs(t.astype(float)-idx*s.time_increment)
    rec=dict(inferred=n,cloud=len(t),pad=pad,truncated=max(n-k,0),survivors=len(r),zero=zero,grid=grid,absent=missing,collision=collision,residual=other,
             uncertain_rays=int((~sure).sum()),uncertain_bins=int(unknown.sum()),checked_valid=int((last>0).sum()),checked_zero=int(((wire==0)&~unknown).sum()),
             max_error_m=err[~unknown].max(initial=0.),stamp_rounding_ns=timing.max(initial=0.)*1e9,
             overwritten_nearer=int(near.sum()),max_loss_m=(last-minimum).max(initial=0.),edge_or_range=int((~valid).sum()),
             changed_sector=int((ids[b[good&valid]]!=left[good&valid]).sum()),intensity_nonzero=int(np.count_nonzero(quality)),
             near_le034_lost=int((near&(minimum<=.34)&(last>.34)).sum()))
    return rec,w,alt
