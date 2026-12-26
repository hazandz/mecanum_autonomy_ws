from method import *
import numpy as np
def stream(v):
 seed=v['seed'];key=v['key']
 assert v['noise']==['tick',*key.encode(),seed]
 # Kiểm chứng PCG64 của luồng đã ghim. Không bổ sung dữ liệu quỹ đạo.
 return np.array([np.random.Generator(np.random.PCG64([t,*key.encode(),seed])).normal(0,[.002,.002,.005]) for t in range(10,3001,10)],dtype='<f8')
def check_obs(data,est,goal,m,w):
 b,x=obs(data)
 assert fp(.0125)<=min(x[:72])<1
 dx=goal[0]-est[0];dy=goal[1]-est[1];d=math.hypot(dx,dy);c=math.cos(est[2]);s=math.sin(est[2])
 ref=[min(1.,d/10),(dy*c-dx*s)/d,(dx*c+dy*s)/d] if d else [0.,0.,1.]
 tail=ref+[v/z for a in [m,w] for v,z in zip(a,V,strict=True)]
 assert struct.pack('<9f',*tail)==b[288:]
 return b,x
def io_for(d):
 return {k:lines(d/k) for k in ['trace.gz','extra.gz','events.jsonl','last.jsonl','episodes.jsonl']+(['guard.gz'] if True else [])}
