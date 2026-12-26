"""Kiểm toán độc lập trên bản ghi C44 và mốc C43-R2. Dùng lại các hàm số học từ C40-R2."""
import sys,os,ast
sys.path.insert(0,os.path.dirname(__file__))
from history import *
def write(name,z):
 with (F/name).open('xb') as out:out.write(enc(z)+b'\n')
def check_reward(x,c):
 beam=max(0.,min(x[:72])*8-.23)
 need(abs(c+.2*max(0.,(.30-beam)/.30))<2e-7)
def propagate(a,w,v,dt):
 x,y,r=a
 dx,dy,dz=[(i+j)*.5 for i,j in zip(w,v)]
 u=r+.5*dz*dt
 return [x+dt*(dx*math.cos(u)-dy*math.sin(u)),y+dt*(dy*math.cos(u)+dx*math.sin(u)),r+dz*dt]
V=(.25,.20,.80)
def clipped(x,u):return max(-u,min(u,x))
def terminal(hit,held,oob,stuck,t):
 if hit:return 'collision'
 if held:return 'goal'
 if oob:return 'OOB'
 if stuck:return 'stuck'
 if t>=12000:return 'horizon'
def result(reason,n):
 if reason:return reason
 if n==300:return 'cutoff'
def sample_ok(distance,w,hit,healthy):
 x,y,z=map(lambda x:D(str(x)),w)
 return healthy and not hit and distance<=.15 and x*x+y*y<=D('.0009') and abs(z)<=D('.05')
def count_good(prev,t,run,ok):
 need(t==prev+1,'tick',prev,t)
 return run+1 if ok else 0
def stuck(hist):
 if len(hist)<101:return False
 a=hist[-101:]
 need(all(v[0]-u[0]==10 for u,v in itertools.pairwise(a)))
 diff=D(str(a[0][2]))-D(str(a[-1][2]))
 if diff>=D('.1'):return False
 for i,(_,p,_) in enumerate(a):
  for _,q,_ in a[:i]:
   d2=(p[0]-q[0])**2+(p[1]-q[1])**2
   if abs(d2-.01)<1e-14:
    d2=sum((D(str(x))-D(str(y)))**2 for x,y in zip(p,q))
    if d2>=D('.01'):return False
   elif d2>.01:return False
 return True
def observation(s):
 raw=base64.b64decode(s,validate=True)
 need(len(raw)==324 and base64.b64encode(raw).decode()==s)
 x=struct.unpack('<81f',raw)
 need(all(-1<=z<=1 for z in x) and min(x[:73])>=0)
 return raw,x
def tail(est,goal,m,w):
 a,b,yaw=est;dx,dy=goal[0]-a,goal[1]-b
 d=math.hypot(dx,dy);c,s=math.cos(yaw),math.sin(yaw)
 ref=[min(1.,d/10),(dy*c-dx*s)/d,(dx*c+dy*s)/d] if d else [0.,0.,1.]
 return struct.pack('<9f',*ref,*[z/u for arr in (m,w) for z,u in zip(arr,V,strict=True)])
def intervention(d,prior):return prior is None and d<=.1
def limit(prev,target):
 vals=[]
 for old,cmd,j in zip(prev,target,['.005','.005','.01'],strict=True):
  a,b,h=D(str(old)),D(str(cmd)),D(j)
  vals.append(float(max(a-h,min(a+h,b))))
 return vals
def paircheck(x,y):need(enc(x)==enc(y),'cặp')
def shape(q,u):
 need(isinstance(q,list) and len(q)==21 and isinstance(u,list) and len(u)==17,'trace')
 need(1<=q[14]<=10 and len(q[17])==len(u[12])==q[14] and u[16] is True,'mẫu')
 for v in (q[5],q[6],q[7],q[8],q[9],q[10],q[11],q[19],u[8],u[9],u[10],u[11],u[15]):need(len(v)==3 and all(map(math.isfinite,v)))
 need(len(q[12])==5 and all(map(math.isfinite,q[12])))
