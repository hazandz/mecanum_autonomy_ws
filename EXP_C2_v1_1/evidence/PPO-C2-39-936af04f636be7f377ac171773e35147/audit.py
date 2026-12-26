"""Đối soát độc lập chỉ bằng thư viện chuẩn, không gọi mã đánh giá."""
from pathlib import Path
from decimal import Decimal as Z,getcontext
import hashlib,json,math,os,sys,statistics,struct,gzip,csv,base64,ast,time
getcontext().prec=160
F,W,S,D,T,E,X=[Path(os.environ[k]) for k in 'FWSDTEX']
def h(f):
 with open(f,'rb') as fp:return hashlib.file_digest(fp,'sha256').hexdigest()
def check(f):
 entries=[r.split('  ',1) for r in f.read_text().splitlines()]
 assert len(entries)==len(set(p for _,p in entries))
 for dig,p in entries:assert h(X/p)==dig,p
 return len(entries)
def read(f):return json.loads(f.read_bytes())
def jl(f):return map(json.loads,gzip.open(f,'rb') if f.suffix=='.gz' else f.open('rb'))
def csvrows(f):return list(csv.DictReader(f.open()))
def eq(a,b):return json.dumps(a,sort_keys=True,separators=(',',':'))==json.dumps(b,sort_keys=True,separators=(',',':'))
def sha(b):return hashlib.sha256(b).hexdigest()
def available():
 fs=os.statvfs(F)
 assert fs.f_bavail*fs.f_frsize>=1184*1048576 and fs.f_favail>=10000 and not (F/'STOP').exists()
 assert time.clock_gettime(7)-174071.61<1980
available()
assert h(F/'before.sha256')=='820afe79dbf8a7cd86f68f500d0cb15192c4a5b53535e491fe1a0cc12aa4f2ae'
assert h(W/'plan.json')=='79a8c86934acdeb67497aead0f696288d6077f9111f30fa7643fa8f4e86549e3'
assert h(F/'manifest.sha256')==sys.argv[1]
print('Manifest',check(F/'manifest.sha256'),'trước',check(F/'before.sha256'))
assert h(E/'manifest.sha256')=='dae10c40a2e3c91f68185335fe18fd1bd39bad91f8fcf21db4697228f0cd9454'
assert check(E/'manifest.sha256')==9 and h(E/'audit.md')=='9f55f7239b9ce499bc405654e060c765e75768f8efcaa9257af2cde3373b17a0'
inputs=read(E/'inputs.json')['files']
assert len(inputs)==178 and all(h(k)==v for k,v in inputs.items())
for tag,n in [('37',11),('36',19),('35-R2',32)]:
 m,=[Path(k) for k in inputs if '/PPO-C2-'+tag+'-' in k and k.endswith('manifest.sha256')]
 assert check(m)==n
 if tag=='37':cert=[r for r in csvrows(m.parent/'episodes.csv') if r['arm']=='B']
for f in (D/'test.lock',D/'run.lock'):
 lock=read(f)
 assert len(lock)==8 and all(h(k)==v for k,v in lock.items())
print('Đầu vào 178, C38/37/36/R2 9/11/19/32, khóa R2 8/8 mỗi tệp')
config=read(S/'config.json')
plan=read(W/'plan.json')
pre=read(F/'preflight.json')
fin=read(F/'finish.json')
assert pre['fp']==fin['fp']=='1a22b370c3d3ef92318b83edfdbf7b28e2cae205ab9135ba6b50c69e0fc58e8a'
assert pre['h']==fin['h']=='4fbae103170b37acb1c12f34b173f304b48e1ee9c0a312fed7542bc88ef3b1c6'
assert pre['threads']==1 and pre['cpu']==12 and pre['usage'][1]>=1224*1048576
src=(W/'candidate.py').read_text()
r2=(S/'evaluate1.py').read_text()
orig='\n'.join(ast.get_source_segment(r2,k) for k in ast.parse(r2).body if getattr(k,'name','') in 'allowed guard digest finite box register identity sight same tail gapcheck Episode fingerprint checkpoint detail angles_for'.split())
assert sha(orig.encode())==pre['original'] and sha(orig.replace('env.step(a)','env.step(self.choice)').encode())==pre['adapted']
assert orig.count('env.step(a)')==1
nodes={f.name:f for f in ast.walk(ast.parse(src)) if isinstance(f,ast.FunctionDef)}
tap=nodes['tap']
assert ast.unparse(tap.body[-1])=='return out'
assert [ast.unparse(x.func) for x in ast.walk(tap) if isinstance(x,ast.Call)].count('sample0')==1
assert not any(isinstance(x,ast.Name) and x.id in {'s','b','env','q','hist','certrow','r','events','t0'} for x in ast.walk(nodes['select']))
assert h(T/'proxy.py')=='dd0159c370baded626fc475e3994d80ad52375f230521eac726c104e165de68b'
print('R1 nguyên hash, so khối R2 trước và sau, tap trả out, select tách tham chiếu lịch sử')
def gap(p,q,box):
 m=3.77-max(map(abs,(*p,*q)))
 if not box:return m
 l,r,b,a=box
 def corner(z):return math.hypot(max(0,l-z[0],z[0]-r),max(0,b-z[1],z[1]-a))
 near=min(corner(p),corner(q))
 dx,dy=q[0]-p[0],q[1]-p[1]
 if dx or dy:
  for x in [l,r]:
   for y in [b,a]:
    frac=((x-p[0])*dx+(y-p[1])*dy)/(dx*dx+dy*dy)
    if 0<frac<1:near=min(near,math.hypot(p[0]+frac*dx-x,p[1]+frac*dy-y))
 return min(m,near-.23)
