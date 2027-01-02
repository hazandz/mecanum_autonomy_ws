"""M1 cho SIM. Dùng đúng hệ số hữu tỉ SI trên số double đã ghi."""
from fractions import Fraction as F
from math import isfinite
import numpy as np
U=F(1,4),F(1,5),F(4,5)
K=F(203,1000)
R=F(97,2000)
half=F(1,2000000000)
M=U[0]+half,U[1]+half,F(1,4)+half/K
layout=((-1,-1),(1,1),(1,-1),(-1,1))
dt=10000000
def need(v,why):
 if not v:raise ValueError(why)
def floats(v,n):
 need(type(v)==tuple and len(v)==n and all(type(a)==float and isfinite(a) for a in v),'FINITE64')
def lattice(q0,q1,omega,code,v):
 for a in q0,q1,omega:floats(a,4)
 floats(v,3)
 need(len(code)==3 and all(type(x)==int and abs(x)<=b for x,b in zip(code,(250000,200000,250000))),'C')
 x,y,z=code
 e=[]
 for a,b,w,(i,j) in zip(q0,q1,omega,layout):
  ideal=F(1000*(x+i*y)+203*j*z,10**9)
  need(a+.01*w==b,'INTEGRATION')
  e.extend((abs(R*F(w)-ideal),abs(R*100*(F(b)-F(a))-ideal)))
 need(max(e)<half,'IK_CELL')
 need(all(abs(F(j))<m for j,m in zip(v,M)),'M')
 return float(max(e))
def rotate(q,v):
 w,x,y,z=map(F,q);a,b,c=map(F,v);r=w*w+x*x+y*y+z*z
 need(r>0,'QUAT')
 return (a+2*((x*y+w*z)*b+(x*z-w*y)*c-(y*y+z*z)*a)/r,
 b+2*((x*y-w*z)*a+(y*z+w*x)*c-(x*x+z*z)*b)/r,
 c+2*((x*z+w*y)*a+(y*z-w*x)*b-(x*x+y*y)*c)/r)
def project(post):
 floats(post,13)
 q=post[3:7]
 return (*rotate(q,post[7:10])[:2],rotate(q,post[10:])[2])
def screen(body):
 need(body is not None and len(body)==3 and all(type(x)==F for x in body),'S_UNKNOWN')
 need(all(abs(j)<=u for j,u in zip(body,U)) and sum(x*x for x in body[:2])<=F(41,400),'S_BODY')
def encode(v,base,mode):
 # Chỉ biến đổi biểu diễn ngoại tuyến sau khi gọi kiểm chứng.
 floats(v,3)
 need(mode in ('A','B') and all(abs(F(j))<m for j,m in zip(v,M)),'M')
 x=tuple(a/float(u) for a,u in zip(v,U))
 y=x if mode=='A' else tuple(max(-1.,min(1.,a)) for a in x)
 z=base.copy();z[75:78]=y
 return z,x,y
def provenance(meta,t,ep):
 need(type(t)==int and type(ep)==int and t>0 and ep>0 and t%dt==0,'CLOCK')
 need(type(meta)==tuple and len(meta)==9 and all(type(a)==int for a in meta[:3]) and meta==(ep,t-dt,t,'GZ/Model/joint_states','base_link','rad','rad/s','LF RF LB RB','OK'),'PROVENANCE')
