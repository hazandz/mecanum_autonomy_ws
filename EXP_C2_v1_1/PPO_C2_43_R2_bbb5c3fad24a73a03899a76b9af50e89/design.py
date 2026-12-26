import sys,os
sys.path.insert(0,os.path.dirname(__file__))
from pins import *
sys.path.insert(0,str(T))
import geometry as geo,numpy as np
from copy import deepcopy
from decimal import Decimal as Dec
src=read(A/'plan.json')
anchors=[(v,c) for v,c in zip(src['validation'],src['cases'],strict=True) if c['id'] in ['v41_G4_00_C1_top','v41_G4_06_C1_top']]
assert len(anchors)==2
for v,c in anchors:
 k=v['key']
 assert v['noise']==['tick',*k.encode(),v['seed']]
 assert hashlib.sha256(b''.join(np.random.default_rng([t,*k.encode(),v['seed']]).normal(0,[.002,.002,.005]).astype('<f8').tobytes() for t in range(10,3001,10))).hexdigest()==c['stream']
def cert(v):
 a,b=v['start'],v['goal']
 g,=v['boxes']
 p=geo.Box(*v['boxes'][g])
 geo.validate(a,b,p)
 y=round(b[1]+(.5 if g=='C1_bottom' else -.5),3)
 route=[a[:2],[a[0],y],[b[0],y],b]
 gaps=[float(geo.segment(u,w,p)[1]) for u,w in zip(route,route[1:])]
 ends=[float(geo.segment(u,u,p)[1]) for u in (a,b)]
 if min(gaps+ends)<.10:raise ValueError('khe dưới 0,10 m')
 return dict(route=route,gaps=gaps,ends=ends,direct=float(geo.segment(a,b,p)[1]))
def translate(v,x):
 z=deepcopy(v)
 z['boxes']['C1_top'][:2]=[round(x-.1,3),round(x+.1,3)]
 z['x']=x
 return z
choices=[]
for x in sorted({r['x'] for r,c in zip(src['validation'],src['cases']) if c['group']=='G2'}):
 delta=[int((Dec(str(x))-Dec(str(r['x'])))*1000) for r,_ in anchors]
 checks=[];reject=[]
 for r,_ in anchors:
  try:
   if not x<r['x']<r['goal'][0]:raise ValueError('sai hướng')
   checks.append(cert(translate(r,x)))
  except ValueError as e:reject.append([r['key'],str(e)])
 choices.append(dict(x=x,delta_mm=delta,cost=sum(map(abs,delta)),checks=checks,reject=reject))
winner=min((q for q in choices if not q['reject']),key=lambda q:(q['cost'],q['x']),default=None)
if not winner:save(F/'no_x.json',choices);sys.exit(1)
rows=[];cases=[];schedule=[];pairs=[]
for base,bc in anchors:
 for stream,sc in anchors:
  for f in ['ref','side','yaw','x']:
   r=deepcopy(base)
   for name in ['key','noise','seed']:r[name]=stream[name]
   prior=deepcopy(r)
   if f=='side':
    a,b,c,d=r['boxes'].pop('C1_top')
    r['boxes']['C1_bottom']=[a,b,-d,-c]
   if f=='yaw':r['start'][2]*=-1
   if f=='x':r=translate(r,winner['x'])
   g,=r['boxes']
   flat=lambda z:[*z['start'],*z['goal'],z['x'],*next(iter(z['boxes'].values())),z['noise'],z['seed'],z['key']]
   diff=[i for i,(a,b) in enumerate(zip(flat(r),flat(prior))) if a!=b]
   assert diff==dict(ref=[],side=[8,9],yaw=[2],x=[5,6,7])[f]
   ident=base['key'][-2:]+'_'+r['key'][-2:]+'_'+f
   if f=='ref':ref=ident
   else:pairs.append([ref,ident,f])
   certificate=cert(r)
   if f=='ref':assert all(certificate[t]==bc[t] for t in certificate)
   cases.append(dict(id=ident,anchor=bc['id'],source=sc['id'],stream=sc['stream'],factor=f,scene=g,changed=diff,clean_applicable=r['goal'][0]-r['boxes'][g][1]-.23>=.25,**certificate))
   rows.append(r);schedule.append(['H',r['key'],g])
assert len(set(c['id'] for c in cases))==16 and len(pairs)==12
plan=dict(job=J,validation=rows,cases=cases,schedule=schedule,order=src['order'],candidate=src['candidate'],checkpoint=src['checkpoint'],choices=choices,winner=winner,pairs=pairs,pins=sha(F/'before.json'),source=sha(A/'plan.json'),time=time.time_ns(),elapsed=sec())
save(F/'plan.json',plan)
print([(c['x'],c['cost'],c['reject']) for c in choices],winner['x'],[(c['id'],min(c['gaps'])) for c in cases])
