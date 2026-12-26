from method import *
import numpy as np
def stream(v):
 seed=v['seed'];key=v['key']
 assert v['noise']==['tick',*key.encode(),seed]
 # Kiểm chứng PCG64 của luồng đã ghim. Không bổ sung dữ liệu quỹ đạo.
 return np.array([np.random.Generator(np.random.PCG64([t,*key.encode(),seed])).normal(0,[.002,.002,.005]) for t in range(10,3001,10)],dtype='<f8')
def plan():
 a,h,d=[read(k/'plan.json') for k in (A,H,D)]
 assert h['job']==j43 and d['job']==j44 and h['source']==allowed[str(A/'plan.json')] and d['historical']==allowed[str(H/'plan.json')]
 same({k:d[k] for k in h if k not in ['job','pins','time','elapsed']},{k:h[k] for k in h if k not in ['job','pins','time','elapsed']})
 refs={c['id']:(v,c) for c,v in zip(a['cases'],a['validation'],strict=True)}
 def key(i):return 'v41_G4_%02d_C1_top'%i
 choices=[]
 for x in {r['x'] for c,r in zip(a['cases'],a['validation']) if c['group']=='G2'}:
  cost=0;ok=True
  for i in [0,6]:
   v=refs[key(i)][0];b=v['boxes']['C1_top'];g=v['goal'];y=round(g[1]-.5,3)
   route=[v['start'][:2],[v['start'][0],y],[g[0],y],g]
   box=[round(x-.1,3),round(x+.1,3),*b[2:]]
   ok &= x<v['x']<g[0] and min(gap(p,q,box)[0] for p,q in itertools.pairwise(route))>=Dec('.1')
   cost+=abs(int((dec(x)-dec(v['x']))*1000))
  if ok:choices.append((cost,x))
 cost,x=min(choices);assert (cost,x)==(h['winner']['cost'],h['winner']['x'])
 assert len(h['cases'])==len(h['schedule'])==len(h['validation'])==16
 streams={};pairs=[]
 for j,(i,k,f) in enumerate(itertools.product([0,6],[0,6],['ref','side','yaw','x'])):
  v=copy.deepcopy(refs[key(i)][0]);w,sc=refs[key(k)]
  for z in ['seed','key','noise']:v[z]=w[z]
  if k not in streams:streams[k]=stream(w)
  s=sha(streams[k].tobytes());assert s==sc['stream']
  u,b,l,r=v['boxes']['C1_top']
  if f=='side':v['boxes']={'C1_bottom':[u,b,-r,-l]}
  if f=='yaw':v['start'][2]=-v['start'][2]
  if f=='x':v['x']=x;v['boxes']['C1_top'][:2]=[round(x-.1,3),round(x+.1,3)]
  g,=v['boxes'];box=v['boxes'][g];goal=v['goal'];name='%02d_%02d_%s'%(i,k,f)
  assert min(box[1]-box[0],box[3]-box[2])>=.19
  c=h['cases'][j]
  same(v,h['validation'][j]);same(['H',w['key'],g],h['schedule'][j])
  same([c[z] for z in ['id','anchor','source','stream','factor','scene','changed','clean_applicable']],[name,key(i),key(k),s,f,g,dict(ref=[],side=[8,9],yaw=[2],x=[5,6,7])[f],dec(goal[0])-dec(box[1])-Dec('.23')>=Dec('.25')])
  y=round(goal[1]+(.5 if f=='side' else -.5),3)
  route=[v['start'][:2],[v['start'][0],y],[goal[0],y],goal]
  same(c['route'],route)
  checks=[float(gap(m,n,box)[0]) for m,n in itertools.pairwise(route)]
  close(checks,c['gaps']);assert min(checks)>=.1
  if f!='ref':pairs.append([name[:6]+'ref',name,f])
 same(pairs,h['pairs'])
 return d,streams
def check_obs(data,est,goal,m,w):
 b,x=obs(data)
 assert fp(.0125)<=min(x[:72])<1
 dx=goal[0]-est[0];dy=goal[1]-est[1];d=math.hypot(dx,dy);c=math.cos(est[2]);s=math.sin(est[2])
 ref=[min(1.,d/10),(dy*c-dx*s)/d,(dx*c+dy*s)/d] if d else [0.,0.,1.]
 tail=ref+[v/z for a in [m,w] for v,z in zip(a,V,strict=True)]
 assert struct.pack('<9f',*tail)==b[288:]
 return b,x
