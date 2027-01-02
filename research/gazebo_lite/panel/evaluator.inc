# Quan sát độc lập vết vật lý để kết thúc và chấm điểm. Không chuyển trạng thái này sang actor.
from decimal import Decimal
from math import dist
def require(test,reason):
 if not test:raise RuntimeError(reason)
module=ast.parse((Path(__file__).resolve().parents[2]/'ppo2d/fixture_env.py').read_text())
exec(compile(ast.Module([x for x in module.body if getattr(x,'name',None) in ['stuck','finish','inside']],[]),'fixture_env.py','exec'))
decide=finish
def state_at(t0):
 g=odoms['gt'][t0];p=g.pose.pose.position;v=g.twist.twist
 return (p.x,p.y),math.hypot(v.linear.x,v.linear.y),abs(v.angular.z)
def row_at(t0):
 xy,s,w=state_at(t0)
 return ((t0-origin)//dt,xy,dist(xy,goal))
history=(row_at(origin),);stable=0;success=0;reason=None
def observe_tick(k):
 global stable,history,success,reason
 p,s,w=state_at(k)
 r=row_at(k);d=r[2]
 last=state_at(k-dt)
 # Kiểm tra hai đầu mỗi đoạn vật lý 10 ms.
 within=max(s,last[1])<=.03 and max(w,last[2])<=.05 and max(d,dist(last[0],goal))<=.05
 stable=stable+1 if within else 0
 emit('metric',k,d=d,s=s,w=w,stable=stable,post=bool(success))
 if r[0]%10:return
 history=history[-100:]+(r,)
 if not success:
  reason,_,_=decide(hit,stable>=100,not inside(p,(-4.,4.,-4.,4.)),stuck(history),r[0])
  if reason=='goal':
   success=k
   emit('T5',k,n=stable)
