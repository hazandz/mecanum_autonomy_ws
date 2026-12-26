import math
import numpy as np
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