def io_for(d):
 return {k:lines(d/k) for k in ['trace.gz','extra.gz','events.jsonl','last.jsonl','episodes.jsonl']+(['guard.gz'] if d==D else [])}
def episode(io,v,c,epoch,noise,std,baseline=None):
 guarded=baseline is not None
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
  dobs=10*x[72];first=not latched and dobs<=.10
  if first:trigger=n
  latched|=first
  assert b[5]==dobs and b[6] is first and b[7] is latched
  if latched:assert struct.pack("<3f",*b[8])==bytes(12)
  h=zero if latched else clipB
  legal(x,h,latched,b[16])
  if guarded:
   ident,num,common,detail=take(io['guard.gz'])
   assert ident==name and num==n and common is (not changes)
   model,e=check_guard(x,h,latched,b[8],detail);errors['bound']=max(e,errors['bound'])
   assert all(math.isfinite(y) for y in model['bounds']) and model['feasible']==[pass100(z) for z in detail['bounds']]
   idx=model['index'];pred=model['bounds'][idx];mode=model['mode']
   modes[mode]+=1;options+=len(model['options']);bounds.append(pred)
   if common:
    prev,other=baseline[n-1]
    prefix(a,b,prev,other,h,model['change'])
    assert w==(baseline[n-2][0][9] if n>1 else zero)
    checked+=1;full+=int(not model['change'])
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
   if guarded and n<=len(baseline) and t-s<=len(baseline[n-1][1][12]) and baseline[n-1][1][12][t-s-1][1]!=w:diffs.append(t)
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
 if guarded and not changes:assert len(rows)==len(baseline)==full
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
 return rec,proof,rows,issues,(ev,ep,last)
def pair_metrics(name,o,r,p):
 conditions={'clearance':r['gap']>=.1,'goal_hold':r['goal'] and r['samples']>=101 and r['hold_tick'] is not None,
 'zone':not o['zone'] or bool(r['zone']),'clean_zone':not(o['clean_applicable'] and r['clean_applicable'] and o['clean_zone']) or r['clean_zone'],'return':o['returned'] or not r['returned']}
 fail=[k for k,b in conditions.items() if not b]
 if r['reason']!='goal':fail.append(r['reason'])
 delta={k:r[k]-o[k] if None not in (r[k],o[k]) else None for k in 'gap path seconds end_d samples trigger_tick zero_s stop_m reward min_tick first_bad zone'.split()}
 return dict(id=name,delta=delta,failures=fail,both_pass=bool(o['pass_tick'] and r['pass_tick']),applicable=o['clean_applicable'] and r['clean_applicable'],interventions=p['changes'],common_ticks=min(o['ticks'],r['ticks']),**{k:p[k] for k in 'modes blocked first_diff diff_ticks pre post min_bound min_margin mean_margin over'.split()})
def total(rows):
 return dict(episodes=len(rows),actions=sum(z['steps'] for z in rows),ticks=sum(z['ticks'] for z in rows),min_gap=min(z['gap'] for z in rows),clearance=sum(z['gap']>=.1 for z in rows),hold=sum(z['goal'] and z['samples']>=101 and z['hold_tick'] is not None for z in rows),terminal=Counter(z['reason'] for z in rows),zone=sum(bool(z['zone']) for z in rows),clean=sum(z['clean_zone'] and z['clean_applicable'] for z in rows),applicable=sum(z['clean_applicable'] for z in rows),returns=sum(z['returned'] for z in rows),passed=sum(bool(z['pass_tick']) for z in rows),precision=sum(z['precision'] for z in rows),bad_ms=sum(z['bad_ms'] for z in rows))
def totals(rows,events):
 old=[p['old'] for p in rows];new=[p['new'] for p in rows]
 changes=[p for p in rows if p['pair']['interventions']]
 both=[p for p in rows if p['pair']['both_pass']]
 def span(k):
  a=[p['pair']['delta'][k] for p in changes]
  return [min(a),max(a)] if a else None
 return dict(old=total(old),new=total(new),joint_pass=len(both),joint_returns=[sum(p[k]['returned'] for p in both) for k in ['old','new']],
   interventions=sum(len(p['pair']['interventions']) for p in rows),intervened=len(changes),previously_failed_changed=sum(p['old']['gap']<.1 for p in changes),previously_safe_unchanged=sum(p['old']['gap']>=.1 and not p['pair']['interventions'] for p in rows),
   no_feasible=sum(i['no_feasible'] for i in events),regressions=[p['pair']['id'] for p in rows if p['pair']['delta']['end_d']>0],extra_path=span('path'),extra_time=span('seconds'),modes=sum((Counter(p['pair']['modes']) for p in rows),Counter()),options=sum(p['proof_new']['options'] for p in rows),
   worst_bound_error=max(p['proof_new']['max_errors']['bound'] for p in rows),min_margin=min(p['pair']['min_margin'] for p in rows),over=sum(p['pair']['over'] for p in rows),full=sum(p['proof_new']['full'] for p in rows),inputs=sum(p['proof_new']['inputs'] for p in rows),failures={p['pair']['id']:p['pair']['failures'] for p in rows if p['pair']['failures']})