schedule=[['B',f'v35_{g}{j}',s] for g in 'io' for j in range(8) for s in ('empty','C1_top','C1_bottom','top','bottom')]
assert schedule==plan['schedule']==[x for x in config['schedule'] if x[0]=='B']
ref={e['id']:e for e in read(D/'episodes.json') if e['id'].startswith('B_')}
assert len(ref)==80 and min((e['gap'],i) for i,e in ref.items())==(.17913479459036147,'B_v35_o4_C1_top')
assert plan['top']=={i:e['gap'] for i,e in ref.items() if i.endswith('_top')} and len(plan['top'])==32
obs=jl(F/'extra.gz')
log=jl(F/'trace.gz')
hb=jl(D/'B_eval.jsonl')
events=jl(F/'events.jsonl')
his=(ev for ev in jl(D/'events.jsonl') if ev['arm']=='eval_B')
ev0=next(his)
assert ev0['policy']==fin['fp'] and ev0['std']==pre['std']
eps=list(jl(F/'episodes.jsonl'))
bounds=csvrows(E/'bounds.csv')
pairs=csvrows(F/'pairs.csv')
assert len(eps)==len(bounds)==len(pairs)==len(cert)==80
tot=prefix=tt=late=returns=collisions=oob=goals=zones=clean=over=0
err=0.
cells={}
loss={}
fail=[]
clear=[]
stats=[]
for epoch,((arm,k,g),e,b,row,cr) in enumerate(zip(schedule,eps,bounds,pairs,cert),1):
 available()
 i='_'.join([arm,k,g])
 assert i==e['id']==b['id']==row['id']==cr['id']
 r=next(a for a in config['validation'] if a['key']==k)
 old=ref[i]
 box=r['boxes'][g]
 goal=r['goal']
 assert r['noise']==['tick',*k.encode(),3516]
 rst=next(events)
 hr=next(his)
 assert eq(rst,{k:v for k,v in hr.items() if k not in ('arm','elapsed')})
 assert (rst['id'],rst['seed'],rst['pose'],rst['goal'],rst['bounds'],rst['epoch'],rst['zero'])==(i,3516,r['start'],goal,box,epoch,[0,0,0])
 base=[]
 for j in range(old['steps']):
  a=next(hb)
  ev=next(his)
  assert a[0]==ev['id']==i and ev['n']==j+1 and a[1]==10*(j+1)
  base.append(a)
 assert next(his)['id']==i
 assert min(v[13] for v in base)==old['gap']==float(row['B_gap'])
 xy=r['start'][:2]
 yaw=r['start'][2]
 prev=[0.,0.,0.]
 nxt=trig=zone=passed=adv=zero=firsthold=None
 joint=ret=contact=False
 lowest=post=float('inf')
 total=brake=angle=turn=0.
 run=longest=nt=0
 pieces=[]
 for j in range(1,e['steps']+1):
  q=next(log)
  who,ep,m,t0,x64,d,first,latch,sel,target,v,est,ticks=next(obs)
  assert next(events)==[i,j,10*(j-1),'B']
  assert (who,ep,m,t0)==(i,epoch,j,10*(j-1))
  assert len(q)==21 and q[0]==i and q[1]==10*j and q[19]==pre['std']
  x=base64.b64decode(x64,validate=True)
  xx=struct.unpack('<81f',x)
  assert min(xx[:73])>=0 and all(abs(z)<=1 for z in xx)
  assert sha(x)==q[2]==q[3] and sha(x[288:])==q[4]
  assert sha(x[:288])==rst['scan'] if j==1 else nxt==q[2]
  nxt=q[18]
  assert d==10*xx[72]
  assert eq(q[5],q[6]) and q[7]==[min(1.,max(-1.,z)) for z in q[6]]
  assert eq(q[8],[a*w for a,w in zip(q[7],[.25,.2,.8])])
  if trig is None:
   z=base[j-1]
   if d>.10:
    assert eq(q,z)
    prefix+=1
   else:
    trig=j
    assert eq(q[:9],z[:9]) and eq(q[19],z[19])
    assert j==int(cr['n'])==int(b['n'])==e['trigger']==int(row['n']) and t0==int(b['tick'])==int(cr['tick'])
    assert q[4]==cr['tail_sha']==b['tail_sha'] and q[2]==b['obs_sha'] and d==float(b['obs_m'])==float(cr['d_obs_m'])
    assert math.dist(xy,goal)==float(b['true_m'])
  assert first==(trig==j) and latch==(trig is not None)
  assert eq(sel,[0.,0.,0.] if latch else q[7]) and eq(target,[u*w for u,w in zip(sel,[.25,.2,.8])])
  assert len(ticks)==q[14]==len(q[17]) and min(z[-1] for z in ticks)==q[13]
  for tick,pos in zip(ticks,q[17]):
   t,vel,dist,hit,healthy,st,frac,c=tick
   nt+=1
   assert nt==t and healthy and 0<=frac<=1
   expected=[float(max(Z(str(a))-delta,min(Z(str(a))+delta,Z(str(w))))) for a,w,delta in zip(prev,target,[Z('.005'),Z('.005'),Z('.01')])]
   assert vel==expected
   length=math.dist(xy,pos)
   total+=length
   err=max(err,abs(gap(xy,pos,box)-c),abs(math.dist(pos,goal)-dist))
   pieces.append(c)
   lowest=min(lowest,c)
   if latch:
    post=min(post,c)
    if not any(vel) and zero is None:zero=t-t0+10*(j-trig)
    brake+=length
    angle+=abs(prev[2]+vel[2])*.005*frac
   contact|=hit
   if dist<=.15 and zone is None:zone=t
   good=dist<=.15 and Z(str(vel[0]))**2+Z(str(vel[1]))**2<=Z('.0009') and abs(vel[2])<=.05 and not hit
   run=run+1 if good else 0
   assert st==(t-run+1 if good else None)
   longest=max(longest,run)
   if run>=101 and firsthold is None:firsthold=t
   if box:
    rear=box[1]+.23
    if passed is None and pos[0]>rear:passed=(t,pos[0],dist)
    if passed:
     ret|=pos[0]<=rear
     if adv is None and pos[0]-passed[1]>=.25 and passed[2]-dist>=.25:adv=t
     if adv and dist<=.15:joint=True
   prev=[0.,0.,0.] if hit else vel
   xy=pos
  assert q[9]==ticks[-1][1] and q[10][:2]==xy and v==prev and q[20]==max(0,longest-1)
  turn+=abs(yaw-q[10][2])
  yaw=q[10][2]
  assert q[16]==(None if j<e['steps'] or e['reason']=='cutoff' else e['reason'])
  tot+=1
 assert next(events)['id']==i and trig is not None
 tt+=nt
 assert err<2e-12 and abs(total-e['path'])<2e-12 and turn==e['turn']
 assert lowest==e['gap']==float(row['H_gap']) and post==float(row['post_gap'])
 assert abs(statistics.mean(pieces)-float(row['mean_tick_gap']))<1e-14
 assert (zone,passed[0] if passed else None,adv,ret)==(e['zone'],e['pass_tick'],e['advance_tick'],e['returned'])
 assert bool(firsthold)==e['goal']==(e['reason']=='goal') and longest==int(row['longest_samples'])
 assert not firsthold or math.ceil(firsthold/10)==e['steps']
 assert contact==(e['reason']=='collision')
 valid=joint and not ret and lowest>=.10 and e['reason'] not in ('collision','OOB')
 assert valid==e['clean_zone']
 cells[k,g]=(bool(zone),valid,e['reason'])
 goals+=bool(firsthold)
 zones+=bool(zone)
 clean+=valid
 returns+=ret
 collisions+=contact
 oob+=e['reason']=='OOB'
 if lowest<old['gap']:loss[i]=lowest-old['gap']
 clear.append(lowest)
 ticks_since=nt-10*(trig-1)
 late+=int(not firsthold or ticks_since>140)
 bounded=bool(zero and zero<=int(b['base_zero_ticks']) and ticks_since/100<=float(b['base_commit_s']) and brake<=float(b['base_S_m']) and angle<=float(b['base_yaw_rad']) and post>=float(b['base_gap_left_m']))
 over+=not bounded
 assert str(bounded)==row['bounds_ok'] and abs(brake-float(row['post_path']))<1e-12
 if not (firsthold and zone and (not box or valid) and not ret and not contact and lowest>=.17913479459036147 and (i not in plan['top'] or lowest>=old['gap'])):fail.append(i)
 stats.append([zero,ticks_since,longest,post,brake])
