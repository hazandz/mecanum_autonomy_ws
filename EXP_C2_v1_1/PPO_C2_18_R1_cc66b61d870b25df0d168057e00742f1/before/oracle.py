"""Đáp án riêng. Không nhập proxy hoặc geometry."""
import math
import numpy as np


def corners(bounds):
    l, r, b, t = bounds
    return [(l,b),(r,b),(r,t),(l,t)]


def laser(pose, bounds):
    # Giao từng cạnh hữu hạn theo định thức, không dùng phép cắt dải.
    x, y, yaw = pose
    theta = [math.radians(k)+yaw for k in range(-180,180)]
    dx = np.array(list(map(math.cos,theta)))
    dy = np.array(list(map(math.sin,theta)))
    out = np.full(360, np.inf)
    for rect in ([(-4,4,-4,4),bounds] if bounds else [(-4,4,-4,4)]):
        pts = corners(rect)
        for (a,b),(c,d) in zip(pts, pts[1:]+pts[:1]):
            e,f = c-a,d-b
            den = dx*f-dy*e
            with np.errstate(divide='ignore',invalid='ignore'):
                length = ((a-x)*f-(b-y)*e)/den
                u = ((a-x)*dy-(b-y)*dx)/den
            ok = (abs(den)>1e-15*math.hypot(e,f)) & (length>0) & (u>=-1e-13) & (u<=1+1e-13)
            out[ok] = np.minimum(out[ok],length[ok])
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

