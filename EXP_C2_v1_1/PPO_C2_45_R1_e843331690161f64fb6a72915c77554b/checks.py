"""Chỉ dùng dữ liệu tổng hợp và chứng nhận hình học tĩnh trước khi đóng băng."""
import sys,os
sys.path.insert(0,os.path.dirname(os.path.abspath(__file__)))
from numeric import *
from precision import Latch
sys.path.append(str(S))
from clearance import select
from score import longest
allowed.update(raw(F/'allowlist.json'))
assert get(S/'clearance.py')==P(sys.modules['clearance'].__file__)
assert len(list(P('/proc/self/task').iterdir()))==1
result=dict(flow=source_check(),start=safe())
a=np.array([.3,-.45,.1],dtype='f')
def vec(d,cs=1,sn=0,vx=0,r=.5):
 x=np.zeros(81,'f');x[:72]=r;x[72:75]=[d/10,sn,cs];x[78]=vx/.25
 return x
def example(x,expected,mode=None):
 l=Latch(1);snap=(a.tobytes(),x.tobytes())
 h,d,first,k,brake=l.select(x,a,1,0,True)
 other,branch,q=independent(x.tolist(),a.tolist(),False)
 assert k==expected==branch and other==h.tolist() and first==l.active==(k=='stop')
 if q is not None:close(q,brake)
 y,event=select(x,h,l.active,True)
 check_guard(x.tolist(),other,l.active,y.tolist(),event)
 assert snap==(a.tobytes(),x.tobytes())
 if mode:assert event['mode']==mode
 if k=='B':assert h is a
 if first:
  assert not y.any() and not l.select(vec(1),a,1,10,True)[0].any()
  l.close()
  assert Latch(2).select(vec(1),a,2,0,True)[0] is a
 return [k,h.tolist(),brake,event['mode']]
cases=[example(vec(1),'B'),example(vec(.286),'B'),example(vec(.284),'approach'),example(vec(.10,0,-1),'approach'),
 example(vec(.00499),'stop'),example(vec(.00501),'approach'),example(vec(.04,vx=.2),'stop'),example(vec(.02,vx=.2),'brake'),
 example(vec(.2,r=.03),'approach','blocked'),example(vec(.001,r=.03),'stop','latch_blocked')]
assert abs(cases[6][2][0]-.04)<1e-8 and cases[3][1][1]<0 and cases[5][1][0]*.25>.03
assert cases[-2][-1]=='blocked'
result['cases']=cases
bad=0
for x,epoch,t,ok in [(vec(0,0),1,0,True),(vec(0,float('nan')),1,0,True),(vec(.2),1,0,False),(vec(.2),2,0,True),(vec(.2),1,10,True),(vec(.2)[:-1],1,0,True),(vec(-1),1,0,True),(vec(.2).astype(float),1,0,True)]:
 l=Latch(1)
 try:l.select(x,a,epoch,t,ok)
 except ValueError:bad+=1;assert l.epoch is None
 else:raise AssertionError
for x,h,on,ok in [(vec(.1),a,True,True),(vec(.2),a,False,False),(vec(.1,r=1),a,False,True)]:
 try:select(x,h,on,ok)
 except ValueError:bad+=1
 else:raise AssertionError
result['rejections']=bad
assert terminal(True,True,True,True,12000)=='collision' and terminal(False,True,True,True,12000)=='goal'
assert runlength(100,Dec('.15'),[.03,0,.05],True,False)==101
assert not runlength(100,Dec('.15001'),zero,True,False)
for n in [99,100,101,110]:
 rows=[[t,.05 if t<=n else .05001,0.,t<=n,True] for t in range(1,111)]
 match=longest(rows,3)
 close(match,span50([(t,i,j,d,s) for t,d,s,i,j in rows],1))
 assert match[2]==n and (match[3]>=1)==(n>=101)
assert runlength(8,Dec('.04'),[.03,.001,0],True,False)==0
assert runlength(8,Dec('.04'),zero,False,False)==0
assert issue([.2,0,.2],zero)==[.195,0.,.19]
assert gap([0,0],[1,0],[.2,.4,.33,.6])[0]==Dec('.10')
assert not pass100(.09999999) and pass100(.10)
assert abs(.2**2/(2*.5)-.04)<1e-12
cfg=read(D/'plan.json')
assert len(cfg['cases'])==16
geo=[]
for v,c in zip(cfg['validation'],cfg['cases'],strict=True):
 box=v['boxes'][c['scene']];goal=v['goal']
 route=c['route'];assert route[-1]==goal
 z=[float(gap(p,q,box)[0]) for p,q in itertools.pairwise(route)]
 close(z,c['gaps']);end=float(gap(goal,goal,box)[0])
 assert min(z)>=.10 and end>=.10
 geo.append([c['id'],min(z),end,c['stream']])
result.update(geometry=geo,plan=allowed[str(D/'plan.json')],end=safe())
save('checks.json',result)
print(len(cases),bad,min(v[2] for v in geo))
