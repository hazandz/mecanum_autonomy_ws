from meter import *
import base64,struct,gzip,math,numpy as np
u=P(os.environ["U"])
a=read(u/'plan.json')
p={**a,"job":os.environ['J'],"historical":sha(u/'plan.json'),"pins":sha(F/'before.json'),"time":time.time_ns(),"elapsed":sec()}
assert read(u/'audit_result.json')['decision']=='CONTROLLED_FACTOR_FINDINGS'
assert len(a['cases'])==len(a['validation'])==len(a['schedule'])==16
def rows(f):return map(json.loads,gzip.open(u/f,'rt') if f.endswith('.gz') else (u/f).open())
Q,Y,L,E=(rows(f) for f in ['trace.gz','extra.gz','last.jsonl','events.jsonl'])
hist=read(u/'conditions.json'); sig=[]
for i,(v,c,s) in enumerate(zip(a['validation'],a['cases'],a['schedule']),1):
 z=hist[c['id']]; k=v['key']; b=v['boxes'][c['scene']]
 assert s==['H',k,c['scene']] and min(b[1]-b[0],b[3]-b[2])>.19 and z['goal'] and z['samples']>=101
 assert c['id']=='%02d_%02d_%s'%(6*((i-1)//8),6*((i-1)//4%2),['ref','side','yaw','x'][(i-1)%4])
 noise=[np.random.default_rng([t,*k.encode(),v['seed']]).normal(0,[.002,.002,.005]) for t in range(10,3001,10)]
 assert hashlib.sha256(np.array(noise,dtype='<f8').tobytes()).hexdigest()==c['stream']
 reset=next(E);assert reset['pose']==v['start'] and reset['bounds']==b and reset['goal']==v['goal'] and reset['epoch']==i
 h=hashlib.sha256();act=False
 for n in range(1,z['steps']+1):
  q,y=next(Q),next(Y);x=base64.b64decode(y[4],validate=True)
  assert next(E)==[z['id'],n,(n-1)*10,'B'] and q[0]==y[0]==z['id']
  assert y[1:4]==[i,n,(n-1)*10] and y[15]==noise[n-1].tolist() and y[16] and len(y[12])==10
  assert hashlib.sha256(x).hexdigest()==q[2]==q[3] and len(x)==324
  if n>1:assert prev==[q[2],y[13]]
  prev=[q[18],y[14]]
  d=10*struct.unpack('<81f',x)[72]
  assert y[5]==d and y[6]==(not act and d<=.1)
  act=act or d<=.1
  assert y[7]==act and y[8]==([0.]*3 if act else q[7]) and y[9]==([0.]*3 if act else q[8])
  h.update(encode([q,y]).encode())
 assert next(E)['id']==z['id'] and hashlib.sha256(base64.b64decode(next(L)[1])).hexdigest()==q[18]
 sig.append([z['id'],z['steps'],c['stream'],h.hexdigest()])
assert all(next(it,None)==None for it in (Q,Y,L,E)) and sum(r[1] for r in sig)==2230
assert sum(z['gap']>=.1 for z in hist.values())==8
save(F/'signatures.json',sig)
save(F/'plan.json',p)
print(len(sig),measure())
