"""Đọc tuần tự log, xuất JSON ra stdout. Không nạp mã thực nghiệm."""
from pathlib import Path
import math,json,hashlib,sys,struct,itertools,bisect
from collections import Counter,defaultdict
from decimal import Decimal,getcontext
from functools import lru_cache
getcontext().prec=160
R=Path(__file__).resolve().parent.parent
def unique(p):
 d=dict(p)
 assert len(d)==len(p)
 return d
def parse(s):
 return json.loads(s,object_pairs_hook=unique,parse_constant=lambda x:1/0)
def read(p):
 assert p.resolve(strict=True)==p and p.is_relative_to(R)
 return parse(p.read_bytes())
def stream(p):
 assert p.resolve(strict=True)==p and p.is_relative_to(R)
 with p.open('rb') as f:
  for line in f: yield parse(line)
cfg=read(Path(__file__).resolve().with_name('config.json'))
P=R/'evidence'/('PPO-C2-02-R1-'+cfg['pilot'])/'P1_2'
F=R/'evidence'/('PPO-C2-04-R2-'+cfg['R2'])
parts=['progress','time','clearance','smooth','terminal']
V=[.25,.2,.8]
ids=['E%02d'%i for i in range(16)]
arms='ABC'
issues=[]
def check(test,*details):
 if not test: issues.append(details)
def cmp(x,y,label):
 check(x==y,label,[k for k in sorted(set(x)|set(y)) if k not in y or k not in x or x[k]!=y[k]])
def mean(v):
 return math.fsum(v)/len(v) if v else None
def xy(v):return math.hypot(*v[:2])
def phi(o):return math.atan2(o[73],o[74])
def wrap(a):return math.remainder(a,math.tau)
@lru_cache(8192)
def speed(x,y,w):
 fast=(Decimal(str(x))**2+Decimal(str(y))**2)>Decimal('.0009')
 return int(fast)+2*int(abs(w)>.05)
def slow(v):return speed(*v)==0
def rev(x,y):return [a*b<0 for a,b in zip(x,y)]
def runs(arr):
 return [[g[0],g[-1]] for i,h in itertools.groupby(enumerate(arr),lambda z:z[1]-z[0]) if (g:=[p[1] for p in h])]
def span(r):return max([b-a for a,b in r],default=0)
def velocity(vs):
 n=len(vs)
 counts=Counter(speed(*v) for v in vs)
 return dict(n=n,classes=[counts[i] for i in range(4)],
  axis_over=[sum(abs(v[i])>u for v in vs) for i,u in enumerate([.03,.03,.05])],
  vector_only=sum(max(map(abs,v[:2]))<=.03 and speed(*v)%2 for v in vs),
  abs_mean=[mean([abs(v[i]) for v in vs]) for i in range(3)],xy_mean=mean([xy(v) for v in vs]))
def summary(rows,c):
 z=rows[-1]
 n=len(rows)
 ev=[e for x in rows for e in x['events']]
 ent=[e for e in ev if e['entry']]
 end=z['info']['reason'] or 'COLLECTION_CUTOFF'
 yaw=[c['pose'][2]]+[x['pose'][2] for x in rows]
 return dict(case=c['id'],end=end,episode_complete=end!='COLLECTION_CUTOFF',censored=end=='COLLECTION_CUTOFF',
  length=n,seconds=n*.1,parts={k:math.fsum(x['info']['parts'][k] for x in rows) for k in parts},
  return_to_date=math.fsum(x['info']['raw'] for x in rows),initial=c['d'],minimum=z['minimum'],final=z['distance'],
  progress=c['d']-z['distance'],path=z['path'],turn=sum(abs(a-b) for a,b in zip(yaw,yaw[1:])),
  ratio=z['lateral']/z['path'] if z['path'] else None,aligned=z['aligned'],
  clipping=[sum(abs(x['raw'][i])>1 for x in rows)/n for i in range(3)],
  clip_any=sum(max(map(abs,x['raw']))>1 for x in rows)/n,measured_sat=[a/n for a in z['saturation']],
  issued_sat=[sum(abs(x['issued'][i])>=V[i] for x in rows)/n for i in range(3)],
  entries=ent,reentries=max(len(ent)-1,0),longest_s=z['longest']*.01,lost=[e for e in ev if e['lost']],holds=[e for e in ev if e['kind']])
