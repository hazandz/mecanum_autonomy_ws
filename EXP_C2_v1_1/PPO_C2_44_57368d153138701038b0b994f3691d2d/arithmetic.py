"""Tính lại bằng truy hồi từng tick, độc lập với phép tính theo mảng của bộ chọn."""
import math,struct,numpy as np
def f32(a):
 return struct.unpack('<f',struct.pack('<f',a))[0]
V=(.25,.2,.8)
theta=[math.radians(5*j-178) for j in range(72)]
cos=np.array(list(map(math.cos,theta)))
sin=np.array(list(map(math.sin,theta)))
def predict(x,cmd):
 w=[float(a)*b for a,b in zip(x[78:],V)]
 t=[a*b for a,b in zip(cmd,V)]
 path=[(0.,0.)];yaw=0.
 for k in range(60):
  v=[a+max(-s,min(s,b-a)) for a,b,s in zip(w,t if k<10 else (0,0,0),(.005,.005,.01))]
  dx,dy,da=[.005*(a+b) for a,b in zip(w,v)]
  c=math.cos(yaw+da/2);s=math.sin(yaw+da/2)
  u,r=path[-1];path.append((u+dx*c-dy*s,r+dx*s+dy*c))
  yaw+=da;w=v
 assert math.hypot(*w[:2])<1e-12
 u,r=np.array(path).T[:,:,None]
 v=np.asarray(x[:72],float)*8-(cos*u+sin*r)-.035*np.hypot(u,r)
 return min(.135,float(v.min())-.237101)
def verify(x,h,latched,choice,log):
 assert log['h']==h and log['physical']==[a*b for a,b in zip(h,V)]
 opts=[h]
 if predict(x,h)<.1 and any(h):
  for j in range(9):
   a=f32(float(x[78])+(j//3-1)*.2);b=f32(float(x[79])+(j%3-1)*.25)
   opts.append([max(-1.,min(1.,a)),max(-1.,min(1.,b)),h[2]])
  opts.append([0.]*3)
 assert opts==log['options']
 d=[predict(x,z) for z in opts];f=[g>=.1 for g in d]
 err=max(abs(a-b) for a,b in zip(d,log['bounds'],strict=True))
 assert err<2e-12 and f==log['feasible']
 if f[0] or len(f)==1:
  i=0;mode=('latch' if latched else 'pass') if f[0] else ('latch_blocked' if latched else 'blocked')
 elif any(f):
  costs=[]
  for j,z in enumerate(opts):
   if f[j]:
    a=(z[0]-h[0])*.25;b=(z[1]-h[1])*.20
    costs.append((a*a+b*b,-log['bounds'][j],j))
  i=min(costs)[2];mode='divert' if any(opts[i]) else 'brake'
 else:i=10;mode='blocked'
 assert choice==opts[i] and log['index']==i and log['mode']==mode and log['no_feasible']==(not f[i]) and log['change']==(choice!=h)
 assert not latched or choice==[0.]*3
 return err
