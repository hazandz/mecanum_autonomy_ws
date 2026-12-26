from pins import *
import inventory as inv,math,itertools
allowed.update(raw(F/'inputs.json'))
lock=raw(F/'lock.json')
assert lock['protocol']==digest(W/'protocol.md') and raw(F/'forensic.json')['go']
hist,data=inv.collect()
save('inventory.json',hist)
sys.path.insert(0,str(T))
from geometry import Box,validate
cfg=read(A/'plan.json')
plan=dict(job=J,lock=digest(F/'lock.json'),inventory=digest(F/'inventory.json'),candidate=digest(C),checkpoint=B,order=read(D/'plan.json')['order'],validation=[],cases=[],schedule=[])
for j,v in enumerate(cfg['validation']):
 m,i=divmod(j,10);s=1-2*(i%2);g,=v['boxes'];box=v['boxes'][g]
 h=hashlib.sha256(f'PPO-C2-46/factors/{J}/{j}'.encode()).digest()
 if m in [0,3]:
  sign=s if not m else -s
  v['start']=[-.95,sign*(60+5*i+h[0]%5)/1000,math.radians(sign*(7+i+h[2]/256))]
  v['goal']=[.95,-sign*(15+3*i+h[1]%3)/1000]
 if m in [1,3]:
  x=(135+19*i+h[3]%17)*(-1 if i%4<2 else 1) if m==1 else 550+3*i+h[3]%3
  box[:2]=[(x-100)/1000,(x+100)/1000];v['x']=x/1000
  if m==3:box[2+i%2]=round(v['goal'][1]+s*(225+2*i+h[4]%5)/1000,3)
 ident=f'G{m+1}_{i:02}'
 if m>=2:
  v['key']=k='v46_'+ident
  v['seed']=int(sha(f'PPO-C2-46/noise/{J}/{k}'.encode())[:8],16)
  v['noise']=['tick',*k.encode(),v['seed']]
 a,b=v['start'],v['goal'];validate(a,b,Box(*box))
 y=round(b[1]-s*.5,3);route=[a[:2],[a[0],y],[b[0],y],b]
 gaps=[inv.gap(l,r,box) for l,r in [*itertools.pairwise(route),(a,a),(b,b)]]
 assert min(gaps)>=.1
 k=v['key'];stream=inv.stream(k,v['seed']);geom=[a,b,box,4,.23]
 c=dict(id=ident,scene=g,group=ident[:2],ref=cfg['cases'][j]['id'],stream=stream,signature=inv.H([geom,stream]),route=route,gaps=gaps,clean_applicable=b[0]-box[1]-.23>=.25,overlap=inv.novelty(v,data))
 plan['cases'].append(c);plan['validation'].append(v);plan['schedule'].append(['H',k,g])
assert len(set(z['signature'] for z in plan['cases']))==40
save('plan.json',dict(**plan,time=time.time_ns()))
print(hist['unique'],min(min(z['gaps']) for z in plan['cases']))
for m in range(4):print([sum(c['overlap'][key] for c in plan['cases'][10*m:10*m+10]) for key in ['start','goal','box','geometry','noise','full']])