def arm_score(arm,idx,v,g,case,Q,U,E,noise_map,std,last):
 k=v['key'];box=v['boxes'][g];goal=v['goal']
 name=arm+'_'+case['id']
 reset=take(E);zero=[0.,0.,0.]
 need(reset==dict(kind='reset',id=name,group=g,epoch=idx,seed=v['seed'],key=k,pose=v['start'],goal=goal,bounds=box,scan=reset['scan'],zero=zero,swap=False),name)
 loc=est=reset['pose'];xy=loc[:2];m=w=reset['zero'];history=[(0,xy,math.dist(xy,goal))]
 points=[];angles=[];yaws=[loc[2]];gaps=[];pre=[];post=[];state=None;obs=None
 trigger=start=where=obs_d=threshold=zero_tick=stop_d=stop_m=good=held=zone=cross=advance=joint=approach=entry=None
 count=best=side=slow=clips=rises=0
 path=turn=post_path=post_yaw=reward=0.
 returned=unsafe=False;t=0;dmin=history[0][2];prev_d=dmin
 heads=[];bodies=[];noise_rows=[];diag=[];prior_bad=None
 def diagnostic(t,d,w,hit):
  nonlocal prior_bad
  flags=[label for label,fail in zip(['xa','nhanh','quay','contact','lỗi'],[d>.15,not sample_ok(0,[*w[:2],0],False,True),abs(w[2])>.05,hit,False]) if fail]
  if flags!=prior_bad:diag.append([t,flags]);prior_bad=flags
 diagnostic(0,dmin,w,False)
 geom_error=dist_error=0.;near=0;zeros=0
 for n in range(1,301):
  q,u=take(Q),take(U);shape(q,u)
  need(q[0]==u[0]==name and u[1:4]==[idx,n,t] and q[1]==10*n and take(E)==[name,n,t,'B'],name,n)
  raw,x=observation(u[4])
  need(sha(raw)==q[2]==q[3] and sha(raw[288:])==q[4] and raw[288:]==tail(est,goal,m,w),name,n,'obs')
  need(all(re.fullmatch('[0-9a-f]{64}',h) for h in [q[18],u[13],u[14]]))
  if n>1:check_reward(x,penalty)
  penalty=q[12][2]
  if n==1:need(sha(raw[:288])==reset['scan'])
  else:need(state==u[13] and obs==q[2],name,n,'chuỗi')
  state=u[14];obs=q[18]
  need(q[19]==std and q[5]==q[6] and list(struct.unpack('<3f',struct.pack('<3f',*q[6])))==q[6])
  a=[clipped(z,1.) for z in q[6]]
  need(a==q[7] and q[8]==[z*l for z,l in zip(a,V)])
  clips+=int(a!=q[6])
  distance=10.*x[72]
  first=intervention(distance,trigger)
  if first:trigger=n;start=t;where=loc;obs_d=distance;threshold=q[2]
  active=arm=='H' and trigger is not None
  need(distance==u[5] and u[6] is first and u[7] is active and u[9]==[v*b for v,b in zip(u[8],V)],name,n,'chốt')
  if active:need(struct.pack('<3f',*u[8])==bytes(12))
  if trigger and distance>.10:rises+=1
  heads.append(H([u[13],u[4],u[1:4],q[2:9],q[19],distance,first]))
  bodies.append(H([q[1:],u[1:]]))
  prev_w=w;yaw=loc[2];hit=False
  for j,(row,p) in enumerate(zip(u[12],q[17],strict=True)):
   tick,cmd,d,hit,ok,st,frac,clear=row
   need(len(p)==2 and ok is True and type(hit)==bool and (not hit or j+1==q[14]) and 0<=frac<=1 and (hit or frac==1))
   need(limit(w,u[9])==cmd,name,n,tick,'limiter')
   if not hit:need(math.dist(propagate([*xy,yaw],w,cmd,.01)[:2],p)<2e-12,name,tick)
   computed=gap(xy,p,box);dd=math.dist(p,goal)
   geom_error=max(geom_error,abs(computed-clear));dist_error=max(dist_error,abs(dd-d))
   need(abs(computed-clear)<2e-12 and abs(dd-d)<2e-12 and (clear==0 if hit else clear>0),name,n,tick,'hình học')
   near+=int(abs(dd-.15)<2e-12 or abs(clear-.10)<2e-12)
   count=count_good(t,tick,count,sample_ok(d,cmd,hit,ok));t=tick
   need(st==(t-count+1 if count else None),name,t,'giữ')
   diagnostic(t,d,cmd,hit)
   best=max(best,count)
   if count>=101 and held is None:held=t
   length=math.dist(xy,p);path+=length
   yaw+=float((D(str(w[2]))+D(str(cmd[2])))/2)*.01*frac
   angles.append(yaw);points.append(p);gaps.append(clear)
   if trigger is None:pre.append(clear)
   else:
    post.append(clear);post_path+=length;post_yaw+=.005*abs(w[2]+cmd[2])*frac
    if count and good is None:good=t
    if not any(cmd):
     zeros+=1
     if zero_tick is None:zero_tick=t;stop_d=d;stop_m=post_path
    elif zero_tick and active:need(False,'rời zero')
   xy=p;w=cmd;dmin=min(dmin,d)
   if not side and p[0]>v['x']:side=(p[1]>goal[1])-(p[1]<goal[1])
   if approach is None and p[0]-v['x']>=-.50:approach=t
   if entry is None and p[0]-v['x']>=-.33:entry=t
   unsafe|=hit or max(map(abs,p))>=4
   if zone is None and d<=.15:zone=t
   if box:
    rear=box[1]+.23
    if cross is None and p[0]>rear:cross=(t,p[0],d)
    if cross:
     returned|=p[0]<=rear
     if advance is None and p[0]-cross[1]>=.25 and cross[2]-d>=.25:advance=t
     if advance and d<=.15 and joint is None:joint=t
  need((hit or q[14]==10) and q[15]==frac and q[13]==min(gaps[-q[14]:]) and q[9]==w and q[10][:2]==xy and abs(q[10][2]-yaw)<2e-12)
  need(q[20]==max(0,best-1) and u[10]==(zero if hit else w))
  key=(k,q[1]);noise_rows.append(u[15])
  need(noise_map.setdefault(key,u[15])==u[15] and q[11]==[clipped(z+r,l) for z,r,l in zip(u[10],u[15],V)],name,n,'nhiễu')
  need(rand(k,v['seed'],q[1]).tolist()==u[15] and math.dist(propagate(est,m,q[11],.1),u[11])<2e-12,name,n,'PCG64')
  loc=q[10];est=u[11];m=q[11];turn+=abs(loc[2]-yaws[-1]);yaws.append(loc[2])
  history.append((q[1],xy,d))
  reason=terminal(hit,held is not None,max(map(abs,xy))>=4,stuck(history),q[1])
  need(reason==q[16],name,n,reason,q[16])
  slow=slow+1 if not hit and d>.15 and math.hypot(*w[:2])<=.03 and abs(w[2])<=.05 else 0
  reward+=math.fsum(q[12])
  need(abs(q[12][0]-clipped(2*(prev_d-d),1))<2e-12 and abs(q[12][1]+.01)<2e-12 and -.2<=q[12][2]<=0 and abs(q[12][3]+min(1.,.05*sum(((i-j)/l)**2 for i,j,l in zip(w,prev_w,V))))<2e-12 and q[12][4]=={'goal':15,'collision':-15,'stuck':-3}.get(reason,0))
  prev_d=d
  if result(reason,n):break
 last_id,last_obs=take(last)
 raw,x=observation(last_obs)
 need(last_id==name and sha(raw)==obs and raw[288:]==tail(est,goal,m,w))
 check_reward(x,penalty)
 end=take(E);need(end['kind']=='episode' and end['id']==name)
 seconds=(t-1+frac)*.01;pt=cross[0] if cross else None
 clean=bool(advance and min(gaps)>=.10 and not unsafe and not returned and reason not in ('collision','OOB'))
 rec=dict(id=name,group=g,verified=True,reason=result(reason,n),steps=n,side=side,clip=clips,path=path,hold=max(0,best-1),far_stop=slow>=11,spin=max(yaws)-min(yaws)>=2*math.pi,turn=turn,seconds=seconds,dmin=dmin,end_d=d,censored=reason in (None,'horizon'),gap=min(gaps),zone=zone,pass_tick=pt,advance_tick=advance,returned=returned,clean=clean,clean_zone=bool(clean and joint),goal=reason=='goal',approach=approach,entry=entry,shift=False,pose=loc,issued=w,measured=m,postpass=bool(pt and pt<t))
 for z in ['approach','pass_tick','advance_tick','zone']:
  i=rec[z]
  if i:rec[z+'_detail']=[i*.01,points[i-1][1]-goal[1],angles[i-1]]
 rec['after_zone_s']=seconds-zone*.01 if zone else None
 if pt and (zone or t)>pt:
  i=zone or t
  rec['return_s']=(i-pt)*.01
  rec['return_mps']=(math.dist(points[pt-1],goal)-math.dist(points[i-1],goal))/rec['return_s']
 rec.update(end_speed=math.hypot(*w[:2]),trigger=trigger,late=None if not trigger else reason!='goal' or n-trigger+1>14)
 episode=dict(rec,diag=diag)
 rec.update(ticks=t,samples=best,hold_tick=held,first_good=good,trigger_tick=start,trigger_xyz=where,true_m=math.dist(where[:2],goal) if where else None,obs_m=obs_d,obs_sha=threshold,zero_tick=zero_tick,stop_d=stop_d,stop_m=stop_m,zero_s=None if zero_tick is None else (zero_tick-start)/100,commit_s=None if start is None else seconds-start/100,post_path=post_path,post_yaw=post_yaw,pre_gap=min(pre,default=None),post_gap=min(post,default=None),rebound=rises,reward=reward)
 proof=dict(decisions=n,ticks=t,max_gap_error=geom_error,max_distance_error=dist_error,near=near,zero_ticks=zeros,heads=H(heads),complete=H(bodies),noise=H(noise_rows),last_state=state,last_observation=obs,reset=reset)
 return rec,proof,heads,bodies,episode,end


