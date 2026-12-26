"""Bộ chọn cô lập. Chỉ gọi sau kiểm tra hiệu lực và chốt C39."""
import numpy as np

SCALE=np.array([.25,.20,.80])
STEP=np.array([.005,.005,.01])
ANGLE=np.deg2rad(np.arange(-178,180,5))
AXES=np.stack((np.cos(ANGLE),np.sin(ANGLE)))
N=np.arange(1,61)[:,None]

def forecast(x,actions):
    # Vận tốc ở biên tick theo mô hình R1. Dự báo về zero từ tick 11.
    prior=x[78:81].astype(float)*SCALE
    target=actions.astype(float)[:,None,:]*SCALE
    span=np.minimum(N,10)*STEP
    w=np.clip(target,prior-span,prior+span)
    w=np.sign(w)*np.maximum(0.,np.abs(w)-np.maximum(0,N-10)*STEP)
    mid=(w+np.concatenate([np.broadcast_to(prior,(len(w),1,3)),w[:,:-1]],axis=1))*.5
    yaw=.01*(np.cumsum(mid[:,:,2],axis=1)-.5*mid[:,:,2])
    inc=.01*(mid[:,:,0]+1j*mid[:,:,1])*np.exp(1j*yaw)
    q=np.cumsum(inc,axis=1)
    proj=np.stack([q.real,q.imag],axis=2)@AXES+.035*np.abs(q)[:,:,None]
    approach=np.maximum(0.,np.max(proj,axis=1))
    return np.minimum(.135,(8.*x[:72].astype(float)-approach).min(axis=1)-.23-.0071-.000001)

def enough(g):
    return g>=.10

def select(x,h,latched,valid):
    if not (valid is True and type(latched) is bool and type(x) is np.ndarray and
            x.shape==(81,) and x.dtype==np.float32 and np.isfinite(x).all() and
            (abs(x)<=1).all() and x[72]>=0 and np.float32(.1/8)<=x[:72].min()<1 and
            type(h) is np.ndarray and h.shape==(3,) and h.dtype==np.float32 and
            np.isfinite(h).all() and (abs(h)<=1).all() and (not latched or not h.any())):
        raise ValueError("Đầu vào không hợp lệ")
    options=h[None]
    bounds=forecast(x,options)
    chosen=0
    mode='latch' if latched else 'pass'
    if not enough(bounds[0]):
        if not h.any():
            mode='latch_blocked' if latched else 'blocked'
        else:
            grid=[[float(x[78])+a,float(x[79])+b,h[2]] for a in (-.2,0.,.2) for b in (-.25,0.,.25)]
            options=np.vstack((h,np.clip(np.array(grid,dtype='f'),-1,1),np.zeros(3,'f')))
            bounds=np.r_[bounds,forecast(x,options[1:])]
            legal=[j for j in range(1,11) if enough(bounds[j])]
            if legal:
                def rank(j):
                    dx,dy,_=(options[j].astype(float)-h)*SCALE
                    return (dx*dx+dy*dy,-bounds[j],j)
                chosen=min(legal,key=rank)
                mode='divert' if options[chosen].any() else 'brake'
            else:
                chosen=10
                mode='blocked'
    if not np.isfinite(bounds).all():
        raise ArithmeticError("Dự báo không hữu hạn")
    return options[chosen],dict(h=h.tolist(),physical=(h*SCALE).tolist(),options=options.tolist(),
        bounds=bounds.tolist(),index=chosen,mode=mode,feasible=[bool(enough(g)) for g in bounds],
        no_feasible=not bool(enough(bounds[chosen])),change=not np.array_equal(h,options[chosen]))
