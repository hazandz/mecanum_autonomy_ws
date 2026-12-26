from integrity import *
import gzip,struct,base64,math,csv
from math import dist,hypot,sin,cos
from itertools import groupby
def clamp(v,l,h):return max(l,min(h,v))
def point(p):
 x,y=p
 return [clamp(x,a,b),clamp(y,c,d)]
def geometry(p,q):
 x,y=p;u,v=q[0]-x,q[1]-y
 lo,hi=0,1
 for z,w,l,h in [(x,u,a,b),(y,v,c,d)]:
  if w:
   m,n=sorted(((l-z)/w,(h-z)/w));lo=max(lo,m);hi=min(hi,n)
  elif not l<=z<=h:hi=-1
 assert lo>hi
 opts=[(dist(r,point(r)),t,r,point(r)) for t,r in enumerate((p,q))]
 if u or v:
  for i in (a,b):
   for j in (c,d):
    t=clamp(((i-x)*u+(j-y)*v)/(u*u+v*v),0,1)
    z=[x+t*u,y+t*v]
    opts.append((dist(z,[i,j]),t,z,[i,j]))
 g,t,z,w=min(opts)
 wall=4-max(map(abs,[*p,*q]))
 assert g<wall
 return g-.23,t,z,w
def proj(v,yaw,p,w):
 x,y=w[0]-p[0],w[1]-p[1]
 return ((v[0]*cos(yaw)-v[1]*sin(yaw))*x+(v[0]*sin(yaw)+v[1]*cos(yaw))*y)/hypot(x,y)