# Kiểm tra từng thành phần và nhóm quyết định theo trạng thái đầu bước, sự kiện trong bước.
bins=cfg['bins_m']
bydist=defaultdict(lambda:defaultdict(list))
rewards=defaultdict(lambda:defaultdict(list))
zonevec=defaultdict(lambda:defaultdict(list))
reward_err=Counter()
masks=defaultdict(Counter)
def analyze(rows,c,group):
 prev=[0.,0.,0.]
 d=float(sum((Decimal(str(a))-Decimal(str(b)))**2 for a,b in zip(c['pose'],c['goal'])).sqrt())
 init_delta=d-c['d']
 bad=['xa']
 inside=[]; good=[]; ent=[]; leave=[]; losses=Counter(); count=Counter()
 starts=[]; stops=[]; seen=False
 longest=0; start=None
 for i,x in enumerate(rows):
  t0=10*i
  assert x['tick']==t0+10 and x['health'] and x['case']==c['id'] and x['seed']==c['noise']
  est=10*x['obs'][72]
  in0='xa' not in bad
  if group!='train':
   assert x['d0']==d and x['bad0']==bad and x['d_hat']==est and x['mask']==(est<=.15)
  v=x['v']; u=x['issued']; tar=x['target']
  assert v==u
  masks[group][str(int(in0))+str(int(est<=.15))]+=1
  for k,val in [('d',d),('d_hat',est)]:
   bydist[group][(k,bisect.bisect_left(bins,val))].append((x['case'],x.get('target_before',tar),tar,u,v))
  if in0:
   for k in ['target','issued','v','measured']:zonevec[group][k].append(x[k])
   if slow(tar):starts.append(i+1)
   if slow(u):stops.append(i+1)
  I=x['info']; r=I['parts']
  assert I['raw']==math.fsum(r.values()) and set(r)==set(parts)
  clear=max(0.,8*min(x['next_obs'][:72])-.23)
  expected=[min(1.,max(-1.,2*(d-x['distance']))),-.1*.1,-.2*max(0.,(.3-clear)/.3),
            max(-1.,-.05*sum(((a-b)/s)**2 for a,b,s in zip(u,prev,V))),{'collision':-15.,'goal':15.,'stuck':-3.}.get(I['reason'],0.)]
  for k,y in zip(parts,expected):
   delta=abs(r[k]-y)
   reward_err[k]=max(reward_err[k],delta)
   check(delta<=(2e-7 if k=='clearance' else 1e-12),'reward',group,c['id'],i+1,k,delta)
  tags=['all','post_inside' if in0 else ('outside_again' if seen else 'before')]
  if in0:
   tags+=['slowing_both' if xy(v)<xy(prev) and abs(v[2])<abs(prev[2]) else 'other_motion']
   if slow(tar):tags+=['target_slow']
   if slow(v):tags+=['end_slow']
   if not I['reason']:tags+=['inside_no_terminal']
   if xy(v)<xy(prev):tags+=['slowing_xy']
   if abs(v[2])<abs(prev[2]):tags+=['slowing_yaw']
   if slow(tar) and slow(v):tags+=['small_and_end_slow']
  events={e['t']:e for e in x['events']}
  assert len(events)==len(x['events']) and all(t0<t<=t0+10 for t in events)
  for t in range(t0+1,t0+11):
   if t in events:
    e=events[t]; b=e['bad']
    assert b!=bad and e['entry']==('xa' in bad and 'xa' not in b) and e['lost']==(not bad and bool(b))
    if e['entry']:
     if not seen and i>0:
      prevrow=rows[i-1]
      ri0=prevrow['info'];rp=ri0['parts']
      rewards[group]['just_before'].append((c['id'],*[rp[p] for p in parts],math.fsum(rp[p] for p in parts[:-1]),ri0['raw'],*prevrow.get('gae',[])))
     ent.append(t);tags.append('entry' if seen else 'first_entry');seen=True
    if 'xa' not in bad and 'xa' in b:leave.append(t)
    if e['lost']:losses['+'.join(b)]+=1;tags.append('lost')
    if not b:tags.append('hold_start')
    bad=b
   if 'xa' not in bad:
    inside.append(t)
    count[int('nhanh' in bad)+2*int('quay' in bad)]+=1
   if bad:start=None
   else:
    good.append(t); tags.append('any_hold')
    if start is None:start=t
    longest=max(longest,t-start)
   if group!='train':
    h=x['ticks'][t-t0-1]
    assert h['t']==t and bad==h['bad'] and h['hold']==start and h['span']==(t-start if start else 0)
    assert not h['contact'] and h['healthy'] and (Decimal(h['d'])<=Decimal('.15'))==('xa' not in bad)
    assert speed(*h['issued'])==int('nhanh' in bad)+2*int('quay' in bad)
  assert x['bad']==bad and x['hold']==start and x['longest']==longest and x['entries']==len(ent)
  if ent and t0//10==(ent[0]-1)//10+1:tags.append('just_after')
  if start is not None and start<=t0:tags.append('hold_full')
  if I['reason']:tags.append(I['reason'])
  elif i==len(rows)-1:tags.append('cut')
  for k in dict.fromkeys(tags):
   rewards[group][k].append((c['id'],*[r[p] for p in parts],math.fsum(r[p] for p in parts[:-1]),I['raw'],*x.get('gae',[])))
  prev=v;d=x['distance']
 ri=runs(inside);rg=runs(good)
 assert span(rg)==longest and len(ent)==len(ri)
 return dict(case=c['id'],initial_delta=init_delta,steps=len(rows),end=I['reason'] or 'cut',entries=ent,exits=leave,zone_runs=ri,zone_ticks=len(inside),
  zone_span=span(ri),opportunity=span(ri)>=100,slow_runs=rg,slow_ticks=len(good),longest=longest,
  open_zone='xa' not in bad,open_hold=start is not None,losses=losses,classes=[count[i] for i in range(4)],
  target_runs=runs(starts),issued_runs=runs(stops),bonus=sum(x['info']['parts']['terminal']==15 for x in rows))
