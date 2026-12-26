"""Đối chiếu một lần từ tệp niêm phong, tiến trình riêng."""
import os,sys
sys.path.insert(0,os.path.dirname(os.path.abspath(__file__)))
from proof import *
import csv,traceback

def compare(a,b):
 if isinstance(a,dict):
  assert a.keys()<=b.keys(),a.keys()-b.keys()
  for k in a:compare(a[k],b[k])
 elif isinstance(a,list):
  for i,j in zip(a,b,strict=True):compare(i,j)
 elif isinstance(a,float):close(a,b)
 else:assert a==b,(a,b)

def seal():
 assert sys.flags.isolated and not set('torch proxy candidate precision clearance metrics geometry stable_baselines3 gymnasium score once'.split())&sys.modules.keys()
 assert np.__version__=='1.26.4' and len(list(P('/proc/self/task').iterdir()))==1
 for fname,h in zip(['freeze.sha256','manifest.sha256'],sys.argv[1:],strict=True):
  f=F/fname;assert digest(f)==h
  paths=set()
  for line in f.read_text().splitlines():
   pin,key=line.split('  ',1);p=canonical(key)
   assert p.parent in (W,F) and p not in paths and digest(p)==pin
   paths.add(p)
   if p.parent==F:sealed[p.name]=pin
  if fname.startswith('freeze'):
   assert paths==set(W.iterdir())|{F/k for k in static}
  else:
   expected={F/k for k in results}
   if (F/'partial.json').exists():expected={F/k for k in results+['stop.json','partial.json'] if (F/k).exists()}
   assert paths==expected
def budget_check(rows):
 pf=raw(F/'preflight.json');fin=raw(F/'finish.json');load=raw(F/'load.json')
 assert pf['before']==load['freeze']==sys.argv[1] and load['pid']!=os.getpid()
 ref=read(D/'preflight.json')
 for k in ('fp','std','torch','numpy','sb','cpu','threads','original','adapted','h'):assert pf[k]==ref[k]
 assert fin['fp']==pf['fp'] and fin['h']==B
 times=[(F/k).stat().st_mtime_ns for k in 'checks.json freeze.sha256 load.json preflight.json finish.json pairs.json manifest.sha256 audit_started.json'.split()]
 assert times==sorted(times)
 samples=list(lines(F/'cohort.jsonl'));assert len(samples)==17
 n=t=0
 for j,a in enumerate(samples):
  if j:n+=rows[j-1]['new']['steps'];t+=rows[j-1]['new']['ticks']
  assert [a['done'],a['n'],a['ticks']]==[j,n,t]
  assert a['eta']<2095 and a['projected']<29*M
 assert n<=4800 and t<=48000 and fin['counts']==dict(cases=16,attempt=n,eval=n) and t==fin['ticks']
 assert load['elapsed']<fin['start']<fin['end']<2100
 data=[parse(v) for v in (F/'meter.jsonl').read_bytes().splitlines(keepends=True) if v.endswith(b'\n')]
 assert data[0][1]>=1224*M and data[-1][0]>=fin['end']
 for v in data+[s['m'] for s in samples]+[safe()]:
  assert v[1]>=1088*M and v[2]>=10000 and v[3]<1500*M and v[9]<64*M
 return dict(actions=n,ticks=t,pid=load['pid'],samples=len(data))
