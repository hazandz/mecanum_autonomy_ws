"""Động học và tiếp xúc cho một thân và tối đa một hộp C2."""
from math import sin, cos, hypot, atan2, pi, dist, isfinite
from decimal import Decimal
from fractions import Fraction as F
from functools import lru_cache
from limiter import require

H=(.20,.14)
K=F(203,1000)
R=F(485,10000)
SIGNS=((-1,-1),(1,1),(1,-1),(-1,1))
CORNERS=tuple((x,y) for x in (-H[0],H[0]) for y in (-H[1],H[1]))

@lru_cache(1024)
def wheels(v):
    x,y,w=map(lambda a:F(str(a)),v)
    return tuple((x+i*y+j*K*w)/R for i,j in SIGNS)

def fk(delta):
    a,b,c,d=delta
    return ((a+b+c+d)*R/4,(-a+b+c-d)*R/4,(-a+b-c+d)*R/(4*K))

def encoder(v,elapsed):
    increments=tuple(i*F(str(elapsed)) for i in wheels(v))
    return increments,tuple(float(a*100) for a in fk(increments))

def rot(a,x,y):
    c,s=cos(a),sin(a)
    return c*x-s*y,s*x+c*y

def advance(p,v,t):
    x,y,a=p
    u,h,w=v
    if a==0 and w==0:
        # Tránh cộng dồn sai số binary64 khi chuyển động trên lưới SI.
        return (*[float(Decimal(str(i))+Decimal(str(j))*Decimal(str(t)))
                  for i,j in ((x,u),(y,h))],a)
    z=w*t/2
    scale=t if z==0 else t*sin(z)/z
    dx,dy=rot(a+z,u,h)
    return x+dx*scale,y+dy*scale,a+2*z

def local(p,q):
    return rot(-p[2],q[0]-p[0],q[1]-p[1])

def gap(p,box):
    x,y,a=p
    c,s=abs(cos(a)),abs(sin(a))
    dx,dy=.2*c+.14*s,.2*s+.14*c
    gaps=[(4-x-dx,'x+'),(4+x-dx,'x-'),(4-y-dy,'y+'),(4+y-dy,'y-')]
    if box:
        l,r,b,t=box
        X,Y=(l+r)/2,(b+t)/2
        A,D=(r-l)/2,(t-b)/2
        u,h=local(p,(X,Y))
        gaps.append((max(abs(X-x)-A-dx,abs(Y-y)-D-dy,
                         abs(u)-.2-A*c-D*s,abs(h)-.14-A*s-D*c),'box'))
    return min(gaps)

def extrema(a,b,w,h):
    # Nghiệm của a*cos(wt)+b*sin(wt). Mỗi đoạn ngắn hơn nửa vòng.
    if w and (a or b):
        t=atan2(-a,b)
        for j in (-1,0,1):
            q=(t+j*pi)/w
            if 0<q<h:
                yield q

def settled(p,v,goal,h=.01):
    u,y,w=v
    if hypot(u,y)>.03 or abs(w)>.05:
        return False
    x,z=local(p,goal)
    # Đạo hàm nửa bình phương khoảng cách nhân w.
    times=(0.,h,*extrema(-w*(x*u+z*y),u*u+y*y-w*(z*u-x*y),w,h))
    return all(dist(advance(p,v,t)[:2],goal)<=.15 for t in times)