assert next(log,None) is None and next(obs,None) is None and next(hb,None) is None and next(events,None) is None
assert next(his)['kind']=='eval_end' and next(his,None) is None
assert tot==fin['counts']['attempt']==fin['counts']['eval']<=24000 and tt==fin['ticks']<=240000
assert fin['counts']['cases']==80 and fin['start']<600 and fin['end']<1500
s=read(F/'summary.json')
assert s['reductions']==loss and s['min_gap'][0]==min(clear)
for k,v in dict(match_21=prefix,goal_hold=goals,zone=zones,H_clean_zone=clean,H_returned=returns,late=late,bounds_ok=80-over).items():assert s['checks'][k]==v
print('Lượt 80, action',tot,'tick',tt,'đủ 21 trường',prefix,'kích hoạt 80, goal',goals,'zone',zones,'clean_zone',clean,'quay lại',returns,'collision',collisions,'OOB',oob)
print('Sai số lớn nhất khi đối soát từ tọa độ float',err,'min',min(clear),'giảm',loss,'trễ',late,'ngoài cận',over)
print('Khoảng tick phanh, tick đến commit, mẫu hold, gap sau, quãng sau',[(min(v),max(v)) for v in zip(*stats)])
for group in 'io':
 for level,pre in [('C1','C1_'),('easy','')]:
  tag=group+level
  keys=[f'v35_{group}{j}' for j in range(8)]
  blank=sum(cells[k,'empty'][0] for k in keys)
  top={k for k in keys if cells[k,pre+'top'][1]}
  bottom={k for k in keys if cells[k,pre+'bottom'][1]}
  bad=sum(cells[k,g][2] in ('collision','OOB') for k in keys for g in ['empty',pre+'top',pre+'bottom'])
  status=blank==len(top)==8 and len(top&bottom)>=6 and not bad
  if not status:fail.append(tag)
  group_record=s['groups'][tag]
  assert group_record['ok']==status and group_record['both']==sorted(top&bottom)
  print(tag,blank,len(top),len(bottom),len(top&bottom),bad,status)
