import sys
from pathlib import Path
from fractions import Fraction as Q
import numpy as np
d=Path(__file__).resolve().parent
sys.path.insert(0,str(d/"pre" if sys.argv[1]=="pre" else d))
import proxy as p
print(p.__file__)
e=p.Proxy("settle")
e.reset(seed=42)
print("v² - .03² =",Q(1,5*2**30)**2,"chuẩn 15..114, 99 khoảng, chưa goal")
for j,a in enumerate([[1,0,0],[0,2**-30,0]]+[[0,0,0]]*9+[[1,1,0]],1):
    r=e.step(np.array(a,"f"))
    if j in (2,11,12):
        print(j,a,e.state.diag,r[-1])