def compare(a,b,path='',out=None):
 if out is None:out=[]
 if isinstance(a,dict) and isinstance(b,dict):
  for k in sorted(set(a)|set(b)):
   if k not in a or k not in b:out.append([path+'/'+k,'thiếu trường'])
   else:compare(a[k],b[k],path+'/'+k,out)
 elif isinstance(a,list) and isinstance(b,list) and len(a)==len(b):
  for j,(x,y) in enumerate(zip(a,b)):compare(x,y,path+'/'+str(j),out)
 elif type(a)==float and type(b)==float and abs(a-b)<2e-12:pass
 elif a!=b:out.append([path,a,b])
 return out
A=P(os.environ['A'])
def certificate(v,record):
 a=v['start'];b=v['goal'];g,=v['boxes'];box=v['boxes'][g]
 l,r,c,d=box
 need(-4<=l<r<=4 and -4<=c<d<=4 and max(map(abs,a[:2]+b))<3.77)
 y=round(b[1]+(.5 if c<0 else -.5),3)
 path=[a[:2],[a[0],y],[b[0],y],b]
 need(path==record['route'])
 def clear(u,w):
  dx=max(0,l-max(u[0],w[0]),min(u[0],w[0])-r)
  dy=max(0,c-max(u[1],w[1]),min(u[1],w[1])-d)
  return min(3.77-max(map(abs,u[:2]+w[:2])),math.hypot(dx,dy)-.23)
 gs=[clear(i,j) for i,j in itertools.pairwise(path)]
 es=[clear(i,i) for i in [a,b]]
 need(min(gs+es)>=.1 and not compare(gs,record['gaps']) and not compare(es,record['ends']))
 need(abs(gap(a,b,box)-record['direct'])<2e-12)
 if record['direct']<=0:
  via=((c-4)/2 if c>0 else (d+4)/2)
  need(all(clear(i,j)>0 for i,j in itertools.pairwise([a[:2],[a[0],via],[b[0],via],b])))
