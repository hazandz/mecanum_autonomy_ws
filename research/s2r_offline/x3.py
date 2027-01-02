"""Chỉ chẩn đoán. Không tạo observation hoặc điền khoảng trống."""
import math
import numpy as np
import lidar
from collections import Counter

def node_count(scan):
    # Công thức CYdLidar.cpp:600–609, kiểm cả sai số chia float32.
    t,h=scan.scan_time,scan.time_increment
    if not (math.isfinite(t) and math.isfinite(h) and t>0 and h>0):
        return None
    n=round(t/h)
    return n if n>0 and float(np.float32(t/n))==h else None

def bin32(a,s):
    return math.ceil(float(np.float32(np.float32(np.float32(a)-s.angle_min)/s.angle_increment)))

def cloud(scan,pc):
    """PointCloud đã qua SDK. Tách bản sao cuối theo chỉ số gốc, không dựng lại tia đã loại."""
    if scan.header!=pc.header or scan.header.frame_id!='lidar_frame' or scan.header.stamp.sec<=0:
        raise ValueError('nguồn hoặc thời điểm')
    n=node_count(scan)
    k=len(scan.ranges)
    if not n or k<2 or (scan.angle_min,scan.angle_max,scan.angle_increment,scan.range_min,scan.range_max)!=tuple(map(float,np.float32([-math.pi,math.pi,float(np.float32(math.tau))/(k-1),.1,8]))):
        raise ValueError('lưới')
    if [c.name for c in pc.channels]!=['intensities','stamps'] or any(len(c.values)!=len(pc.points) for c in pc.channels):
        raise ValueError('kênh')
    rays=[]; slots={}; prev=-1; last=None; audit=Counter()
    for p,q,t in zip(pc.points,pc.channels[0].values,pc.channels[1].values,strict=True):
        if not all(map(math.isfinite,(p.x,p.y,p.z,q,t))) or p.z!=0: raise ValueError('tọa độ')
        j=round(t/scan.time_increment)
        if not prev<j<k or float(np.float32(j*scan.time_increment))!=t: raise ValueError('thứ tự')
        prev=j
        if j>=n:
            if last!=(p.x,p.y,q): raise ValueError('bản lặp')
            audit['pad']+=1
            continue
        last=(p.x,p.y,q) if j==n-1 else None
        r=math.hypot(p.x,p.y); a=math.atan2(p.y,p.x)
        if not scan.range_min<=r<=scan.range_max:
            audit['range']+=1
            continue
        # atan2 trên XY float32 không khôi phục bit góc gốc. Bỏ kết luận ở biên.
        if abs(math.remainder(a,math.pi/36))<=1e-6:
            audit['edge']+=1
            continue
        b=bin32(a,scan)
        if not 0<=b<k or bin32(a-1e-6,scan)!=bin32(a+1e-6,scan):
            audit['bin_uncertain']+=1
            continue
        if b in slots:
            audit['duplicate']+=1
            if slots[b]<r: audit['near_overwritten']+=1
        slots[b]=r
        rays.append((j,a,r,lidar._sector(a),q))
    audit['unmatched']=sum(abs(scan.ranges[b]-r)>1e-6 for b,r in slots.items())
    return rays,audit

def native(rows):
    """Góc SDK rad đã áp inverted, thứ tự gốc, khoảng m, trạng thái độc lập."""
    out=[None]*72; last=-1
    for i,a,r,status in rows:
        if type(i)!=int or i<=last or type(a)!=float or not -math.pi<=a<=math.pi or type(r)!=float:
            raise ValueError('tia')
        last=i
        if status!='MEASURED' or not float(np.float32(.1))<=r<=8: raise ValueError('không rõ')
        b=lidar._sector(a)
        out[b]=r if out[b] is None else min(out[b],r)
    return tuple(out)
