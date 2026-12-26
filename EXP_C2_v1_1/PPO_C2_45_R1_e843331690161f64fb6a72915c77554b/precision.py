"""Bộ chọn độc lập, chỉ nhận quan sát, ứng viên B và thông tin hiệu lực."""
import math
import numpy as np

class Latch:
 def __init__(self,epoch):
  self.epoch=epoch
  self.tick=0
  self.active=False
 def close(self):
  self.active=False
  self.epoch=None
 def select(self,x,a,epoch,tick,valid):
  if not (valid is True and self.epoch is not None and (epoch,tick)==(self.epoch,self.tick)
          and type(x) is np.ndarray and x.dtype==np.float32 and x.shape==(81,)
          and np.isfinite(x).all() and (abs(x)<=1).all() and (x[:73]>=0).all()
          and abs(math.hypot(float(x[73]),float(x[74]))-1)<=2**-22
          and type(a) is np.ndarray and a.dtype==np.float32 and a.shape==(3,)
          and np.isfinite(a).all() and (abs(a)<=1).all()):
   self.close()
   raise ValueError('Mất hiệu lực')
  d=10*float(x[72])
  self.tick+=10
  if self.active:return np.zeros(3,'f'),d,False,'latched',None
  if d>.285:return a,d,False,'B',None
  ux,uy=float(x[74]),float(x[73])
  vx,vy,w=float(x[78])*.25,float(x[79])*.20,float(x[80])*.80
  px=py=yaw=0.
  for _ in range(50):
   ax,ay,aw=[math.copysign(max(0.,abs(b)-s),b) for b,s in ((vx,.005),(vy,.005),(w,.01))]
   mid=yaw+.0025*(w+aw)
   px+=.005*((vx+ax)*math.cos(mid)-(vy+ay)*math.sin(mid))
   py+=.005*((vy+ay)*math.cos(mid)+(vx+ax)*math.sin(mid))
   yaw+=.005*(w+aw)
   vx,vy,w=ax,ay,aw
  brake=[px,py]
  if d<=.005 or math.hypot(ux*d-px,uy*d-py)<=.005:
   self.active=True
   return np.zeros(3,'f'),d,True,'stop',brake
  if ux*px+uy*py>=d:
   return np.zeros(3,'f'),d,False,'brake',brake
  speed=min(.20,math.sqrt(.0025+d)-.05)
  return np.array([speed*ux/.25,speed*uy/.20,0.],'f'),d,False,'approach',brake