def design(plan):
 import copy
 old=read(A/'plan.json')
 need(plan['source']==digest(A/'plan.json') and plan['job']==J and plan['pins']==digest(F/'before.json'))
 src={i:old['validation'][30+i] for i in (0,6)}
 cases={i:old['cases'][30+i] for i in src}
 fails=sorted((v['gap'],v['id']) for v in reader(A/'episodes.jsonl') if v['id'].startswith('H_v41_G4_') and v['gap']<.1 and v['group']=='C1_top')
 need(len(fails)==5 and [fails[i][1] for i in [0,-1]]==['H_'+cases[i]['id'] for i in src])
 for i,v in src.items():
  k='v41_G4_%02d'%i
  seed=int(sha(('PPO-C2-41/noise/'+old['job']+'/'+k).encode())[:8],16)
  need(k==v['key'] and seed==v['seed'] and v['noise']==['tick',*k.encode(),seed] and stream(k,seed)==cases[i]['stream'])
 xs=sorted({v['x'] for c,v in zip(old['cases'],old['validation']) if c['group']=='G2'})
 need(xs==[q['x'] for q in plan['choices']] and len(xs)==10)
 costs=[]
 for x,q in zip(xs,plan['choices']):
  mm=round(1000*x)
  diffs=[]
  for v,test in zip(src.values(),q['checks'],strict=True):
   need(x<v['x']<v['goal'][0] and abs(x-v['goal'][0])>abs(v['x']-v['goal'][0]))
   diffs.append(mm-round(1000*v['x']))
   w=copy.deepcopy(v);w['boxes']['C1_top'][:2]=[(mm-100)/1000,(mm+100)/1000]
   certificate(w,test)
  need(q['delta_mm']==diffs and q['cost']==-sum(diffs) and q['reject']==[])
  costs.append((q['cost'],x))
 cost,x=min(costs)
 need(plan['winner']==plan['choices'][costs.index((cost,x))])
 pairs=[]
 need(len(plan['cases'])==len(plan['validation'])==len(plan['schedule'])==16)
 for j,(i,s,f) in enumerate(itertools.product(src,src,['ref','side','yaw','x'])):
  name='%02d_%02d_%s'%(i,s,f)
  v=copy.deepcopy(src[i]);c=plan['cases'][j]
  for k in ['key','seed','noise']:v[k]=src[s][k]
  if f=='side':
   l,r,b,t=v['boxes'].pop('C1_top')
   v['boxes']={'C1_bottom':[l,r,-t,-b]}
  elif f=='yaw':v['start'][2]=-src[i]['start'][2]
  elif f=='x':
   v['x']=x
   v['boxes']['C1_top'][:2]=[float(D(str(x))+D(t)) for t in ['-.1','.1']]
  if f!='ref':pairs.append([name.rsplit('_',1)[0]+'_ref',name,f])
  g,=v['boxes']
  need(v==plan['validation'][j] and plan['schedule'][j]==['H',v['key'],g])
  need([c[k] for k in ['anchor','source','stream','scene','factor','id','clean_applicable']]==[cases[i]['id'],cases[s]['id'],cases[s]['stream'],g,f,name,f=='x'])
  need(c['changed']=={'ref':[],'side':[8,9],'yaw':[2],'x':[5,6,7]}[f])
  certificate(v,c)
 need(plan['pairs']==pairs)
 return costs