def resources(d,rows):
 fin=read(d/'finish.json');pf=read(d/'preflight.json');ref=read(A/'preflight.json')
 for k in ('fp','std','torch','numpy','sb','cpu','threads','original','adapted'):assert pf[k]==ref[k]
 assert fin['h']==B and pf['threads']==1
 ts=[get(d/k).stat().st_mtime_ns for k in 'before.json plan.json freeze.sha256 load.json preflight.json finish.json manifest.sha256 audit_started.json'.split()]
 assert ts==sorted(ts)
 load=read(d/'load.json');a=read(d/'audit_result.json')
 assert load['freeze']==allowed[str(d/'freeze.sha256')] and a['manifest']==allowed[str(d/'manifest.sha256')] and a['pid']!=load['pid']
 assert read(d/'plan.json')['elapsed']<load['elapsed']<fin['start']<fin['end']<(1950 if d==D else 950)
 data=list(lines(d/'meter.jsonl'));assert len(data)==17
 n=t=0
 for j,meter in enumerate(data):
  if j:n+=rows[j-1]['steps'];t+=rows[j-1]['ticks']
  assert [meter['done'],meter['n'],meter['ticks']]==[j,n,t]
  if d==D:assert meter['eta']<1945 and meter['projected']<25*M
 assert fin['counts']==dict(cases=16,attempt=n,eval=n) and fin['ticks']==t and n<=4800 and t<=48000
 samples=list(lines(d/'usage.jsonl'));sub=list(lines(d/'cohort_usage.jsonl'))
 assert samples[:len(sub)]==sub and sub[0][1]>=1224*M and sub[-1][0]>=fin['end']
 closeout=read(d/'closing.json')
 assert closeout['episodes']==16 and closeout['ticks']==t and closeout['audits']==1
 if d==D:assert closeout['counts']==fin['counts'] and closeout['conservative_bytes']<=64*M
 else:assert closeout['actions']==n
 values=samples+[z['m'] for z in data]+[closeout['sample']]
 used=max(max(z[4:6])+max(z[7:9])+z[9] for z in values)
 assert min(z[1] for z in values)>=1088*M and min(z[2] for z in values)>=10000 and max(z[3] for z in values)<=1500*M and used<=(64 if d==D else 48)*M
 return dict(samples=len(samples),first=samples[0][0],between=max(b[0]-a[0] for a,b in itertools.pairwise(samples)),bytes=used,peak=max(z[3] for z in values),pid=load['pid'],audit_pid=a['pid'],session=a['session'])
def compare(rows,raws):
 bad=[]
 def match(k,x,y):
  if isinstance(x,dict) and isinstance(y,dict):
   for z in x:
    if z not in y:bad.append([k,z,'thiếu'])
    else:match(k+'.'+z,x[z],y[z])
  elif isinstance(x,list) and isinstance(y,list) and len(x)==len(y):
   for j,(m,n) in enumerate(zip(x,y)):match(k+'.'+str(j),m,n)
  elif isinstance(x,float) and type(y) in (float,int) and abs(x-y)<2e-12:return
  elif x!=y:bad.append([k,x,y])
 observed=read(D/'paired.json')
 assert len(observed)==16
 for k,d in [('old',H),('new',D)]:
  vals=read(d/'conditions.json')
  assert len(vals)==16
  for j,row in enumerate(rows):
   name=row['pair']['id'];key=k+'_'+name
   rec=row[k];proof=row['proof_'+k];old=vals[name]
   match(key,rec,old)
   for phase,z in proof['minima'].items():match(key+'.minima.'+phase,{f:z[f] for f in ['gap','tick','feature','decision']},old['minima'][phase])
   ev,ep,_=raws[j][k]
   for label,data in [('episode',ep),('event',ev)]:
    match(key+label,{a:b for a,b in rec.items() if a in data},data)
   if d==D:match(key+'.pair',row['pair'],observed[j])
 return bad
