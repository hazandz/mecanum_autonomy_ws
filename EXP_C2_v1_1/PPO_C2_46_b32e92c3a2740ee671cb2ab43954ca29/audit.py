"""Kiểm toán độc lập một lần, chỉ đọc các bản ghi đã khóa."""
import os,sys,traceback,csv
sys.path.insert(0,os.path.dirname(os.path.abspath(__file__)))
from seal import *
def compare(a,b):
 if isinstance(a,dict):
  assert a.keys()<=b.keys(),a.keys()-b.keys()
  for k in a:compare(a[k],b[k])
 elif isinstance(a,list):
  for i,j in zip(a,b,strict=True):compare(i,j)
 elif isinstance(a,float):close(a,b)
 else:assert a==b,(a,b)

def validate_seals():
 assert sys.flags.isolated and sys.dont_write_bytecode and np.__version__=='1.26.4'
 assert not set('torch proxy candidate precision clearance metrics geometry stable_baselines3 gymnasium score once forensic'.split())&sys.modules.keys()
 assert len(list(P('/proc/self/task').iterdir()))==1
 for k,h in zip(['freeze.sha256','manifest.sha256'],sys.argv[1:],strict=True):
  assert digest(F/k)==h
  paths=set()
  for row in (F/k).read_text().splitlines():
   pin,name=row.split('  ',1);p=canonical(name)
   assert p.parent in (W,F) and p not in paths and digest(p)==pin
   paths.add(p)
  if k=='freeze.sha256':assert paths==set(W.iterdir())|{F/z for z in pre}
  elif not (F/'partial.json').exists():assert paths=={F/z for z in post}
def limits(rows):
 pf=raw(F/'preflight.json');fin=raw(F/'finish.json');load=raw(F/'load.json')
 assert pf['before']==load['freeze']==sys.argv[1] and len({os.getpid(),load['pid'],raw(F/'smoke.json')['pid']})==3
 ref=read(pins.V/'preflight.json')
 for k in ('fp','std','torch','numpy','sb','cpu','threads','original','adapted','h'):assert pf[k]==ref[k]
 assert fin['fp']==pf['fp'] and fin['h']==B
 times=[(F/k).stat().st_mtime_ns for k in 'before.json forensic.json lock.json plan.json smoke.json prelock.json freeze.sha256 load.json preflight.json finish.json rows.json manifest.sha256 audit_started.json'.split()]
 assert times==sorted(times)
 samples=list(lines(F/'cohort.jsonl'));assert len(samples)==41
 n=t=0
 for j,a in enumerate(samples):
  if j:n+=rows[j-1]['steps'];t+=rows[j-1]['ticks']
  assert [a['done'],a['n'],a['ticks']]==[j,n,t]
  assert a['eta']<2595 and a['projected']<54*M
 assert n<=12000 and t<=120000 and fin['counts']==dict(cases=40,attempt=n,eval=n) and t==fin['ticks']
 assert load['elapsed']<fin['start']<fin['end']<2600
 data=[parse(v) for v in (F/'meter.jsonl').read_bytes().splitlines(True) if v.endswith(b'\n')]
 assert data[0][1]>=1224*M and data[-1][0]>=fin['end']
 for v in data+[s['m'] for s in samples]+[safe()]:
  assert v[1]>=1088*M and v[2]>=10000 and v[3]<1500*M and v[9]<96*M
 return dict(actions=n,ticks=t,pid=load['pid'],samples=len(data))
def check_series(root,cfg,historical):
 io=io_for(root);io['hold.gz']=lines(root/'hold.gz')
 std=read(G/'preflight.json')['std']
 for i,(v,c) in enumerate(zip(cfg['validation'],cfg['cases'],strict=True)):
  safe()
  r,p,seq,events,outputs=episode(io,v,c,i+1,stream(v),std,historical)
  for x in outputs[:2]:compare({k:y for k,y in r.items() if k in x},x)
  assert r['steps']<=300 and r['ticks']<=3000
  for e in events:
   e['phase']=p['measurements'][e['n']-1][-1]
   e['best']=max(e['bounds']);e['selected']=e['bounds'][e['index']]
   e['shortfall']=max(0.,.1-e['best'])
   e['recovery']=next((t for t in range(e['tick']+10,r['steps']*10,10) if t not in p['blocked']),None)
  yield r,p,seq,events
 assert all(next(v,None) is None for v in io.values())