def more(rec,v,g,Q,U):
 box=v['boxes'][g];l,r,b,t=box
 phases={};bad=[];pre=0;pose=v['start'];a=pose[:2]
 for q,u in zip(Q,U,strict=True):
  for p,row in zip(q[17],u[12],strict=True):
   k=row[0];clear=row[-1]
   before=rec['trigger_tick'] is None or k<=rec['trigger_tick']
   key='pre' if before else 'post'
   if clear<.1:bad.append(k);pre+=int(before)
   if key not in phases or phases[key]['gap']>clear:
    phases[key]=dict(gap=clear,tick=k,decision=u[2],issued=row[1],B=q[8],seg=[a,p],origin=pose,end=q[9])
   a=p
  pose=q[10]
 def closest(p):return [min(r,max(l,p[0])),min(t,max(b,p[1]))]
 for m in phases.values():
  a,p=m.pop('seg');o=m.pop('origin');w=m.pop('end')
  dx,dy=p[0]-a[0],p[1]-a[1]
  seq=[a,p]
  if dx or dy:
   for x,y in itertools.product([l,r],[b,t]):
    z=((x-a[0])*dx+(y-a[1])*dy)/(dx*dx+dy*dy)
    if 0<z<1:seq.append([a[0]+z*dx,a[1]+z*dy])
  z=min(seq,key=lambda u:math.dist(u,closest(u)))
  x,y=closest(z)
  need(abs(math.dist(z,[x,y])-.23-m['gap'])<2e-12)
  h=closest(o);alpha=math.atan2(h[1]-o[1],h[0]-o[0])-o[2]
  def proj(u):return u[0]*math.cos(alpha)+u[1]*math.sin(alpha)
  m.update(xy=z,closest=[x,y],feature={l:'L',r:'R'}.get(x,'')+{b:'B',t:'T'}.get(y,''),proj_B=proj(m['B']),proj_issued_end=proj(w))
 rec.update(minima=phases,min_tick=min(phases.values(),key=lambda m:m['gap'])['tick'],bad=len(bad),first_bad=min(bad,default=None),last_bad=max(bad,default=None),bad_ms=10*len(bad),bad_before=pre,bad_after=len(bad)-pre,precision=rec['end_d']<=.05,clean_applicable=v['goal'][0]>=r+.48)