def aggregate_diag(ds):
 return dict(cases=len(ds),steps=sum(d['steps'] for d in ds),ends=Counter(d['end'] for d in ds),
  entered=sum(bool(d['entries']) for d in ds),entries=sum(len(d['entries']) for d in ds),
  exits=sum(len(d['exits']) for d in ds),opportunity=sum(d['opportunity'] for d in ds),
  long_visits=sum(b-a>=100 for d in ds for a,b in d['zone_runs']),
  remaining100=sum(bool(d['entries']) and d['steps']*10-d['entries'][0]>=100 for d in ds),
  zone_ticks=sum(d['zone_ticks'] for d in ds),zone_intervals=sum(b-a for d in ds for a,b in d['zone_runs']),
  any_slow=sum(bool(d['slow_ticks']) for d in ds),positive_span=sum(d['longest']>0 for d in ds),
  holds=sum(len(d['slow_runs']) for d in ds),intervals=sum(b-a for d in ds for a,b in d['slow_runs']),
  slow_ticks=sum(d['slow_ticks'] for d in ds),longest=max((d['longest'] for d in ds),default=None),
  target_series=Counter(str(b-a+1) for d in ds for a,b in d['target_runs']),issued_series=Counter(str(b-a+1) for d in ds for a,b in d['issued_runs']),
  losses=sum((d['losses'] for d in ds),Counter()),classes=[sum(d['classes'][i] for d in ds) for i in range(4)],
  open_zone=sum(d['open_zone'] for d in ds),open_hold=sum(d['open_hold'] for d in ds),
  success_span=sum(d['longest']>=100 for d in ds),bonus=sum(d['bonus'] for d in ds))

