from inventory import *
import itertools,math
a,pairs,keys=inventory()
assert a==read(F/'inventory.json')
sys.path.insert(0,str(T))
import geometry as geo
order=read(S/'config.json')['order']
assert order==['empty','C1_top','C1_bottom','top','bottom']
val=[];cases=[];sig=set()
for group,dx,dy,yaw,mul in [('i',.012,.020,5,1),('o',.024,.040,10,-1)]:
 for i,(sx,sy) in enumerate(itertools.product([-1,1],repeat=2)):
  x,y,z=sx*dx,sy*dy,mul*sx*sy*yaw
  key=f'v40_{group}{i}'
  start=[-.95,y,math.radians(z)]
  goal=[.95,y]
  assert key not in keys and tuple(start+goal) not in pairs
  boxes={}
  noise=['tick',*key.encode(),4016]
  for g in order:
   c1=g.startswith('C1')
   m=.20 if c1 else .28
   top=g.endswith('top')
   b=None if g=='empty' else [round(x-.1,3),round(x+.1,3)]+([round(y+m,3),3.8] if top else [-3.8,round(y-m,3)])
   boxes[g]=b
   box=geo.Box(*b) if b else None
   geo.validate(start,goal,box)
   gaps=[geo.segment(q,q,box)[1] for q in (start,goal)]
   t,gap=geo.segment(start,goal,box)
   assert min(gaps)>0 and (t is not None)==c1 and (gap>=geo.D('.10'))==(box is None)
   if b:
    assert gap==geo.D('-.03' if c1 else '.05')
    yy=y+(-.5 if top else .5)
    route=[start,[-.95,yy],[.95,yy],goal]
    assert all(geo.segment(u,v,box)[1]>=geo.D('.10') for u,v in zip(route,route[1:]))
   data=[start,goal,b,4,.23]
   sig.add(H(data))
   cases.append(dict(id=key+'_'+g,key=key,scene=g,geo=H(data),signature=H([data,key,g,noise]),direct=str(gap),ends=list(map(str,gaps))))
  val.append(dict(key=key,x=x,y=y,deg=z,start=start,goal=goal,boxes=boxes,noise=noise,seed=4016))
assert len(sig)==len(cases)==len({c['signature'] for c in cases})==40
plan=dict(validation=val,order=order,cases=cases,schedule=[[arm,q['key'],q['scene']] for q in cases for arm in 'BH'],inventory=sha(F/'inventory.json'),r2=sha(S/'config.json'),candidate=sha(P(os.environ['P'])/'candidate.py'),lock=sha(D/'run.lock'),geometry=sha(T/'geometry.py'),proxy=sha(T/'proxy.py'),metrics=sha(T/'metrics.py'),checkpoint=read(P(os.environ['E39'])/'preflight.json')['h'],overlap=0)
save(F/'plan.json',plan)
print(len(sig),sha(F/'plan.json'),measure())
