"""Đánh giá số học trên các thành phần ECM của bước đã chốt. Không cấp số đo cho actor."""
import math
from domain import *
def radius(values):
 return sum(F(math.ulp(x))/2 for x in values)
def projection(post):
 q=post[3:7];d=radius(q)
 need(sum(x*x for x in map(F,q))>(F(1,2)+d)**2,'QUAT')
 a=project(post)
 def err(v):
  return radius(v)+8*d*sum(abs(F(x)) for x in v)
 h=err(post[7:10]);w=err(post[10:])
 return a,(h,h,w)
def verify(post):
 a,e=projection(post)
 screen(a)
 screen(tuple(abs(x)+h for x,h in zip(a,e)))
def compare_pose(pre,post):
 delta=tuple(100*(F(b)-F(a)) for a,b in zip(pre[:3],post[:3]))
 p=100*(radius(pre[:3])+radius(post[:3]))
 out=[]
 for z in pre,post:
  q=z[3:7];u=rotate(q,delta)
  out.append((u[:2],p+8*radius(q)*sum(map(abs,delta))))
 return out