def straight(p,v,box,h):
    # SAT liên tục: mỗi trục cho đúng một khoảng thời gian giao đóng.
    def num(x):
        return F(str(x))
    x,y=map(num,p[:2])
    c,d=num(cos(p[2])),num(sin(p[2]))
    u,b=map(num,v[:2])
    vx,vy=c*u-d*b,d*u+c*b
    hx,hy=map(num,H)
    dx,dy=hx*abs(c)+hy*abs(d),hx*abs(d)+hy*abs(c)
    hits=[]
    for axis,position,speed,radius in [('x',x,vx,dx),('y',y,vy,dy)]:
        for sign in (-1,1):
            margin=4-radius-position*sign
            if margin<=0 or speed*sign>0:
                t=F(0) if margin<=0 else margin/(speed*sign)
                if t<=num(h):
                    hits.append((t,axis+('+' if sign>0 else '-')))
    if box:
        l,r,b,t=map(num,box)
        ex,ey=(r-l)/2,(t-b)/2
        X,Y=x-(l+r)/2,y-(b+t)/2
        start,end=F(0),num(h)
        for a,b in [(1,0),(0,1),(c,d),(-d,c)]:
            center=a*X+b*Y
            z=a*vx+b*vy
            size=ex*abs(a)+ey*abs(b)+hx*abs(a*c+b*d)+hy*abs(b*c-a*d)
            if z:
                lo,hi=sorted(((-size-center)/z,(size-center)/z))
                start,end=max(start,lo),min(end,hi)
            elif abs(center)>size:
                break
        else:
            if start<=end:
                hits.append((start,'box'))
    if hits:
        t,name=min(hits)
        return float(t),name
    return h,None

def sweep(p,v,box=None,h=.01):
    # SAT cho cận dưới tách, tốc độ điểm nhanh nhất cho cận trên dịch chuyển.
    g,name=gap(p,box)
    speed=hypot(*v[:2])+hypot(*H)*abs(v[2])
    if g>speed*h+3e-13:
        return h,None
    if not v[2]:
        return straight(p,v,box,h)
    if g<=0:
        return 0.,name
    u,y,w=v
    candidates=[]
    # Quay tại chỗ: đỉnh đi trên đường tròn, cực trị theo trục bằng đúng bán kính.
    pure=u==0 and y==0
    def face(point,derivative,omega,axis,edge,label):
        # Chia tại tất cả cực trị. Kiểm cả khi nghiệm không đổi dấu.
        a,b=derivative
        A,B=((a,-b),(b,a))[axis]
        times=[0.,*sorted(extrema(A,B,omega,h)),h]
        def f(t):
            value=point(t)[axis]
            if pure and omega==w and t in times[1:-1]:
                value=p[axis]+(1 if value>p[axis] else -1)*hypot(*H)
            return value-edge
        def record(t):
            if label=='box':
                # Cạnh đang xét có giới hạn trên trục vuông góc.
                k=1-axis
                bounds=box[2*k:2*k+2] if omega==w else (-H[k],H[k])
                if not bounds[0]<=point(t)[k]<=bounds[1]:
                    return
            candidates.append((t,label))
        for left,right in zip(times,times[1:]):
            fl,fr=f(left),f(right)
            if fl*fr<0:
                for _ in range(54):
                    mid=(left+right)*.5
                    if fl*f(mid)>0:
                        left=mid
                    else:
                        right=mid
                record(right)
        for t in times[1:]:
            if f(t)==0:
                record(t)
    for a,b in CORNERS:
        def moving(t):
            X,Y,A=advance(p,v,t)
            dx,dy=rot(A,a,b)
            return X+dx,Y+dy
        vel=rot(p[2],u-w*b,y+w*a)
        for k in range(2):
            for sign in (-1,1):
                face(moving,vel,w,k,4*sign,'xy'[k]+('+' if sign>0 else '-'))
            if box:
                for edge in box[2*k:2*k+2]:
                    face(moving,vel,w,k,edge,'box')
    if box:
        for X in box[:2]:
            for Y in box[2:]:
                a,b=local(p,(X,Y))
                for k in range(2):
                    for sign in (-1,1):
                        face(lambda t:local(advance(p,v,t),(X,Y)),(w*b-u,-w*a-y),-w,k,sign*H[k],'box')
    for t,label in sorted(candidates):
        d,obj=gap(advance(p,v,t),box)
        if obj==label and d<=3e-14:
            return t,label
        raise ValueError(('nghiệm và SAT không nhất quán',p,v,t,d))
    require(gap(advance(p,v,h),box)[0]>0,'tiếp xúc chưa phân giải')
    return h,None