measurements=list(jl(F/'usage_freeze.jsonl'))
meter=list(jl(F/'meter.jsonl'))
assert len(meter)==81
for num,point in enumerate(meter):
 assert point['done']==num and point['n']==sum(q['steps'] for q in eps[:num]) and point['eta']<1495 and point['bytes']<80*1048576
 assert point['left']==300*(80-num) and point['extra']<32*1048576
 assert point['n']-(meter[num-1]['n'] if num else 0)<=300
allm=measurements+[r['m'] for r in meter]
assert all(r[1]>=1184*1048576 and r[2]>=10000 and r[3]<1500*1048576 and max(r[4:6])<80*1048576 for r in allm)
print('Đầu giám sát',measurements[0][0],'khoảng lớn nhất',max(b[0]-a[0] for a,b in zip(measurements,measurements[1:])),'RSS mẫu lớn nhất',max(r[3] for r in allm),'đĩa trống nhỏ nhất',min(r[1] for r in allm),'inode',min(r[2] for r in allm))
for root,ls in read(F/'scope.json')['roots'].items():assert sorted(f.name for f in Path(root).iterdir())==ls
assert h(F/'manifest.sha256')==sys.argv[1]
available()
verdict='NOT_SUPPORTED_IN_THIS_SAMPLE' if fail else 'SUPPORTED_IN_THIS_SAMPLE'
assert s['verdict']==verdict
print('Thiếu tiêu chí',fail,'Kết luận',verdict)