def episode(io,v,c,epoch,noise,std,historical=False,new=True):
 shifted=False;at=None;fallback=[];mset=[];measurements=[];records=[]
 guarded=True
 name='H_'+c['id'];g=c['scene'];box=v['boxes'][g];goal=v['goal'];p=v['start'];xy=p[:2]
 est=p;w=m=zero;rear=dec(box[1])+Dec('.23')
 reset=take(io['events.jsonl'])
 assert reset==dict(kind='reset',id=name,group=g,epoch=epoch,seed=v['seed'],key=v['key'],pose=p,goal=goal,bounds=box,scan=reset['scan'],zero=zero,swap=False)
 d0=dist(xy,goal);hist=[(xy,d0)];count=runlength(0,d0,w,True,False);best=count
 t=0;latched=False;zone=cross=advanced=joint=held=trigger=zt=good=first_return=None
 bad=[];minimum={};path=0.;stop_m=post_path=0.;cost=0.;rows=[];sig=hashlib.sha256()
 issues=[];blocks=[];changes=[];diffs=[];modes=Counter();bounds=[];margins=[];gaps=[];errors=Counter()
 checked=full=options=0;clips=vy=0;dmin=float(d0);obs_chain=state=None;unsafe=False
 def err(k,a,b):
  if isinstance(a,list):
   for i,j in zip(a,b,strict=True):err(k,i,j)
  else:
   e=abs(a-b);errors[k]=max(errors[k],e)
   assert e<2e-12,(name,t,k,a,b)
 for n in range(1,301):
  s=(n-1)*10;assert s==t
  a=take(io['trace.gz']);b=take(io['extra.gz'])
  assert len(a)==21 and len(b)==17 and a[:2]==[name,s+10] and b[:4]==[name,epoch,n,s] and b[16] is True
  same(take(io['events.jsonl']),[name,n,s,'B'])
  sig.update(enc([a,b]).encode())
  raw,x=check_obs(b[4],est,goal,m,w)
  assert sha(raw)==a[2]==a[3] and sha(raw[288:])==a[4] and a[19]==std
  if n==1:assert sha(raw[:288])==reset['scan']
  else:assert (obs_chain,state)==(a[2],b[13])
  obs_chain,state=a[18],b[14]
  assert all(re.fullmatch('[a-f0-9]{64}',h) for h in [state,b[13],obs_chain])
  assert a[5]==a[6] and len(a[5])==3 and all(math.isfinite(z) and fp(z)==z for z in a[5])
  clipB=[clip(vv,-1.,1.) for vv in a[5]]
  assert a[7]==clipB and a[8]==scale(clipB)
  clips+=int(a[5]!=clipB);vy+=int(clipB[1]!=0)
  dobs=10*x[72]
  if new:
   scan(x,p,box)
   proposal,branch,brake=independent(x,clipB,latched)
   first=branch=='stop'
   measurements.append([s,dobs,float(dist(xy,goal)),branch])
  else:first=not latched and dobs<=.10
  if first:trigger=n
  latched|=first
  assert b[5]==dobs and b[6] is first and b[7] is latched
  if latched:assert struct.pack("<3f",*b[8])==bytes(12)
  h=proposal if new else (zero if latched else clipB)
  legal(x,h,latched,b[16])
  if guarded:
   ident,num,common,detail,*extra=take(io['guard.gz'])
   assert ident==name and num==n and (historical or common is False)
   if new:
    assert extra[0]==branch
    if brake is None:assert extra[1] is None
    else:close(brake,extra[1])
   model,e=check_guard(x,h,latched,b[8],detail);errors['bound']=max(e,errors['bound'])
   assert all(math.isfinite(y) for y in model['bounds']) and model['feasible']==[pass100(z) for z in detail['bounds']]
   idx=model['index'];pred=model['bounds'][idx];mode=model['mode']
   modes[mode]+=1;options+=len(model['options']);bounds.append(pred)
   if at is None and branch!="B":at=s
   if mode in ['brake','blocked','latch_blocked']:fallback.append(s)
   if model['change']:changes.append(s)
   if model['no_feasible']:blocks.append(s)
  else:assert b[8]==h
  target=scale(b[8]);assert target==b[9] and (not latched or target==zero)
  before=w;angle=p[2];local=[];history_w=[];start_gap=gap(xy,xy,box)[0]
  assert len(a[17])==a[14]==len(b[12]) and 1<=a[14]<=10
  for pt,row in zip(a[17],b[12],strict=True):
   t+=1;tick,u,dd,hit,ok,st,frac,logged=row
   assert tick==t and ok is True and type(hit)==bool and len(pt)==2 and len(u)==3 and 0<=frac<=1 and (hit or frac==1)
   assert issue(w,target)==u,(name,t,w,target,u,issue(w,target))
   assert all(abs(i)<=j for i,j in zip(u,V))
   dx,dy,dtheta=[(i+j)*.005*frac for i,j in zip(w,u)]
   co=math.cos(angle+dtheta/2);si=math.sin(angle+dtheta/2)
   err('segment',[pt[0]-xy[0],pt[1]-xy[1]],[dx*co-dy*si,dx*si+dy*co])
   angle+=dtheta;w=u;history_w.append(u)
   clearance,feature,where=gap(xy,pt,box);z=float(clearance)
   err('gap',z,logged)
   assert (clearance<Dec('.1'))==(logged<.1) and (abs(z)<2e-12 if hit else z>0)
   assert abs(z-.10)>2e-12
   d=dist(pt,goal);err('distance',float(d),dd);assert abs(float(d)-.15)>2e-12
   dmin=min(dmin,float(d))
   local.append(z);gaps.append(z)
   if clearance<Dec('.1'):bad.append(t)
   phase='post' if latched else 'pre'
   if phase not in minimum or z<minimum[phase]['gap']:
    minimum[phase]=dict(gap=z,tick=t,feature=feature,where=where,decision=n)
   ds=math.dist(xy,pt);path+=ds
   if latched:
    post_path+=ds
    if zt is None and not any(w):zt=t;stop_m=post_path
   count=runlength(count,d,w,ok,hit);best=max(best,count)
   assert abs(float(d)-.05)>2e-12
   short=bool(count and d<=Dec('.05'))
   if new:same(take(io['hold.gz']),[name,t,count,short,not any(w)])
   records.append((t,short,not any(w),float(d),ds))
   assert st==(t-count+1 if count else None)
   if latched and count and good is None:good=t
   if count>=101 and held is None:held=t
   if zone is None and d<=Dec('.15'):zone=t
   if cross is None and dec(pt[0])>rear:cross=(t,dec(pt[0]),d)
   if cross:
    if dec(pt[0])<=rear and first_return is None:first_return=t
    if advanced is None and dec(pt[0])-cross[1]>=Dec('.25') and cross[2]-d>=Dec('.25'):advanced=t
    if joint is None and advanced and d<=Dec('.15'):joint=t
   xy=pt;unsafe|=hit or max(map(abs,pt))>=4
   if hit:assert tick==b[12][-1][0]
  assert hit or a[14]==10
  err('min_decision',min(local),a[13]);err('yaw',angle,a[10][2])
  assert a[9]==w and a[10][:2]==xy and a[15]==frac and b[10]==(zero if hit else w) and a[20]==max(0,best-1)
  assert noise[n-1].tolist()==b[15]
  m2=[clip(i+j,-k,k) for i,j,k in zip(b[10],b[15],V)]
  assert m2==a[11]
  ux,uy,ut=[(i+j)*.05 for i,j in zip(m,m2)]
  mid=est[2]+ut/2
  err('estimate',b[11],[est[0]+ux*math.cos(mid)-uy*math.sin(mid),est[1]+ux*math.sin(mid)+uy*math.cos(mid),est[2]+ut])
  est=b[11];m=m2;p=a[10]
  hist=hist[-100:]+[(xy,d)]
  reason=terminal(hit,held is not None,max(map(abs,xy))>=4,stalled(hist),s+10)
  assert reason==a[16],(name,t,reason,a[16])
  assert len(a[12])==5 and all(math.isfinite(val) for val in a[12])
  cost+=math.fsum(a[12])
  if guarded:
   margins.append(min(local)-pred)
   if model['change'] or model['no_feasible']:
    issues.append(dict(id=c['id'],tick=s,n=n,prior=before,normalized=x[78:],obs_sha=a[2],H=h,chosen=b[8],target=target,mode=mode,index=idx,options=model['options'],bounds=model['bounds'],logged_bounds=detail['bounds'],feasible=model['feasible'],no_feasible=model['no_feasible'],start_gap=float(start_gap),actual=min(local),actual_tick=s+1+local.index(min(local)),issued=history_w))
  rows.append((a,b))
  if reason:break
 ev=take(io['events.jsonl']);ep=take(io['episodes.jsonl'])
 assert ev['kind']=='episode' and ev['id']==ep['id']==name
 last=take(io['last.jsonl']);assert last[0]==name
 raw,_=check_obs(last[1],est,goal,m,w);assert sha(raw)==obs_chain
 if new:scan(list(struct.unpack('<81f',raw)),p,box)
 y=min(minimum.values(),key=lambda z:z['gap'])
 clean=bool(advanced and min(gaps)>=.1 and first_return is None and not unsafe and reason not in ['collision','OOB'])
 stamp=None if trigger is None else 10*(trigger-1)
 rec=dict(id=name,steps=n,ticks=t,reason=reason or 'cutoff',censored=reason in [None,'horizon'],goal=reason=='goal',clip=clips,
  trigger=trigger,trigger_tick=stamp,zero_tick=zt,zero_s=(zt-stamp)/100 if zt else None,stop_m=stop_m if zt else None,first_good=good,hold_tick=held,samples=best,hold=max(0,best-1),zone=zone,pass_tick=cross[0] if cross else None,advance_tick=advanced,returned=first_return is not None,clean=clean,clean_zone=bool(clean and joint),clean_applicable=dec(goal[0])-rear>=Dec('.25'),gap=min(gaps),min_tick=y['tick'],first_bad=bad[0] if bad else None,last_bad=bad[-1] if bad else None,bad=len(bad),bad_ms=len(bad)*10,
  bad_before=sum(stamp is None or i<=stamp for i in bad),bad_after=sum(stamp is not None and i>stamp for i in bad),
  pre_gap=minimum.get('pre',{}).get('gap'),post_gap=minimum.get('post',{}).get('gap'),pose=p,issued=w,measured=m,path=path,seconds=(t-1+frac)*.01,end_d=float(d),precision=d<=Dec('.05'),dmin=dmin,reward=cost)
 proof=dict(minima=minimum,feature=y['feature'],max_errors=errors,nonzero_vy=vy,signature=sig.hexdigest(),last_state=state,last_obs=obs_chain,first_return=first_return,joint=joint)
 if guarded:
  cut=changes[0] if changes else t
  proof.update(full=full,inputs=checked,options=options,changes=changes,blocked=blocks,first_diff=diffs[0] if diffs else None,diff_ticks=len(diffs),modes=modes,min_bound=min(bounds),min_margin=min(margins),mean_margin=math.fsum(margins)/len(margins),over=sum(z<0 for z in margins),pre=min(gaps[:cut],default=None),post=min(gaps[cut:],default=None))
 proof.update(fallback=fallback,s50=span50(records,1),z=span50(records,2),turn_tick=at,measurements=measurements)
 return rec,proof,rows,issues,(ev,ep,last)
def total(rows):
 return dict(episodes=len(rows),actions=sum(z['steps'] for z in rows),ticks=sum(z['ticks'] for z in rows),min_gap=min(z['gap'] for z in rows),clearance=sum(z['gap']>=.1 for z in rows),hold=sum(z['goal'] and z['samples']>=101 and z['hold_tick'] is not None for z in rows),terminal=Counter(z['reason'] for z in rows),zone=sum(bool(z['zone']) for z in rows),clean=sum(z['clean_zone'] and z['clean_applicable'] for z in rows),applicable=sum(z['clean_applicable'] for z in rows),returns=sum(z['returned'] for z in rows),passed=sum(bool(z['pass_tick']) for z in rows),precision=sum(z['precision'] for z in rows),bad_ms=sum(z['bad_ms'] for z in rows))
def span50(records,j):
 groups=[list(it) for active,it in itertools.groupby(records,key=lambda r:r[j]) if active]
 if not groups:return [None,None,0,0.,None,0.]
 seq=max(groups,key=len)
 assert seq[-1][0]-seq[0][0]==len(seq)-1
 return [seq[0][0],seq[-1][0],len(seq),.01*(len(seq)-1),max(r[3] for r in seq),math.fsum(r[4] for r in seq[1:])]
