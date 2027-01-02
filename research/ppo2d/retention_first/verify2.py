"""Kiểm lại ngoại tuyến phép đo và lệnh từ vết bền. Không chạy lại cảnh."""
import sys
sys.path.insert(0,'.')
from retention import *
from verify_next import check_eval,check_train
from audit2 import audit
def obs_check(c,tr):
 obs,ticks,tail=tr
 est=tuple(a+b for a,b in zip(c['start'],c['bias']))
 q=limiter.REST;last=0;meas=(0.,0.,0.)
 def check(k,p,o):
  tag=lambda t,x,src:sensor.Sample(1,t,t*10**7,x,src)
  actual=sensor.assemble(1,k,tuple(c['goal']),tag(k,core.scan(c,k,tuple(p)),sensor.SRC),tag(k,(est,meas),'FK'),tag(last,limiter.norm(q),'Q23'))[0]
  assert actual.tobytes()==np.array(o,'f').tobytes()
 def move(v,dt,k):
  nonlocal meas,est
  meas=ph.encoder(tuple(v),dt)[1]
  if 'offset_ns' in c:
   meas=(*meas[:2],meas[2]+g[bisect.bisect_right(rx,c['offset_ns']+(k+1)*10**7)-1])
  est=ph.advance(est,meas,.01)
 for k,p,v,Q,t,dt,*_ in ticks:
  if k%10==0:check(k,p,obs[k//10][0])
  move(v,dt,k);last=t;q=tuple(map(tuple,Q))
 for k,o,a,rows in tail:
  check(k,rows[0][0],o)
  for j,(p,v,Q,dt,hit) in enumerate(rows,k):
   if j%2==0:last=j
   q=tuple(map(tuple,Q));move(v,dt,j)
 return len(obs)+len(tail)
def drift():
 for r,split in [(R,'holdout'),(P('.'),'dev')]:
  for d in sorted((r/'out').glob(split+'-*@*')):
   name=d.name.split('-',1)[1];n,k=name.split('@');base=r/'out'/n
   cfg=get(base/'config.json');p=model(cfg)
   pin=get(base/f'ref{k}.json')['pin'];restore(p,base/f'CP{k}',pin)
   u=get('tailFK.vectors.json')['vectors']
   x=T.tensor([a['obs'] for a in u])
   with T.no_grad():
    old=model(cfg).compute(x)[0];new=p.compute(x)[0]
    assert T.equal(old.stddev,new.stddev)
    kl=T.distributions.kl.kl_divergence(old,new).sum(1)
    print(name,'KL114',kl.mean().item(),kl.max().item(),'max Δmean',abs(old.mean-new.mean).max().item())
if __name__=='__main__':
 check_train();audit(P('.'),'actual.csv');drift()
 for split in ('dev','holdout'):
  check_eval(split);q=summary(split)
  for name,rows in q.items():
   guard('đối chiếu cảm biến')
   cases=get(split+'.lock')
   nb=sum(obs_check(c,json.loads(zlib.decompress((P('out')/(split+'-'+name)/f'{j}.zlib').read_bytes()))) for j,c in enumerate(cases))
   log('retention.csv',dict(panel=split,candidate=name,checked81=nb,**gate(q['tailFK'],rows)))
 guard('đóng xác minh')
