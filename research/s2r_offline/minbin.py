"""Chỉ nghiên cứu trên dữ liệu sau SDK. Không xuất bản LaserScan."""
import numpy as np
import math
from copy import deepcopy
from pairing import pair,bins,EPS
from x3 import node_count

def select(s,c):
    # Kiểm tra cùng header, lưới, thứ tự, đệm và tái hiện giá trị cuối.
    rec,ref,_=pair(s,c)
    if not 0<=s.header.stamp.nanosec<10**9 or len(s.intensities)!=len(s.ranges):
        raise ValueError('header hoặc intensity')
    if any(s.intensities) or any(c.channels[0].values):
        raise ValueError('ngoài cấu hình X3 đã xác minh')
    k=len(s.ranges)
    j=np.rint(np.array(c.channels[1].values,float)/s.time_increment).astype(int)
    keep=j<node_count(s)
    x,y=np.array([(p.x,p.y) for p in c.points]).reshape(-1,2)[keep].T
    j=j[keep]
    a=np.arctan2(y,x)
    r=np.hypot(x,y)
    if np.any((r<s.range_min)|(r>s.range_max)):
        raise ValueError('ngoài miền hoặc sát biên khoảng cách chưa rõ')
    b=bins(a,s)
    lo,hi=bins(a-EPS,s),bins(a+EPS,s)
    # Không thể khôi phục bit góc SDK tại biên từ Point32.
    bad=(lo!=hi)|(abs(a)>=math.pi-EPS)|(b<0)|(b>=k)
    reserved=set(lo[bad])|set(hi[bad])
    if (abs(a)>=math.pi-EPS).any():
        reserved.update([0,1,k-1])
    valid=(~bad)&~np.isin(b,list(reserved))
    groups={}
    for i in np.flatnonzero(valid):
        groups.setdefault(int(b[i]),[]).append(i)
    out=deepcopy(s)
    trace=[]
    for slot,ids in groups.items():
        if len(ids)<2:continue
        last=ids[-1]
        best=min(ids,key=r.__getitem__)
        before=s.ranges[slot]
        if not before or abs(before-r[last])>EPS:
            raise ValueError('sai nguồn ô')
        # Đồng hạng hoặc nhỏ hơn sai số XY thì giữ bản gốc.
        if r[last]-r[best]>2*EPS:
            out.ranges[slot]=float(r[best])
            out.intensities[slot]=c.channels[0].values[best]
            trace.append((slot,j[best],j[last],math.degrees(a[best]),math.degrees(a[last]),before,out.ranges[slot]))
    return out,rec,ref,trace