def locked(file):
 seen=set()
 for line in file.read_text().splitlines():
  h,k=line.split('  ',1);q=P(k)
  need(q.resolve()==q and q not in seen and (W in q.parents or F in q.parents) and digest(q)==h and q.stat().st_mtime_ns<=file.stat().st_mtime_ns,k)
  seen.add(q)
 return seen
def integrity(plan):
 freeze=F/'freeze.sha256';manifest=F/'manifest.sha256'
 files=locked(freeze);raw=locked(manifest)
 need(not files&raw and set(W.glob('*'))<=files and {F/k for k in ['before.json','plan.json','tests.json']}<=files)
 need({F/k for k in 'freeze.sha256 events.jsonl episodes.jsonl last.jsonl trace.gz extra.gz meter.jsonl load.json preflight.json finish.json conditions.json paired.json summary.json guard.gz verified.json cohort_usage.jsonl'.split()}<=raw)
 data=read(F/'before.json')
 need(data==read(F/'verified.json') and data['files']==2366 and data['lists']==25 and data['locks']==18)
 for f,h in data['table'].items():need(digest(P(f))==h)
 deps=read(A/'before.json')['files']
 need(len(deps)==2366 and data['digest']==H(sorted(deps.items())))
 for j,(f,h) in enumerate(deps.items()):
  if j%100==0:guard()
  need(digest(P(f))==h,f)
 load=read(F/'load.json');pf=read(F/'preflight.json');ref=read(A/'preflight.json')
 need(load['pid']!=os.getpid() and digest(freeze)==load['freeze']==pf['before'])
 need(plan['checkpoint']==pf['h'] and all(pf[k]==ref[k] for k in ('fp','std','torch','numpy','sb','cpu','threads','original','adapted')))
 def defs(p):return {x.name:ast.dump(x) for x in ast.parse(p.read_text()).body if isinstance(x,(ast.FunctionDef,ast.ClassDef))}
 candidate=next(X.glob('PPO_C2_39_*/candidate.py'))
 need(digest(candidate)==plan['candidate'] and all(defs(candidate)[k]==defs(W/'once.py')[k] for k in ('Latch','tap')))
 need(digest(R/'auditor.py')=='1572d05a4d0c79cc4c8197f48cd804f08be06ebc4b3a9ba6c092496ae5d77ac6')
 need(read(F/'tests.json')['passed'] and read(F/'tests.json')['audit']==digest(W/'audit.py'))
 stamp=lambda f:f.stat().st_mtime_ns
 need(stamp(F/'before.json')<=plan['time']<=stamp(freeze)<=load['time']<=stamp(F/'preflight.json')<=stamp(F/'finish.json')<=stamp(manifest)<=stamp(F/'audit_started.json'))
 need(plan['elapsed']<load['elapsed']<read(F/'finish.json')['start'])
 return dict(pre=len(files),raw=len(raw),dependencies=len(deps),load_pid=load['pid'])
def resources(proofs):
 fin=read(F/'finish.json')
 need(fin['fp']==read(F/'preflight.json')['fp'] and fin['h']==read(F/'plan.json')['checkpoint'])
 data=list(reader(F/'meter.jsonl'))
 need(len(data)==17 and fin['end']<1950)
 n=t=0
 for j,p in enumerate(data):
  if j:
   ev=proofs[j-1]
   n+=ev['decisions'];t+=ev['ticks']
  need([p['done'],p['n'],p['ticks']]==[j,n,t] and p['eta']<1945 and p['projected']<25*2**20)
 need(fin['counts']==dict(cases=16,attempt=n,eval=n) and fin['ticks']==t and t<=48000 and n<=4800)
 samples=list(reader(F/'cohort_usage.jsonl'))
 need(samples[0][1]>=1224*2**20 and samples[-1][0]>=fin['end'] and max(b[0]-a[0] for a,b in itertools.pairwise(samples))<10)
 for v in samples+[z['m'] for z in data]:
  need(v[1]>=1088*2**20 and v[2]>=10000 and v[3]<1500*2**20 and max(v[4:6])+max(v[7:9])+v[9]<64*2**20)
 return dict(actions=n,ticks=t,episodes=16,contrasts=16,samples=len(samples))
