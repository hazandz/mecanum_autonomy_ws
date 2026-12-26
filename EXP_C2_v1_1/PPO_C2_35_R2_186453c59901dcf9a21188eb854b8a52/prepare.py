from base import *
import itertools,math
sys.path.insert(0,str(W))
import geometry as geo
data=read(D/'geometry.json')
order=['empty','C1_top','C1_bottom','top','bottom']
old=set()
for folder in (V,U,H):
 c=read(folder/'config.json')
 assert c['order']==order
 assert {(k['x'],k['y'],k['deg']) for k in c['validation']}==set(itertools.product([-.018,.018],[-.03,.03],[-7.5,7.5]))
 for k in c['validation']:
  old.add(k['key'])
  assert k['seed']!=3516
  for g in order[1:]:
   sign=1 if g.endswith('top') else -1
   assert round(sign*(k['boxes'][g][2 if sign==1 else 3]-k['y']),3)==(.2 if g.startswith('C1') else .28)
val=[]
assert len(data['keys'])==16 and len(data['rows'])==80
for group,a,b,c in [('i',.009,.015,3.75),('o',.027,.045,11.25)]:
 for i,(x,y,z) in enumerate(itertools.product([-a,a],[-b,b],[-c,c])):
  key=f'v35_{group}{i}'
  k=data['keys'][len(val)]
  start=[-.95,y,math.radians(z)]
  goal=[.95,y]
  assert key not in old and k==dict(key=key,dx=x,dy=y,deg=z,start=start,goal=goal,noise=['tick',*key.encode(),3516])
  boxes={}
  for j,g in enumerate(order):
   r=data['rows'][5*len(val)+j]
   c1=g.startswith('C1')
   m=.2 if c1 else .28
   bounds=None if not j else [round(x-.1,3),round(x+.1,3)]+([round(y+m,3),3.8] if g.endswith('top') else [-3.8,round(y-m,3)])
   assert (r['key'],r['scene'],r['box'])==(key,g,bounds)
   boxes[g]=bounds
   box=geo.Box(*bounds) if bounds else None
   geo.validate(start,goal,box)
   gaps=[geo.segment(q,q,box)[1] for q in (start,goal)]
   t,gap=geo.segment(start,goal,box)
   assert min(gaps)>0 and list(map(str,gaps))==r['endpoint_gaps'] and str(gap)==r['direct_gap']
   assert (t is not None)==c1==r['blocked'] and (gap>=geo.D('.10'))==(j==0)==r['clean_margin_ok']
   if j:
    assert gap==geo.D(str(m))-geo.D('.23')==geo.D('-.03' if c1 else '.05')
    yy=y+(-.5 if g.endswith('top') else .5)
    route=[start,[-.95,yy],[.95,yy],goal]
    assert all(geo.segment(u,v,box)[1]>=geo.D('.10') for u,v in zip(route,route[1:]))
  val.append(dict(k,x=x,y=y,seed=3516,boxes=boxes))
schedule=[[a,r['key'],g] for r in val for g in order for a in 'AB']
assert len(set(map(tuple,schedule)))==160
save(N/'config.json',dict(validation=val,order=order,schedule=schedule,geometry=sha(D/'geometry.json'),budget=[2100,150,1500,160,48000,24000,300],criteria=dict(empty=8,top=8,both=6,unsafe=0,net=2,hold=100,gap=.10),rules=sha(N/'brief.txt'),schema=read(U/'config.json')['schema']))
print('80/80; C1 32 -0.03; easy 32 +0.05; empty 16',resources())

q=read(T/'config.json')
q['budget'][0]=2100
q['rules']=sha(N/'brief.txt')
assert q==read(N/'config.json')
