from pins import *
from collections import Counter,defaultdict
import csv,math,statistics as st,itertools
from math import dist,hypot
from decimal import Decimal as Dec
def lines(f):
 with f.open() as src:
  for line in src:yield json.loads(line)
def csvread(f):return list(csv.DictReader((V/f).open()))
def table(f,rows):
 with (D/f).open('x',newline='') as fp:
  w=csv.DictWriter(fp,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
def save(f,d):
 with (D/f).open('x') as fp:fp.write(enc(d))
def stats(x):
 x=list(x)
 return [len(x),min(x),st.median(x),st.mean(x),max(x)] if x else []
def close(a,b):return abs(a-b)<2e-12
def speed(v):return hypot(*v[:2])
def cond(v):return ('T' if sum(Dec(str(w))**2 for w in v[:2])>Dec('.0009') else '')+('Y' if abs(v[2])>.05 else '')
def gap(u,v,box):
 wall=3.77-max(map(abs,u+v))
 if not box:return wall
 l,r,b,t=box
 def edge(x,y):return hypot(max(0,l-x,x-r),max(0,b-y,y-t))
 h=min(edge(*u),edge(*v))
 x,y=u;dx,dy=v[0]-x,v[1]-y
 if dx or dy:
  for a,c in itertools.product((l,r),(b,t)):
   s=((a-x)*dx+(c-y)*dy)/(dx*dx+dy*dy)
   if 0<s<1:h=min(h,hypot(x+s*dx-a,y+s*dy-c))
 return min(wall,h-.23)
def runs(flags):
 n=0
 for ok,g in itertools.groupby(flags):
  size=len(list(g))
  if ok:yield (n,n+size-1)
  n+=size
def longest(flags):return max((b-a+1 for a,b in runs(flags)),default=0)
def stuck(xy,ds,i):
 if i<100 or ds[i-100]-ds[i]>=.1:return False
 w=xy[i-100:i+1]
 return all(dist(u,v)<.1 for u,v in itertools.combinations(w,2))
def action_metrics(acts):
 o=dict(n=len(acts))
 if not acts:return o
 for name,col in [('target',8),('issued',9),('measured',11)]:
  vs=[x[col] for x in acts]
  o[name+'_v']=st.mean(map(speed,vs));o[name+'_w']=st.mean(abs(v[2]) for v in vs)
  cc=[cond(v) for v in vs]
  for c in ('','T','Y','TY'):o[name+'_'+(c or 'ok')]=cc.count(c)
  o[name+'_run']=longest(not c for c in cc)
  for j,label in enumerate('xyw'):o[name+'_flip_'+label]=sum(u[col][j]*v[col][j]<0 and u[1]+10==v[1] for u,v in zip(acts,acts[1:]))
 o['pairs']=sum(u[1]+10==v[1] for u,v in zip(acts,acts[1:]))
 for name,pred in dict(limited=lambda x:dist(x[8],x[9])>1e-10,limited_xy=lambda x:dist(x[8][:2],x[9][:2])>1e-10,limited_w=lambda x:abs(x[8][2]-x[9][2])>1e-10,ok_both=lambda x:not cond(x[8]) and not cond(x[9]),opposed=lambda x:sum(a*b for a,b in zip(x[8][:2],x[9][:2]))<0,clipped=lambda x:x[6]!=x[7]).items():o[name]=sum(pred(x) for x in acts)
 for j,n in enumerate('xyw'):
  o['sat_'+n]=sum(abs(abs(x[9][j]-prev[x[1]][j])-(.05,.05,.1)[j])<1e-10 for x in acts)
 for lag in range(4):
  rows=[(x[8],y[9]) for x,y in zip(acts,acts[lag:]) if y[1]-x[1]==10*lag and x[1]<=acts[-1][1]-30]
  if rows:
   o['lag_xy'+str(lag)]=st.mean(dist(a[:2],b[:2]) for a,b in rows)
   o['lag_w'+str(lag)]=st.mean(abs(a[2]-b[2]) for a,b in rows)
 for j,f in enumerate(['progress','time','clearance','smooth','terminal']):o[f]=sum(x[12][j] for x in acts)
 return o
p=read(U/'config.json');summ=read(V/'summary.json');res=read(V/'results.json');freeze=read(V/'freeze.json')
old=R/'evidence/PPO-C2-35-R1-2c23bacee697a4518d911d6ab14d66ed'
eps=read(V/'episodes.json');ov=read(V/'overlap.json');mon=list(lines(V/'monitor.jsonl'))
assert freeze['job']==os.environ['K'] and mon[-1]['actions']==37162 and res['levels']==summ['levels'] and res['B_primary']
keys={u['key']:u for u in p['validation']}; assert len(keys)==16
assert p['order']==['empty','C1_top','C1_bottom','top','bottom'] and p['schedule']==[[a,k,g] for k in keys for g in p['order'] for a in 'AB']
per=csvread('per_key.csv');dif=csvread('differences.csv');assert len(per)==len(eps)==160 and len(dif)==80
nold=0
for a in 'AB':
 c=Counter()
 with (V/(a+'_eval.jsonl')).open('rb') as f:
  for l in (old/(a+'_eval.jsonl')).open('rb'):
   assert f.readline()==l
   c[json.loads(l)[0]]+=1;nold+=1
 assert c==ov['traces'][a]['steps']
def core(d):
 for x in lines(d/'events.jsonl'):
  if x['kind'] in ('reset','inference','episode'):
   x.pop('elapsed');yield x
w=core(V);oc=Counter()
for x in core(old):assert x==next(w);oc[x['kind']]+=1
assert nold==1610 and oc==ov['events'] and not ov['event_difference']
tr={a:lines(V/(a+'_eval.jsonl')) for a in 'AB'}
ev=lines(V/'events.jsonl')
for a in 'AB':
 x=next(ev);assert x['kind']=='eval_start' and x['policy']==summ['fps'][a] and x['sha']==read(D/'inputs.json')['files'][str(Y/(a+'.zip'))]
other=sorted((r for r in eps if r['id'][0]=='B'),key=lambda r:(r['hold'],r['id']))[39]['id'][2:]
rows=[];attempts=[];zones=[];cases=[];am={};bands=defaultdict(list);margins=[]
for (a,k,g),r,pr in zip(p['schedule'],eps,per):
 name='_'.join((a,k,g));q=keys[k];goal=q['goal'];box=q['boxes'][g];start=q['start'][:2]
 assert r['id']==name and r['group']==g and (pr['key'],pr['policy'],pr['scene'])==(k,a,g)
 e=next(ev);assert e['kind']=='reset' and e['id']==name and e['pose']==q['start'] and e['goal']==goal and e['bounds']==box and e['seed']==q['seed']==3516
 n=r['steps'];end=n*10;z=r['zone'];assert 0<z<=end<=3000 and not r['censored']
 diag=dict(r['diag']);assert len(diag)==len(r['diag']) and list(diag)==sorted(diag) and diag[0]==['xa']
 tick=[];points=[start];ds=[dist(start,goal)];xy=[start];action_d=[ds[0]];acts=[];prev={};path=0;h=None;best=0;chain=0;first100=None
 cross=advance=joint=None;returned=False
 for i in range(1,n+1):
  e=next(ev);assert e['kind']=='inference' and e['n']==i and e['id']==name
  x=next(tr[a]);assert len(x)==21 and x[0]==name and x[1]==i*10 and x[2]==x[3] and (not h or h==x[2])
  h=x[18];assert x[5]==x[6] and x[7]==[min(1,max(-1,v)) for v in x[6]] and x[8]==[u*v for u,v in zip(x[7],[.25,.20,.80])]
  assert x[14]==len(x[17])==10 and x[15]==1 and x[17][-1]==x[10][:2]
  prev[i*10]=acts[-1][9] if acts else [0,0,0]
  assert all(abs(v-u)<=l+1e-12 and abs(v-u)<=abs(t-u)+1e-12 and (v-u)*(t-u)>=-1e-14 and (close(v,t) or close(abs(v-u),l)) for u,v,t,l in zip(prev[i*10],x[9],x[8],[.05,.05,.10]))
  acts.append(x);gaps=[]
  for v in x[17]:
   j=len(points);u=points[-1];points.append(v);path+=dist(u,v);gaps.append(gap(u,v,box))
   d=dist(v,goal);ds.append(d)
   bad=diag.get(j,tick[-1] if tick else diag[0]);tick.append(bad)
   assert set(bad)<=set(['xa','nhanh','quay']) and ('xa' in bad)==(d>.15) and abs(d-.15)>1e-13 and max(map(abs,v))<4
   if box:
    rear=box[1]+.23
    if not cross and v[0]>rear:cross=j
    if cross:
     returned|=v[0]<=rear
     if not advance and v[0]-points[cross][0]>=.25 and ds[cross]-d>=.25:advance=j
     if advance and not joint and d<=.15:joint=j
   chain=0 if bad else chain+1;best=max(best,chain-1)
   if chain>=101 and not first100:first100=j
  assert best==x[20] and close(min(gaps),x[13]) and x[13]>0
  assert cond(x[9])==('T' if 'nhanh' in bad else '')+('Y' if 'quay' in bad else '')
  xy.append(v);action_d.append(d)
  reason='goal' if first100 else 'stuck' if stuck(xy,action_d,i) else None
  assert reason==x[16]==(r['reason'] if i==n else None)
  assert close(x[12][0],2*(action_d[-2]-d)) and close(x[12][1],-.01) and x[12][4]=={'goal':15,'stuck':-3,None:0}[reason]
 e=next(ev);assert e['kind']=='episode' and all(e[l]==r[l] for l in e if l not in ('kind','arm','elapsed'))
 gapmin=min(x[13] for x in acts)
 clean=bool(advance and gapmin>=.10 and not returned)
 assert (cross,advance,returned,clean,clean and bool(joint))==tuple(r[f] for f in ('pass_tick','advance_tick','returned','clean','clean_zone'))
 assert close(path,r['path']) and gapmin==r['gap'] and best==r['hold']==int(pr['hold']) and close(min(ds),r['dmin']) and close(d,r['end_d']) and r['issued']==x[9] and r['measured']==x[11]
 zr=[(l+1,h+1) for l,h in runs('xa' not in b for b in tick)];assert zr[0][0]==z
 for l,h in zr:zones.append(dict(id=name,start=l,end=h,intervals=h-l,open_end=h==end))
 c=Counter(('F' if 'xa' in b else ('T' if 'nhanh' in b else '')+('Y' if 'quay' in b else '') or 'Q') for b in tick[z-1:])
 att=list(runs(not b for b in tick));br=Counter()
 for l,h in att:
  cause=tick[h+1] if h+1<end else ['kết thúc']
  if h+1<end:br.update(cause)
  attempts.append(dict(id=name,first=l+1,last=h+1,intervals=h-l,break_tick=h+2 if h+1<end else None,cause='+'.join(cause),target_break=cond(acts[(h+1)//10][8]) or 'Q' if h+1<end else None))
 assert all(br[f]==int(pr['break_'+f]) for f in ['nhanh','quay','xa','lỗi','contact'])
 use=[x for x in acts if ds[x[1]]<=.15]
 am[name]={tag:action_metrics(aa) for tag,aa in [('zone',use),('last5',[x for x in use if x[1]>end-500])]}
 for x in use:
  bands[a,('0-30' if ds[x[1]]<=.03 else '30-75' if ds[x[1]]<=.075 else '75-150')].append((speed(x[8]),speed(x[9]),abs(x[8][2]),abs(x[9][2]),not cond(x[8]),not cond(x[9])))
 if name[2:] in ('v35_o4_C1_bottom',other):
  for x in acts:
   if x[1]>=z-10:
    cases.append(dict(id=name,tick=x[1],d=ds[x[1]],pose=x[10],target=x[8],issued=x[9],measured=x[11],tv=speed(x[8]),iv=speed(x[9]),previous=prev[x[1]],diag=tick[x[1]-1],reward=x[12]))
 total=end-z+1-c['F'];assert total==sum(h-l+1 for l,h in zr)
 win=xy[-101:];diam=max(dist(u,v) for u,v in itertools.combinations(win,2));progress=action_d[-101]-d
 assert (reason=='stuck')==(diam<.1 and progress<.1)
 rows.append(dict(id=name,arm=a,key=k,group=k[4],scene=g,reason=reason,steps=n,pass_tick=cross,advance=advance,gap=gapmin,path=path,clean_zone=r['clean_zone'],first=z,last=zr[-1][1],visits=len(zr),zone=total,zone_intervals=total-len(zr),longest_zone=max(h-l for l,h in zr),after=end-z,at_entry_left=3000-z,unused=3000-end,out=c['F'],Q=c['Q'],T=c['T'],Y=c['Y'],TY=c['TY'],attempts=len(att),breaks=sum(h+1<end for l,h in att),breakT=br['nhanh'],breakY=br['quay'],breakF=br['xa'],max_hold=best,first100=first100,open_end=not tick[-1],end_d=d,diam=diam,progress=progress,post_path=sum(dist(u,v) for u,v in zip(points[z:],points[z+1:])),mean_d=st.mean(ds[z:]),min_d=min(ds)))
for a in 'AB':
 assert next(tr[a],None)==None
 e=next(ev);assert e['kind']=='eval_end' and e['counts']==summ['counts'][a] and res['counts'][a]['actions']==sum(r['steps'] for r in rows if r['arm']==a)
assert next(ev,None)==None
print('Kiểm tra',len(rows),len(attempts),len(zones),len(cases),measure())
def group(rr):
 sm={f:sum(r[f] for r in rr) for f in ['steps','zone','out','Q','T','Y','TY','attempts','breaks','breakT','breakY','breakF','open_end','clean_zone']}
 by={f:stats(r[f] for r in rr) for f in ['zone','after','first','unused','max_hold','attempts','Q','T','Y','TY','end_d','min_d','mean_d','post_path','diam','progress','gap','path']}
 aa={}
 for tag in ['zone','last5']:
  mm=[am[r['id']][tag] for r in rr]
  aa[tag]=dict(totals={k:sum(m[k] for m in mm) for k,v in mm[0].items() if type(v)==int},by_ep={k:stats(m[k] for m in mm if k in m) for k in set().union(*(m.keys() for m in mm))})
 ids={r['id'] for r in rr};at=[h for h in attempts if h['id'] in ids]
 return dict(n=len(rr),sums=sm,stats=by,goal=sum(r['reason']=='goal' for r in rr),started=sum(r['Q']>0 for r in rr),Tmore=sum(r['T']>r['Y'] for r in rr),Ymore=sum(r['T']<r['Y'] for r in rr),dominant=Counter(max(['T','Y','TY','Q'],key=lambda k:r[k]) for r in rr),equal_ep={f:stats(r[f]/r['zone'] for r in rr) for f in ['Q','T','Y','TY']},breakdown=Counter(h['cause'] for h in at),durations=stats(h['intervals'] for h in at),actions=aa)
G={}
for a in 'AB':
 rr=[r for r in rows if r['arm']==a]
 G[a]=group(rr)
 for sub in ['i','o','all']:
  for g in [*p['order'],'C1','easy','any']:
   s=[r for r in rr if (sub=='all' or sub==r['group']) and (g=='any' or r['scene']==g or g=='C1' and r['scene'].startswith('C1') or g=='easy' and r['scene'] in ('top','bottom'))]
   if s:G[a+'_'+sub+'_'+g]=group(s)
 for tag in ['started','none','goal','stuck']:
  s=[r for r in rr if r['reason']==tag or tag=='started' and r['Q'] or tag=='none' and not r['Q']]
  if s:G[a+'_'+tag]=group(s)
bsummary={a+'_'+k:dict(zip(['target_v','issued_v','target_w','issued_w','target_ok','issued_ok'],map(stats,zip(*v)))) for (a,k),v in bands.items()}
pairs=[]
for l,r,h in zip(rows[::2],rows[1::2],dif):
 assert l['id'][1:]==r['id'][1:] and (h['key'],h['scene'])==(r['key'],r['scene']) and int(h['B_minus_A_hold'])==r['max_hold']-l['max_hold'] and close(float(h['B_minus_A_gap']),r['gap']-l['gap'])
 pairs.append(dict(key=r['key'],scene=r['scene'],**{k:r[k]-l[k] for k in ['first','gap','max_hold','Q','attempts','clean_zone','end_d','post_path']},rateQ=r['Q']/r['zone']-l['Q']/l['zone'],**{k:am[r['id']]['zone'][k]-am[l['id']]['zone'][k] for k in ['target_v','issued_v','target_w','issued_w']}))
for a in 'AB':
 d=G[a];print(a,d['sums'],d['started'],d['breakdown'],d['dominant'],d['Tmore'],d['Ymore'],d['durations']);print(d['stats']);print(d['actions']['zone']['totals'])
for f,l in [('episodes.csv',rows),('attempts.csv',attempts),('visits.csv',zones),('paired.csv',pairs),('cases.csv',cases)]:table(f,l)
save('action.json',am);save('summary.json',dict(groups=G,bands=bsummary,other=other,overlap=oc,monitor35=[len(mon),mon[-1]['actions']],resources=measure()))