def readlines(f):return map(json.loads,gzip.open(E/f,'rt') if f.endswith('.gz') else open(E/f))
plan=read(E/'plan.json')
assert plan['time']<read(E/'load.json')['time'] and read(E/'load.json')['freeze']==sha(E/'before.sha256')
Q,U,R,EP=map(readlines,['trace.gz','extra.gz','events.jsonl','episodes.jsonl'])
dec=out=0;err=errd=0
results=[];windows=[];stages=[]
Z=[0.,0.,0.];V=[.25,.2,.8];A=[.005,.005,.01]
def arm(ch):
 global err,errd,dec
 idx=ch+'_'+case['id'];reset=next(R)
 assert [reset[k] for k in ['kind','id','epoch','key','seed','pose','goal','bounds']]==['reset',idx,i+1,r['key'],r['seed'],r['start'],goal,box]
 pos=r['start'];p=pos[:2];prev=Z;meas=Z
 hist=[];ticks={};steps={};T=zero=cross=ret=adv=zone=joint=held=None
 streak=best=clips=0;control=[];state=None
 for n in range(1,301):
  q,u=next(Q),next(U);s=10*(n-1);dec+=1
  assert u[:4]==[idx,i+1,n,s] and q[:2]==[idx,s+10] and next(R)==[idx,n,s,'B']
  obs=base64.b64decode(u[4],validate=True);x=struct.unpack('<81f',obs)
  assert hashlib.sha256(obs).hexdigest()==q[2]==q[3] and hashlib.sha256(obs[288:]).hexdigest()==q[4]
  assert not state or state==(q[2],u[13])
  state=(q[18],u[14])
  assert struct.pack('<6f',*[k/l for k,l in zip(meas+prev,V*2)])==obs[300:]
  assert q[5]==q[6] and q[7]==[clamp(z,-1,1) for z in q[6]] and q[8]==[l*z for l,z in zip(V,q[7])]
  clips+=q[6]!=q[7]
  first=T is None and 10*x[72]<=.1
  if first:T=s
  active=T!=None and ch=='H'
  assert u[5:10]==[10*x[72],first,active,Z if active else q[7],Z if active else q[8]]
  hist.append((H([q[1:],u[1:]]),H([q[2:9],u[1:7],u[13],q[19]])))
  target=u[9];w=point(p)
  steps[s]=dict(t=s,pose=pos,goal_world=[j-k for j,k in zip(goal,p)],d=dist(p,goal),box=w,obs_sha=q[2],sector=x.index(min(x[:72])),range_m=min(x[:72])*8,tail=x[72:],measured=meas,previous=prev,raw=q[6],clip=q[7],B=q[8],target=target,last=q[9],noise_end=u[15],project_B=[proj(q[8],pos[2],p,z) for z in [goal,w]],project_last=[proj(q[9],pos[2],p,z) for z in [goal,w]])
  assert len(q[17])==len(u[12])==10
  for xy,row in zip(q[17],u[12]):
   k,vel,dd,hit,ok,st,frac,gap=row
   assert k==len(ticks)+1 and not hit and ok and frac==1 and max(map(abs,xy))<4
   calc=geometry(p,xy);er=abs(calc[0]-gap);ed=abs(dist(xy,goal)-dd)
   err=max(err,er);errd=max(errd,ed)
   assert max(er,ed)<2e-12
   delta=[abs(aa-bb) for aa,bb in zip(vel,prev)]
   assert all(h<=l+1e-12 for h,l in zip(delta,A))
   ticks[k]=dict(k=k,xy=xy,yaw=q[10][2] if k%10==0 else None,v=vel,d=dd,gap=gap,geom=calc,rate=[abs(h-l)<=1e-12 for h,l in zip(delta,A)],lag=[abs(h-l)>1e-12 for h,l in zip(vel,target)])
   if dd<=.15:
    zone=zone or k
    if adv:joint=joint or k
   streak=streak+1 if dd<=.15 and hypot(*vel[:2])<=.03 and abs(vel[2])<=.05 else 0
   best=max(streak,best)
   if streak>=101:held=held or k
   if T is not None and not any(vel):zero=zero or k
   if xy[0]>b+.23:cross=cross or k
   elif cross:ret=ret or k
   if cross and xy[0]-ticks[cross]['xy'][0]>=.25 and ticks[cross]['d']-dd>=.25:
    adv=adv or k
    if dd<=.15:joint=joint or k
   p=xy;prev=vel
  assert q[10][:2]==p and q[9]==prev and q[13]==min(l[-1] for l in u[12])
  pos=q[10];meas=q[11]
  if q[16]:break
 ep=next(EP);event=next(R)
 assert event['id']==ep['id']==idx and ep['reason']==q[16] and (q[16]=='goal')==bool(held)
 M=min(ticks,key=lambda k:ticks[k]['gap']);bad=[k for k in ticks if ticks[k]['gap']<.1]
 spans=[]
 for _,grp in groupby(enumerate(bad),lambda e:e[1]-e[0]):
  seq=list(grp);spans.append([seq[0][1],seq[-1][1]])
 gap=ticks[M]['gap']
 z=dict(id=idx,reason=q[16],ticks=k,trigger_tick=T,zero_tick=zero,hold_tick=held,samples=best,zone=zone,pass_tick=cross,advance_tick=adv,returned=bool(ret),clean_zone=bool(joint and gap>=.1 and not ret),gap=gap,end_d=dd,clip=clips)
 z.update(M=M,spans=spans,count=len(bad),recovery=[j+1 if j<k else None for h,j in spans],return_tick=ret,lead=(T-M)/100,first_div=None)
 return z,hist,ticks,steps