# Từng chu kỳ độc lập, GAE trên phần thưởng float32 và giá trị bootstrap đã ghi.
def fp(x):return struct.unpack('f',struct.pack('f',x))[0]
def train():
 eps=list(stream(P/'episodes.jsonl'))
 used={e['case'] for e in eps}
 cases={c['id']:c for c in stream(P/'train.jsonl') if c['id'] in used}
 assert len(cases)==len(eps)
 it=stream(P/'train_steps.jsonl')
 ds=[]; cy=[]; adam=0; errors=[0.,0.,0.]
 for n,log in enumerate(stream(P/'cycles.jsonl'),1):
  assert log['cycle']==n and log['adam']-adam==len(log['grad_norm_after_clip'])>0
  block=list(itertools.islice(it,1024))
  ga=read(P/('gae%02d.json'%n))
  assert len(block)==len(ga['data'])==1024 and not ga['done'] and block[0]['tick']==10
  value=fp(ga['last']); acc=0.
  for j in reversed(range(1024)):
   x=block[j];g=ga['data'][j]
   assert x['step']==(n-1)*1024+j+1 and x['cycle']==n and not x['trunc']
   assert x['stage']==('S0' if n<=10 else 'S1')
   if x['term']:value=acc=0.
   r=fp(x['info']['raw'])
   delta=fp(fp(r+fp(fp(.995)*value))-x['value'])
   acc=fp(delta+fp(fp(.995*.95)*acc))
   value=x['value']
   for k,(a,b) in enumerate(zip([r,acc,fp(acc+value)],g,strict=True)):
    errors[k]=max(errors[k],abs(a-b))
    check(math.isclose(a,b,rel_tol=1e-6,abs_tol=2e-6),'GAE',n,j,k,a,b)
   x['gae']=g
  for key,h in itertools.groupby(block,lambda x:x['case']):
   rows=list(h); c=cases[key];e=eps[len(ds)]
   cmp(dict(cycle=n,**summary(rows,c)),e,'episode '+key)
   assert rows[-1]['term']==e['episode_complete']
   d=analyze(rows,c,'train')
   ds.append(dict(cycle=n,stage=rows[0]['stage'],first_step=rows[0]['step'],last_step=rows[-1]['step'],**d))
  cy.append(dict(cycle=n,adam_delta=log['adam']-adam,std=log['metrics']['train/std'],bootstrap=ga['last'],done=ga['done']))
  adam=log['adam']
 assert len(cy)==50 and next(it,None) is None and len(ds)==len(eps)
 cuts={'all':ds,'S0':[d for d in ds if d['stage']=='S0'],'S1':[d for d in ds if d['stage']=='S1'],
       'last10':[d for d in ds if d['cycle']>40],'cut':[d for d in ds if d['end']=='cut'],'terminal':[d for d in ds if d['end']!='cut']}
 return dict(episodes=ds,cycles=cy,adam=adam,gae_max_error=errors,summary={k:aggregate_diag(v) for k,v in cuts.items()})
training=train()
cases={c['id']:c for c in read(P/'eval.json') if c['id'] in ids}
pilot=defaultdict(list)
for x in stream(P/'eval_steps.jsonl'):
 if x['arm']=='Final' and x['case'] in cases:
  pilot[x['case']].append({k:v for k,v in x.items() if k not in ('arm','step','attempt')})
gold={x['case']:x for x in read(P/'results.json') if x['arm']=='Final' and x['case'] in cases}
match=read(F/'A_match.json')
check(match==dict(n=sum(map(len,pilot.values())),score=read(P/'scores.json')['arms']['Final'],exact=True),'A_match')
results=read(F/'results.json')
assert len(results)==48
groups=defaultdict(list)
for n,x in enumerate(stream(F/'steps.jsonl'),1):
 key=x['arm']+x['case']
 assert x['n']==n and x['i']==len(groups[key])+1 and x['attempt']==arms.index(x['arm'])*16+ids.index(x['case'])+1
 groups[key].append(x)
