import sys,os,math,statistics as st,collections,csv
from pathlib import Path
sys.path.insert(0,os.environ['S'])
from base import *
assert Path(os.environ['D'])==F
assert check()==(read(N/'pins.json'),(N/'brief.txt').read_text())
assert lock()==read(F/'run.lock')==read(F/'test.lock')
p=read(N/'config.json')
s=read(F/'summary.json')
rows=read(F/'episodes.json')
assert [r['id'] for r in rows]==['_'.join(t) for t in p['schedule']]==['_'.join(t) for t in read(T/'config.json')['schedule']]
index={r['id']:r for r in rows}
assert len(index)==160
def lines(path):
 with path.open() as f:
  for l in f:yield json.loads(l)
def core(path):
 for x in lines(path/'events.jsonl'):
  if x['kind'] in ('reset','episode','inference'):
   del x['elapsed']
   yield x
overlap={}
for a in 'AB':
 stat=collections.Counter()
 miss=collections.Counter()
 src=a+'_eval.jsonl'
 with (L/src).open('rb') as old,(F/src).open('rb') as new:
  for line in old:
   name=json.loads(line)[0]
   stat[name]+=1
   if line!=new.readline():miss[name]+=1
 overlap[a]=dict(steps=stat,different=miss)
assert sum(sum(o['steps'].values()) for o in overlap.values())==1610 and overlap['A']['steps']['A_v35_i0_top']==218
events=core(F)
comparison=collections.Counter()
diff=[]
for i,x in enumerate(core(L)):
 comparison[x['kind']]+=1
 y=next(events)
 if x!=y:diff.append([i,x['id'],x['kind']])
assert comparison==dict(inference=1610,episode=6,reset=7)
save(F/'overlap.json',dict(traces=overlap,events=comparison,event_difference=diff))
totals={}
for a in 'AB':
 n=ticks=0
 it=lines(F/(a+'_eval.jsonl'))
 records=[r for r in rows if r['id'][0]==a]
 for r in records:
  h=None
  for j in range(1,r['steps']+1):
   x=next(it)
   assert x[0]==r['id'] and x[1]==10*j and x[2]==x[3] and (not h or h==x[2])
   h=x[18]
   assert x[14]==len(x[17]) and (x[16] is None if j<r['steps'] else (x[16] or 'cutoff')==r['reason'])
   n+=1
   ticks+=x[14]
  assert x[-1]==r['hold']
 assert next(it,None) is None and s['counts'][a]==dict(cases=80,attempt=n,eval=n)
 totals[a]=dict(actions=n,ticks=ticks,episodes=len(records))
assert sum(x['actions'] for x in totals.values())==sum(x['kind']=='inference' for x in lines(F/'events.jsonl'))
def metrics(r):
 key=r['id'][2:8]
 d=dict(key=key,policy=r['id'][0],scene=r['group'],dx=p['validation'][int(key[-1])+(8 if key[4]=='o' else 0)]['x'])
 for k in ['steps','seconds','clean','clean_zone','returned','reason','censored','goal','hold','path','gap','dmin','end_d','end_speed','after_zone_s','return_s','return_mps','turn','spin','far_stop']:
  d[k]=r.get(k)
 for k in ['approach','pass_tick','advance_tick','zone']:
  for field,value in zip(['_s','_offset_m','_yaw_rad'],r.get(k+'_detail',[None]*3)):d[k+field]=value
 for k in ['collision','OOB','stuck','cutoff','horizon']:d[k]=r['reason']==k
 starts=[i for i,(_,bad) in enumerate(r['diag']) if not bad]
 breaks=[r['diag'][i+1][1] for i in starts if i+1<len(r['diag'])]
 d.update(hold_started=bool(starts),hold_breaks=len(breaks),hold_open=not r['diag'][-1][1],remaining_to_30_s=None if r['zone'] is None else 30-r['zone']*.01)
 for k in ['nhanh','quay','xa','contact','lỗi']:d['break_'+k]=sum(k in b for b in breaks)
 return d
allrows=[metrics(r) for r in rows]
def table(file,items):
 with (F/file).open('x',newline='') as fd:
  writer=csv.DictWriter(fd,fieldnames=list(items[0]))
  writer.writeheader()
  writer.writerows(items)
table('per_key.csv',allrows)
pairs=[]
for a,b in zip(allrows[::2],allrows[1::2]):
 assert a['key']==b['key'] and a['scene']==b['scene']
 d=dict(key=a['key'],scene=a['scene'],A=a['clean_zone'],B=b['clean_zone'],lost=a['clean_zone'] and not b['clean_zone'])
 for k in a:
  if k not in ('key','policy','scene','reason','dx'):
   d['B_minus_A_'+k]=None if None in (a[k],b[k]) else b[k]-a[k]
 pairs.append(d)
table('differences.csv',pairs)
def aggregate(rs):
 d=dict(n=len(rs),terminal=collections.Counter(r['reason'] for r in rs))
 for k in ('approach_s','pass_tick_s','advance_tick_s','zone_s','clean','clean_zone','goal','returned','spin','hold_started','hold_open','censored','far_stop'):
  d[k]=sum(bool(r[k]) for r in rs)
 for k in ('steps','hold_breaks','break_nhanh','break_quay','break_xa'):d[k]=sum(r[k] for r in rs)
 for k in ('gap','hold','path','end_d','after_zone_s','return_s','return_mps','zone_s','approach_s','pass_tick_s','advance_tick_s','remaining_to_30_s','seconds'):
  v=[r[k] for r in rs if r[k]!=None]
  d[k+'_stats']=dict(n=len(v),min=min(v),max=max(v),mean=st.mean(v)) if v else None
 return d
stats={}
for a in 'AB':
 for g in ('i','o','all'):
  for scene in [*p['order'],'obstacle','all']:
   rs=[r for r in allrows if r['policy']==a and (g=='all' or r['key'][4]==g) and (scene=='all' or scene==r['scene'] or scene=='obstacle' and r['scene']!='empty')]
   stats['_'.join([a,g,scene])]=aggregate(rs)
m=list(lines(F/'monitor.jsonl'))
usage=resources()
assert not any(x['reason'] for x in m)
assert max(x['actions']-y['actions'] for y,x in zip(m,m[1:]))<=1000
assert m[-1]['actions']==sum(x['actions'] for x in totals.values())
accept=all(v['B']['ok'] for v in s['levels'].values())
save(F/'results.json',dict(stats=stats,counts=totals,levels=s['levels'],B_primary=accept,
 top_regressions=[r for r in pairs if r['scene'].endswith('top') and r['B_minus_A_gap']<0],
 lost=[r for r in pairs if r['lost']],usage=usage,eval_rate=m[-1]['actions']/s['duration'],
 peak_kib=max(x['kib'] for x in m),minimum_free=min(x['free'] for x in m),minimum_inodes=min(x['inodes'] for x in m),
 trace_MiB_per_1000=sum((F/(a+'_eval.jsonl')).stat().st_size for a in 'AB')/M*1000/m[-1]['actions'],
 growth_MiB_per_1000=(m[-1]['allocated']-m[1]['allocated'])/M*1000/m[-1]['actions']))
print(totals,usage,overlap,len(diff))