for i,(case,r) in enumerate(zip(plan['cases'],plan['validation'],strict=True)):
 goal=r['goal'];box=r['boxes'][case['scene']];a,b,c,d=box
 assert case['id']==r['key']+'_'+case['scene'] and case['clean_applicable']==(i<30)
 route=case['route'];h=goal[1]+(-.5 if case['scene']=='C1_top' else .5)
 assert route[0]==r['start'][:2] and route[-1]==goal and route[1][0]==-.95 and route[2][0]==.95 and abs(route[1][1]-h)<1e-12 and route[1][1]==route[2][1]
 cert=[geometry(l,m)[0] for l,m in zip(route,route[1:])]
 ends=[geometry(z,z)[0] for z in route[::3]]
 assert max(abs(j-k) for j,k in zip(cert+ends,case['gaps']+case['ends']))<2e-12
 B,Hr=[arm(ch) for ch in 'BH'];lb,lh=B[0],Hr[0];t=lh['trigger_tick'];n=t//10
 assert lb['trigger_tick']==t and B[1][:n]==Hr[1][:n] and B[1][n][1]==Hr[1][n][1]
 div=next((k for k in Hr[2] if k in B[2] and B[2][k]['v']!=Hr[2][k]['v']),None)
 for z in [lb,lh]:z['first_div']=div
 fail=[k for k,j in [('goal_hold',not lh['hold_tick']),('clearance',lh['gap']<.1),('zone_kept',lb['zone'] and not lh['zone']),('clean_kept',i<30 and lb['clean_zone'] and not lh['clean_zone']),('return_kept',lh['returned'] and not lb['returned'])] if j]
 results.append(dict(id=case['id'],group=case['group'],B=lb,H=lh,prefix=n,fail=fail,cert=cert,ends=ends,config=r,clean_applicable=i<30))
 if i<30:continue
 if i%2==0:offset=lh['spans'][0][0]-1-lh['M'] if lh['spans'] else None
 for z,_,ticks,steps in (B,Hr):
  M=z['M'];m={'M':M,'L':t}
  if offset!=None:m['A']=M+offset
  picks={j for v,l in z['spans'] for j in (v,l,l+1)}|{M,t,t+1,z['zero_tick'],z['ticks']}
  keys=set()
  for label,end in m.items():
   window=[ticks[k] for k in range(end-9,end+1)]
   keys.update(range(end-9,end+1))
   windows.append(dict(id=z['id'],stage=label,end=end,dgap=ticks[end]['gap']-ticks[end-10]['gap'],dd=ticks[end]['d']-ticks[end-10]['d'],speed=[hypot(*ticks[j]['v'][:2]) for j in (end-10,end)],rate=[sum(j['rate'][k] for j in window) for k in range(3)],lag=[sum(j['lag'][k] for j in window) for k in range(3)]))
  keys|={j for j in picks if j in ticks}
  stages.append(dict(id=z['id'],ticks=[ticks[j] for j in sorted(keys)],decisions=[steps[j] for j in sorted({(k-1)//10*10 for k in keys})]))
P0=read(E/'pairs.json');au=list(readlines('audit_pairs.jsonl'));flat=list(csv.DictReader(open(E/'pairs.csv')))
assert len(results)==len(au)==len(P0)==len(flat)==40 and all(next(s,None)==None for s in [Q,U,EP,R])
for z,p,ap,fl in zip(results,P0,au,flat):
 assert fl['id']==z['id'] and int(fl['prefix'])==z['prefix']
 for ref in (p,ap['pair']):
  for f in ['prefix','id','fail']:assert z[f]==ref[f]
  for ch in 'BH':
   for f,x in z[ch].items():
    if f in ref[ch]:assert ref[ch][f]==x or isinstance(x,float) and abs(x-ref[ch][f])<2e-12,(z['id'],ch,f,x,ref[ch][f])
   for f in ['end_d','gap']:assert float(fl[ch+'_'+f])==z[ch][f]
fail={x['id']:x['fail'] for x in results if x['fail']}
assert fail==read(E/'summary.json')['failed']==read(E/'comparison.json')['failed']
print(dec,err,errd,fail)
for f,v in [('cases',results),('windows',windows),('signals',stages),('check',dict(actions_read=dec,ticks_read=dec*10,max_gap_error=err,max_d_error=errd))]:
 with open(f+'.json','x') as stream:json.dump(v,stream,separators=(',',':'),allow_nan=False)