assert len(groups)==48
def calc(rows,mode,lo,hi):
 r=[x for x in rows if mode=='all' or mode=='zone' and 'xa' not in x['bad0'] or mode=='mask' and x['mask'] or mode=='common' and lo<=x['i']<=hi]
 ticks=[h for x in (rows if mode=='zone' else r) for h in x['ticks'] if mode!='zone' or 'xa' not in h['bad']]
 pairs=[(x,y) for x,y in zip(r,r[1:]) if x['i']+1==y['i']]
 ts={h['t']:h for h in ticks}
 tr=runs([t for t,h in ts.items() if slow(h['issued'])])
 gr=runs([t for t,h in ts.items() if not h['bad']])
 cross=large=cross_large=0
 for start,end in tr:
  seq=[ts[t]['issued'] for t in range(start-1,end+2) if t in ts]
  flip=any(min(a)<0<max(a) for a in zip(*seq))
  big=all(not slow(rows[(t-1)//10]['target']) for t in range(start,end+1))
  cross+=flip;large+=big;cross_large+=flip and big
 tv=velocity([h['issued'] for h in ticks])
 z=dict(tick_axis_over=tv['axis_over'],tick_vector_only=tv['vector_only'],dec=len(r),ticks=len(ticks),pairs=len(pairs),tick_slow=sum(b-a+1 for a,b in tr),
   tick_classes=tv['classes'],
   path=math.fsum(h['path']-(rows[(h['t']-2)//10]['ticks'][(h['t']-2)%10]['path'] if h['t']>1 else 0) for h in ticks),
   slow_runs=len(tr),flip_runs=cross,no_small_runs=large,flip_no_small=cross_large,hold_max=span(gr),hold_ticks=sum(b-a+1 for a,b in gr))
 for k in ['target_before','target','issued','v']:
  seq=[x[k] for x in r]
  w=velocity(seq)
  z[k+'_slow']=w['classes'][0]
  z[k+'_classes']=w['classes']
  z[k+'_rev']=[sum(x[k][j]*y[k][j]<0 for x,y in pairs) for j in range(3)]
  z[k+'_sum_abs']=[math.fsum(abs(v[j]) for v in seq) for j in range(3)]
  z[k+'_sum_xy']=math.fsum(xy(v) for v in seq)
  z[k+'_max_series']=max([b-a+1 for a,b in runs([x['i'] for x in r if slow(x[k])])],default=0)
 for k in ['obs','actor_obs']:
  z[k+'_rad']=math.fsum(abs(wrap(phi(y[k])-phi(x[k]))) for x,y in pairs)
 return z
def combine(seq):
 out={}
 for k,v in seq[0].items():
  vals=[d[k] for d in seq]
  if k.endswith('_max_series') or k=='hold_max':out[k]=max(vals)
  elif isinstance(v,list):out[k]=[sum(a) for a in zip(*vals)]
  else:out[k]=sum(vals)
 return out
modes=['all','zone','mask','common']
out={}
maxpath=0
for c in ids:
 A=groups['A'+c]
 lo=next(x['i'] for x in A if x['mask'])
 hi=min(len(groups[a+c]) for a in arms)
 assert lo<=hi
 prior=next(line for line in cfg['prior_rows'] if line.startswith('| '+c+' |'))
 fields=[s.strip() for s in prior.split('|')[1:-1]]
 for a in arms:
  key=a+c
  rows=groups[key]
  before=len(issues)
  diag=analyze(rows,cases[c],a)
  z=summary(rows,cases[c])
  ticks=[h for x in rows for h in x['ticks']]
  assert len(ticks)==len(rows)*10 and rows[-1]['censored']==z['censored']
  prev=cases[c]['pose'];path=0.
  for h in ticks:
   path+=math.dist(h['q'][:2],prev[:2]);prev=h['q']
   maxpath=max(maxpath,abs(path-h['path']))
  check(path==z['path'],key,'path')
  m0=next((x['i']-1)*10 for x in rows if x['mask'])
  eff=next(((x['i']-1)*10 for x in rows if x['effective']),None)
  prefix=None if a=='A' else (eff//10 if eff!=None else len(rows))
  for i,x in enumerate(rows):
   if a=='A' or i<prefix:
    base=pilot[c][i] if a=='A' else A[i]
    check(all(x[k]==base[k] for k in pilot[c][0]),key,'prefix/Final',i+1)
  if a=='A':
   check(len(rows)==len(pilot[c]),key,'length')
   cmp(z,{k:v for k,v in gold[c].items() if k not in ('arm','attempt','reset_s','inference_s','env_s','elapsed','cpu','peak_kib','free','clock')},key+' Final')
  cmp(dict(arm=a,prefix=prefix,**z),results[arms.index(a)*16+ids.index(c)],key+' results')
  length,end,sec=fields[3+arms.index(a)].split()
  check([len(rows),z['end'],diag['longest'],diag['entries'][0],m0]==[int(length),{'S':'stuck','K':'COLLECTION_CUTOFF'}[end],round(100*float(sec.replace(',','.'))),int(fields[1]),int(fields[2])],key,'R2 report')
  out[key]=dict(arm=a,case=c,terminal=diag['end'],length=len(rows),enter=diag['entries'],exit=diag['exits'],longest=diag['longest'],
   path=path,mask0=m0,effective0=eff,prefix=prefix,common_bounds=[lo,hi],check_errors=len(issues)-before,diagnostics=diag,
   **{k:calc(rows,k,lo,hi) for k in modes})
totals={}
for a in arms:
 v=[out[a+c] for c in ids]
 totals[a]=dict(enter=sum(len(r['enter']) for r in v),exit=sum(len(r['exit']) for r in v),
  entered=sum(bool(r['enter']) for r in v),path=math.fsum(r['path'] for r in v),longest=max(r['longest'] for r in v),diagnostics=aggregate_diag([r['diagnostics'] for r in v]),terminal=Counter(r['terminal'] for r in v),
  wins=sum(r['terminal']=='goal' and out['A'+r['case']]['terminal']!='goal' for r in v),
  losses=sum(r['terminal']!='goal' and out['A'+r['case']]['terminal']=='goal' for r in v),
  cut=[r['case'] for r in v if r['terminal']=='cut'],prefix=sum(r['prefix'] or 0 for r in v),
  no_E09=combine([r['common'] for r in v if r['case']!='E09']),**{k:combine([r[k] for r in v]) for k in modes})

def distances(g):
 table=[]
 for k in ['d','d_hat']:
  for i,lim in enumerate(bins+[None]):
   seq=bydist[g][k,i]
   table.append(dict(source=k,upper_m=lim,n=len(seq),cases=len(set(z[0] for z in seq)),
     **{name:velocity([z[j] for z in seq]) for j,name in enumerate(['target_before','target','issued','v'],1)}))
  assert sum(row['n'] for row in table if row['source']==k)==sum(masks[g].values())
 return table
def reward_table(g):
 out={}
 for k,seq in rewards[g].items():
  cols=parts+['nonterminal_sum','raw']+(['buffer_reward','advantage','return'] if g=='train' else [])
  out[k]=dict(n=len(seq),cases=len(set(r[0] for r in seq)),mean={s:mean(t) for s,t in zip(cols,list(zip(*seq))[1:],strict=True)},
              sum_raw=math.fsum(t[7] for t in seq),positive_raw=sum(t[7]>0 for t in seq))
 return out
def trace(a):
 rows=groups[a+'E09'];lo,hi=out[a+'E09']['common_bounds']
 data=[]
 for x in rows[lo-1:]:
  i=x['i']
  p=rows[i-2]['pose']; est=rows[i-2]['estimate']
  goal=cases['E09']['goal']
  angle=phi(x['obs'])
  bearing=wrap(math.atan2(goal[1]-p[1],goal[0]-p[0])-p[2])
  data.append(dict(i=i,common=i<=hi,p0=p,d=x['d0'],d_hat=x['d_hat'],estimate0=est,true_bearing=bearing,
   obs=angle,actor=phi(x['actor_obs']),err=wrap(angle-bearing),before=x['target_before'],target=x['target'],issued=x['issued'],
   ticks=sum(not h['bad'] for h in x['ticks']),end_pose=x['pose'],events=x['events']))
 return data
data=dict(units=dict(distance='m',time='tick 0.01 s, 10 tick/quyết định',v='m/s, m/s, rad/s',angle='rad',reward='đơn vị R1',
 classes=['đủ chậm','chỉ tịnh tiến vượt','chỉ quay vượt','cả hai vượt'],bins='[0,b1], (bi,bj], null là cận vô hạn',
 missing='null nếu thiếu trung bình, nhóm sự kiện không xuất hiện có 0 mẫu',mask='hai bit vùng thật đầu bước và vùng ước lượng'),
 cases=out,totals=totals,train=training,diagnosis={g:dict(bins=distances(g),reward=reward_table(g),mask=masks[g],
  zone={k:velocity(v) for k,v in zonevec[g].items()}) for g in ['train',*arms]},
 E09=dict(goal=cases['E09']['goal'],**{a:trace(a) for a in arms}),
 checks=dict(differences=issues,max_reward_error=reward_err,max_path_error=maxpath,Final_steps=match['n'],Final_score=match['score']))
s=json.dumps(data,ensure_ascii=False,sort_keys=True,allow_nan=False,separators=(',',':'))
assert json.dumps(parse(s),ensure_ascii=False,sort_keys=True,allow_nan=False,separators=(',',':'))==s
sys.stdout.buffer.write(s.encode())
