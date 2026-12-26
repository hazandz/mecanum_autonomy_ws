"""Quan sát step nguyên bản, không thay kết quả tính."""
import math
import numpy as np
import proxy as p
from fractions import Fraction as Q

print(p.__file__)
print("A01 chuẩn",Q(1,2)*Q(1,2)*Q(20,100)**2+3760*Q(1,1000),"m")
print("A02 chuẩn",Q(1,5)*(Q(4,10)/2+Q(1,10)+Q(4,10)/2),"m")
print("A03 chuẩn tick đầu",10+(50-30)//5,"đủ",14+100,"mất",110+30//5+1)
sample=p.Diagnostics.sample
def trace(self,t,d,v,*args,**kw):
    result=sample(self,t,d,v,*args,**kw)
    if name=="A03" and (t in (13,14,15,113,114,115,116,117,120) or result.active!=self.active):
        print(name,t,d,v,result.start,result.longest,result.active)
    if name=="A01" and t in (20,3779,3780,3781):
        print(name,t,d,v,result.active)
    return result
p.Diagnostics.sample=trace
for name,n in [("A01",379),("A02",101),("A03",12)]:
    e=p.Proxy("settle" if name=="A03" else "origin")
    e.reset(seed=42)
    for i in range(1,n+1):
        a={"A01":[0,.5,0],"A02":[0,int(i<=5),0],"A03":[int(i in (1,12)),0,0]}[name]
        obs,r,term,trunc,info=e.step(np.array(a,"f"))
        s=e.state
        if i in (2,5,n-2,n-1,n) or term:
            ref={"A01":min(Q(377,100),Q(i-1,100)),"A02":Q(1,10),"A03":0}[name]
            print(name,i,a,s.p,s.v,s.issued,len(s.history),s.diag.longest,info,
                  "sai lệch y tại cuối so với chuẩn",s.p[1]-float(ref) if i>=n-2 else "-")
        if term or trunc:break
