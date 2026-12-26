from pins import *
import math,numpy as np
sys.path.insert(0,str(T))
import geometry as geo
def stream(k,seed):
 return hashlib.sha256(b''.join(np.random.default_rng([t,*k.encode(),seed]).normal(0,[.002,.002,.005]).astype('<f8').tobytes() for t in range(10,3001,10))).hexdigest()
def build():
 refs=read(S/'config.json')['validation']
 sets=read(K/'plan.json')['validation']+refs[10:12]
 rows=[];cases=[]
 for group in ('G1','G2','G3','G4'):
  for i,r in enumerate(sets if group=='G2' else refs[:10]):
   s=(-1)**i
   g='C1_top' if s==1 else 'C1_bottom'
   a,b,box,x,k,seed=r['start'],r['goal'],r['boxes'][g],r['x'],r['key'],r['seed']
   if group in ('G1','G4'):
    v=s if group=='G1' else -s
    a=[-.95,v*(51+3*i)/1000,math.radians(v*(6+i))]
    b=[.95,-v*(11+2*i)/1000]
   if group in ('G2','G4'):
    x=((160+15*i)*(-1 if i%4<2 else 1) if group=='G2' else 580+2*i)/1000
    edge=round(b[1]+s*(216+2*i)/1000,3)
    box=[round(x-.1,3),round(x+.1,3)]+(box[2:] if group=='G2' else ([edge,3.8] if s>0 else [-3.8,edge]))
   if group in ('G3','G4'):
    k=f'v41_{group}_{i:02d}'
    seed=int(hashlib.sha256(f'PPO-C2-41/noise/{J}/{k}'.encode()).hexdigest()[:8],16)
   p=geo.Box(*box)
   geo.validate(a,b,p)
   h=round(b[1]-.5*s,3)
   route=[a[:2],[-.95,h],[.95,h],b]
   gaps=[float(geo.segment(u,v,p)[1]) for u,v in zip(route,route[1:])]
   ends=[float(geo.segment(u,u,p)[1]) for u in (a,b)]
   assert min(gaps+ends)>=.10
   z=stream(k,seed);old=stream(r['key'],r['seed'])
   assert (z==old)==(group in ('G1','G2'))
   shape=[a,b,box,4,.23]
   rows.append(dict(key=k,x=x,start=a,goal=b,boxes={g:box},noise=['tick',*k.encode(),seed],seed=seed))
   cases.append(dict(id=k+'_'+g,key=k,scene=g,group=group,ref=r['key'],stream=z,reference_stream=old,geo=H(shape),signature=H([shape,z]),direct=float(geo.segment(a,b,p)[1]),ends=ends,route=route,gaps=gaps,clean_applicable=group!='G4'))
 assert len(set(c['signature'] for c in cases))==len(set(c['key'] for c in cases))==len(cases)==40
 return dict(job=J,validation=rows,cases=cases,order=['empty','C1_top','C1_bottom'],schedule=[[a,c['key'],c['scene']] for c in cases for a in 'BH'],candidate=sha(C/'candidate.py'),checkpoint=read(G/'preflight.json')['h'],pins=sha(F/'before.json'),protocol=sha(W/'protocol.md'),time=time.time_ns(),elapsed=sec())
if __name__=='__main__':
 plan=build()
 save(F/'plan.json',plan)
 for j in range(0,40,10):
  q=plan['cases'][j:j+10]
  print(q[0]['group'],min(min(c['gaps']) for c in q),min(c['direct'] for c in q),max(c['direct'] for c in q))
