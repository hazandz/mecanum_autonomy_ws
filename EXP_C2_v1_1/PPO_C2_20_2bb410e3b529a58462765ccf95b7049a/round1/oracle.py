"""Đáp án riêng. Không nhập proxy hoặc geometry."""
import math
import numpy as np


def corners(bounds):
    l, r, b, t = bounds
    return [(l,b),(r,b),(r,t),(l,t)]


# Đáp án tia độc lập dùng đoạn hữu hạn, số nguyên và lượng giác mpmath.
from functools import lru_cache
import mpmath as mp


@lru_cache(maxsize=32)
def directions(yaw):
    # Tách lưới khỏi yaw. Làm tròn hướng về cùng mẫu nhị phân ở độ chính xác cao.
    with mp.workdps(410):
        n = int(mp.nint(mp.mpf(yaw)*180/mp.pi))
        # math.radians dùng hệ số chuyển đổi binary64.
        grid = yaw == n*float(mp.pi/180)
        rotation = mp.mpf(0) if grid else mp.mpf(yaw)
        scale = 1 << 1320
        rays = []
        for i in range(-180,180):
            k = i+n if grid else i
            if grid and k%45 == 0:
                m = int(mp.nint(scale/mp.sqrt(2)))
                vals = (scale,m,0,-m,-scale,-m,0,m)
                pair = vals[k//45%8], vals[(k//45-2)%8]
            else:
                z = mp.expj(rotation + mp.pi*k/180)
                pair = tuple(int(mp.nint(a*scale)) for a in (z.real,z.imag))
            rays.append(pair)
        return scale, rays


def edges(pose, rect):
    x,y,yaw = map(float,pose)
    scale,rays = directions(yaw)
    values = [z.as_integer_ratio() for z in (x,y,*map(float,rect))]
    denom = max(b for a,b in values)
    x,y,l,r,b,t = [u*(denom//v) for u,v in values]
    # Cắt cạnh đứng hoặc ngang. Dùng tích có dấu để thử hai đầu đoạn
    # trước khi chia. Cạnh thẳng hàng có đầu mút trên cạnh vuông góc.
    sides = [(l-x,b-y,t-y),(r-x,b-y,t-y),(b-y,l-x,r-x),(t-y,l-x,r-x)]
    result = []
    for u,v in rays:
        best = float("inf")
        for (d,lo,hi),a,h in zip(sides,(u,u,v,v),(v,v,u,u)):
            if d*a <= 0:
                continue
            det = d*h
            if lo*a <= det <= hi*a or hi*a <= det <= lo*a:
                best = min(best,(d*scale)/(a*denom))
        result.append(best)
    return result


def laser(pose, bounds):
    out = np.array(edges(pose,(-4,4,-4,4)))
    if bounds:
        out = np.minimum(out,edges(pose,bounds))
    out[out>8] = np.inf
    bins = [1.]*72
    for angle, value in enumerate(out,-180):
        j = math.floor(angle/5)+36
        bins[j] = min(bins[j],value*.125)
    return out,np.array(bins)


def boxdist(x,y,rect):
    l,r,b,t = rect
    return math.hypot(max(l-x,0,x-r),max(b-y,0,y-t))


def path(a,b,rect):
    # Min từ hai đầu, chiếu bốn đỉnh lên đoạn và cắt cạnh.
    x,y = a
    dx,dy = b[0]-x,b[1]-y
    length2 = dx*dx+dy*dy
    gap = 3.77-max(abs(v) for v in a+b)
    roots = []
    if max(abs(x),abs(y))>=3.77:
        roots.append(0.)
    for v,z in ((dx,x),(dy,y)):
        if v:
            roots.append((math.copysign(3.77,v)-z)/v)
    if rect:
        best = min(boxdist(x,y,rect),boxdist(*b,rect))
        if boxdist(x,y,rect)<=.23:
            roots.append(0.)
        if length2:
            for h,k in corners(rect):
                dot = (h-x)*dx+(k-y)*dy
                u = min(1,max(0,dot/length2))
                best = min(best,math.hypot(x+u*dx-h,y+u*dy-k))
                # Hợp bốn đĩa và các dải tạo miền va chạm.
                det = dot*dot-length2*((h-x)**2+(k-y)**2-.23**2)
                if det>=0:
                    roots.append((dot-math.sqrt(det))/length2)
            l,r,low,high = rect
            for z,v,o,w,i,j,m,n in ((x,dx,y,dy,l,r,low,high),(y,dy,x,dx,low,high,l,r)):
                if v:
                    for side in (i,j):
                        t = (side-z)/v
                        if 0<=t<=1 and m<=o+t*w<=n:
                            best = 0.
                    for side in (i-.23,j+.23):
                        t = (side-z)/v
                        if m<=o+t*w<=n:
                            roots.append(t)
        gap = min(gap,best-.23)
    return min((t for t in roots if 0<=t<=1),default=None),gap

