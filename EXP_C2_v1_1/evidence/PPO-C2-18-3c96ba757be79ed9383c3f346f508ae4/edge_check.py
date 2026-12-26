"""Tia +45°, mức y ở cạnh trước quyết định có vào hộp."""
from decimal import Decimal as D
import math,sys
import proxy as p
fail=0
for y in (-.730000000000001,-.73,-.729999999999999,-.72999999999999):
    exact=D(str(y))+D('.85')
    expect=(.85 if exact<=D('.12') else min(4.95,4-y))*math.sqrt(2)
    result=p.rays((-.95,y,0),p.Box(-.1,.1,-.12,.12))[225]
    print(y,exact,expect,result,abs(expect-result)<=2e-12)
    fail+=int(abs(expect-result)>2e-12)
sys.exit(bool(fail))
