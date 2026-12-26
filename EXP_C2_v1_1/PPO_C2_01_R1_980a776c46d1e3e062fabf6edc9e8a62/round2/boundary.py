"""Đối chứng quỹ đạo settle ở ngưỡng khi thành phần còn lại rất nhỏ."""
import sys
from pathlib import Path
from fractions import Fraction as F
import numpy as np
root=Path(__file__).resolve().parent
sys.path.insert(0,str(root/"pre" if sys.argv[1]=="pre" else root))
import proxy as p
print(p.__file__)
for k in ("xa","nhanh"):
    e=p.Proxy("settle")
    e.reset(seed=42)
    if k=="xa":
        y=F(1,50*2**25)
        print("d² - 0.15² =",y*y,"chuẩn ngoài, mất mốc tick 110, không goal bước 21")
    else:
        y=F(1,5*2**28)
        print("v² - 0.03² =",y*y,"chuẩn nhanh tại 14, mốc 15")
    for j in range(1,22 if k=="xa" else 3):
        if k=="xa":
            a=[int(j<=6),2**-25 if j==1 else 0,0]
        else:
            a=[int(j==1),2**-28 if j==2 else 0,0]
        result=e.step(np.array(a,"f"))
        if j in (2,11,20,21):
            s=e.state
            print(k,j,a,s.p,s.distance,s.diag.start,s.diag.longest,s.diag.events,result[-1])
        if e.state.done:break
