"""Q23. Mã SI, trạng thái bất biến, giao ba khoảng theo I08 và dự phòng K."""
import numpy as np

U = (250000, 200000, 800000)
B = (10000, 10000, 20000)
C = (800, 800, 1600)
REST = ((0,0),)*3

def require(condition, message):
    if not condition:
        raise ValueError(message)

def decode(action):
    require(type(action) is np.ndarray and action.dtype == np.float32 and
            action.shape == (3,) and np.isfinite(action).all() and
            (np.abs(action)<=1).all(), "action")
    codes = []
    for a, limit in zip(action,U):
        n,d = float(a).as_integer_ratio()
        q,r = divmod(abs(n)*limit,d)
        codes.append((-1 if n<0 else 1)*(q+int(2*r>d)))
    return tuple(codes)

def reserve(m,c):
    k = max(0,(m-1)//c)
    return k*m-c*k*(k+1)//2

def valid(i,u,b):
    return (type(u) is type(b) is int and abs(u)<=U[i] and abs(b)<=B[i] and
            abs(u+((b>0)-(b<0))*reserve(abs(b),C[i]))<=U[i])

def upper(room,i):
    lo,hi = 0,B[i]+1
    while hi-lo>1:
        m = (lo+hi)//2
        if m+reserve(m,C[i])<=room:
            lo=m
        else:
            hi=m
    return lo

def axis(i,u,b,z):
    require(valid(i,u,b) and type(z) is int and abs(z)<=U[i],"K hoặc đích")
    a=max(b-C[i],-upper(U[i]+u,i))
    h=min(b+C[i],upper(U[i]-u,i))
    require(a<=h,"giao rỗng")
    d=min(max(z-u,a),h)
    require(valid(i,u+d,d),"K sau")
    return u+d,d

def update(state,z,dt_ns):
    require(type(dt_ns) is int and dt_ns==20000000,"dt")
    result=tuple(axis(i,*s,t) for i,s,t in zip(range(3),state,z,strict=True))
    require(result[0][0]**2+result[1][0]**2<=102500000000,"chuẩn phẳng")
    return result

def norm(state):
    return tuple(u/m for (u,_),m in zip(state,U,strict=True))

def velocity(state):
    return tuple(u/1000000 for u,_ in state)