def run(out):
 seal()
 assert full()==raw(F/'before.json') and allowed==raw(F/'allowlist.json')
 out['proof']=proof()
 same(out['proof'],raw(F/'prelock.json')['proof'])
 same(synthetic(),raw(F/'prelock.json')['synthetic'])
 assert raw(F/'smoke.json')['pid']!=os.getpid()
 if (F/'partial.json').exists():
  out['partial']=raw(F/'partial.json')
  if (F/'stop.json').exists():out['stop']=raw(F/'stop.json')
  if not (F/'load.json').exists():
   assert not any((F/k).exists() for k in ['preflight.json','episodes.jsonl','events.jsonl'])
   out['zero']=True
  seal()
  return
 assert raw(F/'load.json')['pid']!=raw(F/'smoke.json')['pid']
 info=source_check()
 same(info,raw(F/'checks.json')['flow'])
 out['flow']=dict(precision=info,guard=flow())
 cfg,streams=plan()
 io={d:io_for(d) for d in (H,D,F)}
 io[F]['hold.gz']=lines(F/'hold.gz')
 std=read(G/'preflight.json')['std']
 historic=read(U/'pairs.json');pairs=raw(F/'pairs.json')
 table=list(csv.DictReader((F/'pairs.csv').open()))
 assert len(historic)==len(table)==len(pairs)==16
 rows=[];events=[]
 for i,(c,v) in enumerate(zip(cfg['cases'],cfg['validation'],strict=True)):
  safe()
  stream_i=streams[int(v['key'][-2:])]
  src,ps,base,_,_=episode(io[H],v,c,i+1,stream_i,std)
  a,pa,old,_,ea=episode(io[D],v,c,i+1,stream_i,std,base)
  compare(historic[i]['new'],a);compare(historic[i]['proof_new'],pa)
  b,pb,current,issues,eb=episode(io[F],v,c,i+1,stream_i,std,old,True)
  if pb['turn_tick'] is None:same(ea,eb)
  assert pb['inputs']==pb['full']+int(pb['turn_tick'] is not None)
  assert pb['full']<=len(old)
  for k in range(pb['full']):same(old[k],current[k])
  for pr in [pa,pb]:
   for span in [pr['s50'],pr['z']]:
    if span[2]:assert span[1]-span[0]+1==span[2] and abs(span[3]-(span[2]-1)*.01)<1e-12
   assert (pr['s50'][2]>=101)==(pr['s50'][3]>=1.)
  assert not pb['s50'][2] or pb['s50'][4]<=.05
  assert b['ticks']<=3000 and b['steps']<=300
  for r,pr,ev,key in [(a,pa,ea,'old'),(b,pb,eb,'new')]:
   for e in ev[:2]:compare({k:r[k] for k in r if k in e},e)
   met=pr['s50'][2]>=101 and pr['s50'][3]>=1
   exp=dict(**r,met=met,early=r['goal'] and not met,interventions=pr['changes'],prefix=pr['inputs'] if key=='new' else 0)
   exp.update({k:pr[k] for k in 'turn_tick s50 z modes blocked fallback min_bound min_margin'.split()})
   compare(pairs[i][key],exp)
   for k,val in pairs[i][key].items():assert table[i][key+'_'+k]==enc(val)
  pm=pair_metrics(c['id'],a,b,pb)
  compare({k:pairs[i][k] for k in ('id','failures','applicable','both_pass','delta')},pm)
  assert table[i]['id']==pm['id'] and table[i]['failures']==enc(pm['failures'])
  assert table[i]['applicable']==str(pm['applicable']) and table[i]['both_pass']==str(pm['both_pass'])
  for k,val in pairs[i]['delta'].items():assert table[i]['delta_'+k]==enc(val)
  rows.append(dict(old=a,new=b,proof_new=pb,pair=pm))
  events+=issues
  out['pairs']=i+1
 for files in io.values():assert all(next(it,None) is None for it in files.values())
 stats=totals(rows,events)
 summary=dict(official=sum(not r['pair']['failures'] for r in rows),supplemental=sum(r['proof_new']['s50'][2]>=101 for r in rows),both=sum(not r['pair']['failures'] and r['proof_new']['s50'][2]>=101 for r in rows))
 same(summary,raw(F/'summary.json'))
 assert stats['interventions']==sum(len(r['proof_new']['changes']) for r in rows)
 save('audit_rows.json',rows);save('interventions.json',events)
 out.update(stats=stats,summary=summary,budget=budget_check(rows))
 seal()
 assert full()==raw(F/'before.json')
 out['decision']='SUPPORTED_IN_THIS_DIAGNOSTIC_SAMPLE' if summary['both']==16 else 'LIMITATIONS_FOUND_IN_THIS_DIAGNOSTIC_SAMPLE'
if __name__=='__main__':
 out=dict(pid=os.getpid(),time=time.time_ns(),manifest=sys.argv[2],freeze=sys.argv[1],sample=safe(),pairs=0,decision='INCONCLUSIVE')
 save('audit_started.json',out)
 try:run(out)
 except BaseException:
  out['error']=traceback.format_exc()[-1800:]
  raise
 finally:
  out['end']=sample()
  save('result.json',out)
 print(out['decision'],out['pairs'])