from arithmetic import verify,predict
O=P(os.environ['O']);B=P(os.environ['U'])
def flow():
 src=(W/'clearance.py').read_text()
 tree=ast.parse(src)
 need([ast.unparse(n) for n in ast.walk(tree) if isinstance(n,(ast.Import,ast.ImportFrom))]==['import numpy as np'])
 names={n.id for n in ast.walk(tree) if isinstance(n,ast.Name) and isinstance(n.ctx,ast.Load)}
 need(not names & set('open eval exec globals locals p env s case pose goal box obs state read history prior ref U F w_actual'.split()))
 need(not any(n.attr.startswith('_') or n.attr in ['load','save','fromfile','memmap','loadtxt','random'] for n in ast.walk(tree) if isinstance(n,ast.Attribute)))
 s=(W/'once.py').read_text()
 o=(O/'once.py').read_text()
 def piece(a,l,r):return a[a.index(l):a.index(r,a.index(l))]
 for l,r in [('source=(S/', 'def budget()'),('   raw,val,lp','   obs=base64'),('   if first:trigger=n','   extra.write(')]:
  need(piece(s,l,r)==piece(o,l,r))
 calls=[ast.unparse(n) for n in ast.walk(ast.parse(s)) if isinstance(n,ast.Call) and ast.unparse(n.func)=='select']
 need(calls==['select(x, choice, active, True)'])
 need(s.index('latch.select(')<s.index('decision=select(')<s.index('e.choice=choice')<s.index('e.step(c,x,mu,mu)'))
 tests=read(F/'tests.json')
 need(tests['passed'] and tests['guard']==digest(W/'clearance.py') and tests['rejected']>=6)
 for t in tests['examples']:
  verify(t['x'],t['h'],t['latched'],t['choice'],t['log'])
 need(math.sin(math.pi/360)*(.5+.005*math.sqrt(2))<.005 and .005*math.sqrt(2)<.0071)
 need(.1*math.hypot(.25,.20)+.25**2+.20**2<.135 and 2*math.sin(math.pi/180)<.035)
 status['flow']=dict(call=calls,synthetic=len(tests['examples']),rejected=tests['rejected'])
def pair(name,r,old,q,u,hq,hu,logs):
 changes=[];blocked=[];diff=[];modes=Counter();pred=[];gains=[];error=0.
 for j,(a,b) in enumerate(zip(q,u,strict=True)):
  idx,n,common,info=take(logs)
  need(idx==r['id'] and n==j+1 and common==bool(not changes))
  h=[0.]*3 if b[7] else a[7]
  x=observation(b[4])[1]
  need(min(x[:72])>=np.float32(.0125) and min(x[:72])<1)
  error=max(error,verify(x,h,b[7],b[8],info))
  if not changes:
   paircheck([a[:9],a[19],b[:8],b[13],h,info['physical']],[hq[j][:9],hq[j][19],hu[j][:8],hu[j][13],hu[j][8],hu[j][9]])
   if not info['change']:paircheck([a,b],[hq[j],hu[j]])
  if info['change']:changes.append(10*j)
  if info['no_feasible']:blocked.append(10*j)
  modes[info['mode']]+=1
  pred.append(info['bounds'][info['index']])
  gains.append(min(v[-1] for v in b[12])-pred[-1])
 if not changes:need(len(u)==len(hu))
 for t,l in zip(itertools.chain.from_iterable(i[12] for i in u),itertools.chain.from_iterable(i[12] for i in hu)):
  if t[1]!=l[1]:diff.append(t[0])
 n=changes[0]//10 if changes else len(q)
 bad=[s for s,v in [('clearance',r['gap']<.10),('goal_hold',r['reason']!='goal' or r['hold_tick']==None),(r['reason'],r['reason']!='goal'),('zone',old['zone'] and not r['zone']),('clean_zone',r['clean_applicable'] and old['clean_zone'] and not r['clean_zone']),('return',r['returned'] and not old['returned'])] if v]
 delta={}
 for k in 'gap path seconds end_d samples trigger_tick zero_s stop_m reward min_tick first_bad zone'.split():
  delta[k]=None if r[k]==None or old[k]==None else r[k]-old[k]
 gaps=[min(w[-1] for w in y[12]) for y in u]
 out=dict(id=name,delta=delta,failures=bad,both_pass=bool(old['pass_tick'] and r['pass_tick']),applicable=r['clean_applicable'],modes=dict(modes),interventions=changes,blocked=blocked,first_diff=min(diff,default=None),diff_ticks=len(diff),common_ticks=min(r['ticks'],old['ticks']),pre=min(gaps[:n],default=None),post=min(gaps[n:],default=None),min_bound=min(pred),min_margin=min(gains),mean_margin=math.fsum(gains)/len(gains),over=sum(v<0 for v in gains))
 return out,dict(full=n,inputs=n+int(bool(changes)),bound_error=error)
