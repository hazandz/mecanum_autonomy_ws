import sys,os
sys.path.insert(0,os.path.dirname(os.path.abspath(__file__)))
from proof import *
assert full()==raw(F/'before.json')
a=proof();b=synthetic();c=flow()
assert F==P(os.environ['F']) and W==P(os.environ['W']) and S==P(os.environ['Y']) and D==P(os.environ['U'])
assert T==P(os.environ['T']) and E.parent==P(os.environ['S']) and G==P(os.environ['E39']) and C.parent==P(os.environ['P'])
assert all(not (F/x).exists() for x in results+['stop.json','audit_started.json'])
m=safe()
assert m[0]<1200 and m[1]>=1224*M and m[3]<1000*M and m[9]<22*M
assert len(list(P('/proc/self/task').iterdir()))==1
save('prelock.json',dict(proof=a,synthetic=b,flow=c,usage=m))
print(a,b,m[:10])