def old_events():
 hist=raw(F/'forensic.json');found=[]
 for i,(r,p,seq,issues) in enumerate(check_series(pins.V,read(D/'plan.json'),True)):
  link=hist['links'][i];assert link['C45R1']['id']==r['id']
  compare({k:r[k] for k in ['gap','end_d','samples','hold_tick','trigger_tick']},link['C45R1'])
  compare({k:p[k] for k in ['blocked','s50','z']},link['C45R1'])
  for e in issues:
   if not e['no_feasible']:continue
   z=hist['events'][len(found)];a,b=seq[e['n']-1]
   compare({k:e[k] for k in ['id','tick','prior','issued','phase','actual','actual_tick','best','selected','shortfall','recovery']},z)
   compare(dict(start=e['start_gap'],sha=e['obs_sha'],obs=obs(b[4])[1],recalc=e['bounds'],turn=p['turn_tick'],latch=r['trigger_tick'],hold=r['hold_tick'],clip=a[7],mu=a[5],decoded=a[8]),z)
   compare(dict(options=e['options'],bounds=e['logged_bounds'],h=e['H'],index=e['index'],mode=e['mode'],feasible=e['feasible']),z['guard'])
   assert e['chosen']==zero and e['shortfall']>0 and e['actual']>=.10
   found.append([e['id'],e['tick']])
 assert len(found)==len(hist['events'])==11 and len({x[0] for x in found})==3
 return found
def group(rows):
 x=total(rows)
 def pick(f,g):
  z=f(rows,key=g);return [z['id'],g(z)]
 return dict(n=x['episodes'],actions=x['actions'],ticks=x['ticks'],min_gap=pick(min,lambda r:r['gap']),max_error=pick(max,lambda r:r['end_d']),shortest=pick(min,lambda r:r['s50'][3]),cleared=x['clearance'],goal_hold=x['hold'],official=sum(not r['official_fail'] for r in rows),met=sum(r['met'] for r in rows),precision=x['precision'],zero=sum(r['z'][3]>=1. for r in rows),zones=x['zone'],clean=x['clean'],applicable=x['applicable'],passed=x['passed'],returned=x['returns'],reasons=x['terminal'],interventions=sum(len(r['interventions']) for r in rows),affected=sum(bool(r['interventions']) for r in rows),blocked=sum(len(r['blocked']) for r in rows),blocked_cases=sum(bool(r['blocked']) for r in rows),bad_ms=x['bad_ms'],failures={r['id']:r['fail'] for r in rows if r['fail']})
def run(out):
 validate_seals()
 assert verify46()==raw(F/'before.json') and allowed==raw(F/'inputs.json')
 same(static(),raw(F/'prelock.json')['checks'])
 pl=verify_plan();hist,data=inventory.collect()
 same(hist,raw(F/'inventory.json'))
 for v,c in zip(pl['validation'],pl['cases']):
  same(inventory.novelty(v,data),c['overlap'])
  assert not c['overlap']['full']
 out['historical']=old_events()
 if (F/'partial.json').exists():
  out['partial']=raw(F/'partial.json');return
 table=list(csv.DictReader((F/'rows.csv').open()))
 rows=[];events=[];records=[]
 for (r,p,seq,issues),z,tab,c in zip(check_series(F,pl,False),raw(F/'rows.json'),table,pl['cases'],strict=True):
  assert r['clean_applicable']==c['clean_applicable']
  failed=[]
  if r['bad']:failed.append('clearance')
  if not (r['reason']=='goal' and r['samples']>=101):failed.append('goal_hold')
  if not r['zone']:failed.append('zone')
  if r['clean_applicable'] and not r['clean_zone']:failed.append('clean_zone')
  if r['returned']:failed.append('no_return')
  if r['reason']!='goal':failed.append(r['reason'])
  met=p['s50'][2]>=101
  assert met==(p['s50'][3]>=1.)
  r.update({k:p[k] for k in 'turn_tick s50 z modes blocked fallback min_bound min_margin'.split()})
  r.update(met=met,early=r['goal'] and not met,interventions=p['changes'],group=c['group'],applicable=r['clean_applicable'],margin=r['gap']-.1,official_fail=failed,fail=failed+([] if met else ['hold50']))
  compare(z,r)
  assert tab=={k:enc(v) for k,v in z.items()}
  rows.append(r);events.extend(issues);records.append(dict(metrics=r,proof=p))
 assert len(rows)==40
 compare(raw(F/'issues.json'),events)
 groups={k:group([r for r in rows if k=='all' or r['group']==k]) for k in ['G1','G2','G3','G4','all']}
 compare(raw(F/'groups.json'),groups)
 out['limits']=limits(rows)
 save('audit_rows.json',records);save('audit_events.json',events)
 out['groups']=groups
 validate_seals()
 assert verify46()==raw(F/'before.json')
 out['decision']=('LIMITATIONS_FOUND' if groups['all']['failures'] else 'SUPPORTED')+'_IN_THIS_PROSPECTIVE_SAMPLE'
out=dict(time=time.time_ns(),pid=os.getpid(),sid=os.getsid(0),worker=137556,decision='INCONCLUSIVE',pins=sys.argv[1:])
save('audit_started.json',out)
try:run(out)
except BaseException:
 out['decision']='INCONCLUSIVE';out['error']=traceback.format_exc()[-1500:]
out['end']=sample()
if out['end'][9]>=96*M or out['end'][0]>=3530 or (F/'STOP').exists():out['decision']='INCONCLUSIVE'
save('result.json',out)
print(out['decision'],out.get('error',''),out['end'][:10])