def audit():
 guard()
 plan=read(F/'plan.json')
 status['integrity_checks']=integrity(plan)
 status['costs']=design(plan)
 flow()
 old=read(B/'plan.json')
 need(plan['historical']==digest(B/'plan.json') and all(old[k]==plan[k] for k in old if k not in ('job','pins','time','elapsed')))
 need(read(F/'prelock.json')==read(F/'before.json'))
 def streams(path):return [reader(path/k) for k in ('trace.gz','extra.gz','events.jsonl','last.jsonl','episodes.jsonl')]
 rev,cur=streams(B),streams(F)
 logs=reader(F/'guard.gz')
 std=read(F/'preflight.json')['std']
 paired=read(F/'paired.json');expected=read(F/'conditions.json');baseline=read(B/'conditions.json')
 noise={};rows={};proofs=[];prefixes={};fail=[]
 def capture(it,z):
  for item in it:
   z.append(item)
   yield item
 def inspect(data,exp):
  Q,U,E,last,eps=data
  q=[];u=[]
  rec,pr,_,_,ep,end=arm_score('H',j,v,g,c,capture(Q,q),capture(U,u),E,noise,std,last)
  mismatch=compare(ep,take(eps))
  compare({k:v for k,v in ep.items() if k in end},{k:v for k,v in end.items() if k!='kind'},'event',mismatch)
  more(rec,v,g,q,u)
  compare(rec,exp[name],name,mismatch)
  need(not mismatch and rec['gap']==exp[name]['gap'],name,mismatch[:3])
  return rec,pr,q,u
 for j,(v,c) in enumerate(zip(plan['validation'],plan['cases'],strict=True),1):
  guard()
  name=c['id'];g=c['scene']
  base,oldproof,hq,hu=inspect(rev,baseline)
  sig=hashlib.sha256()
  for a,b in zip(hq,hu,strict=True):
   need(b[8]==([0.]*3 if b[7] else a[7]))
   sig.update(enc([a,b]))
  need(read(F/'signatures.json')[j-1]==[base['id'],len(hq),c['stream'],sig.hexdigest()])
  rec,proof,q,u=inspect(cur,expected)
  result,prefix=pair(name,rec,base,q,u,hq,hu,logs)
  mismatch=compare(result,paired[j-1])
  need(not mismatch,name,mismatch[:3])
  if result['failures']:fail.append(name)
  prefixes[name]=prefix
  rows[name]=rec;proofs.append(proof)
 need(len(rows)==len(paired)==len(expected)==16 and all(next(it,None)==None for it in rev+cur+[logs]))
 write('audit_rows.json',dict(rows=rows,proofs=proofs,prefixes=prefixes))
 decision='LIMITATIONS_FOUND_IN_THIS_DIAGNOSTIC_SAMPLE' if fail else 'SUPPORTED_IN_THIS_DIAGNOSTIC_SAMPLE'
 need(read(F/'summary.json')==dict(conditional=decision,violations=fail))
 status['budget']=resources(proofs)
 status['max_gap_error']=max(p['max_gap_error'] for p in proofs)
 status['max_d_error']=max(p['max_distance_error'] for p in proofs)
 status['max_bound_error']=max(p['bound_error'] for p in prefixes.values())
 status['near']=sum(p['near'] for p in proofs)
 status['noise_indices']=len(noise)
 guard();locked(F/'manifest.sha256');locked(F/'freeze.sha256')
 status.update(gate='PASS_PROCESS_ONLY',decision=decision)
if __name__=='__main__':
 status=dict(pid=os.getpid(),time=time.time_ns(),session=os.environ['CODEX_SESSION_ID'],manifest=digest(F/'manifest.sha256'),gate='UNVERIFIED',decision='INCONCLUSIVE')
 write('audit_started.json',status)
 try:
  need(status['manifest']==sys.argv[1] and len(list(P('/proc/self/task').iterdir()))==1 and os.sched_getaffinity(0)=={12})
  audit()
 except BaseException:
  import traceback
  status['error']=traceback.format_exc(limit=6)[-1900:]
 finally:
  status['end']=time.time_ns()
  write('audit_result.json',status)
  print(enc(status).decode())
