import sys,os
sys.path.insert(0,os.path.dirname(os.path.abspath(__file__)))
from numeric import *
import traceback
def frozen():
 f=F/'freeze.sha256'
 assert digest(f)==sys.argv[1] and f.resolve()==f
 found=set()
 for line in f.read_text().splitlines():
  h,s=line.split('  ',1);p=canonical(s)
  assert p.parent in [W,F] and p not in found and digest(p)==h
  found.add(p)
 assert found==set(W.iterdir())|{F/k for k in ['checks.json','before.json','allowlist.json']}
 assert sys.flags.isolated and __debug__ and sys.dont_write_bytecode and np.__version__=='1.26.4'
 assert len(list(P('/proc/self/task').iterdir()))==1
 assert not any(k in sys.modules for k in 'proxy geometry metrics clearance candidate torch stable_baselines3 gymnasium'.split())
def run(out):
 frozen()
 assert verify()==raw(F/'before.json') and allowed==raw(F/'allowlist.json')
 out['integrity_pre']=True
 static=flow();same(static,raw(F/'checks.json')['static'])
 save('flow.json',static);out['static']=True
 cfg,streams=plan();out['design']=True
 io={d:io_for(d) for d in [H,D]};sig=read(D/'signatures.json')
 assert len(sig)==16
 std=read(G/'preflight.json')['std']
 rows=[];events=[];raws=[]
 for i,(case,v) in enumerate(zip(cfg['cases'],cfg['validation'],strict=True)):
  safe()
  noise=streams[int(v['key'][-2:])]
  o,po,base,_,oe=episode(io[H],v,case,i+1,noise,std)
  same([o['id'],o['steps'],case['stream'],po['signature']],sig[i])
  r,pr,current,issues,re=episode(io[D],v,case,i+1,noise,std,base)
  if not pr['changes']:same(oe,re)
  pair=pair_metrics(case['id'],o,r,pr)
  events.extend(issues);raws.append(dict(old=oe,new=re))
  rows.append(dict(old=o,new=r,proof_old=po,proof_new=pr,pair=pair))
  out['pairs']=len(rows)
 for d,streams in io.items():assert all(next(it,None) is None for it in streams.values())
 assert len(rows)==16
 numbers=totals(rows,events)
 save('pairs.json',rows);save('interventions.json',events);save('fallback.json',[e for e in events if e['no_feasible']])
 save('numbers.json',numbers)
 out['prefix']=out['authority']=out['numeric']=True
 misses=compare(rows,raws)
 save('mismatch.json',misses)
 out['mismatches']=len(misses)
 out['historic_resources']={k:resources(d,[r[k] for r in rows]) for k,d in [('old',H),('new',D)]}
 out['independence']='PASS_PROCESS_ONLY'
 assert out['pid'] not in [z[m] for z in out['historic_resources'].values() for m in ('pid','audit_pid')]
 assert out['session']!=out['historic_resources']['new']['session']
 frozen();safe()
 assert not misses and numbers['min_margin']>-2e-12
 out['metric']='LIMITATIONS_FOUND_IN_THIS_DIAGNOSTIC_SAMPLE' if numbers['failures'] else 'SUPPORTED_IN_THIS_DIAGNOSTIC_SAMPLE'
if __name__=='__main__':
 assert not (F/'started.json').exists() and safe()[0]<1200
 out=dict(job=J,pid=os.getpid(),session=os.environ['CODEX_SESSION_ID'],time=time.time_ns(),freeze=sys.argv[1],sample=safe(),original='INCONCLUSIVE',combined='INCONCLUSIVE',pairs=0)
 save('started.json',out)
 try:run(out)
 except BaseException:out['error']=traceback.format_exc()[-2500:]
 try:
  post=verify()
  assert post==raw(F/'before.json') and allowed==raw(F/'allowlist.json')
  save('after.json',post);out['integrity_post']=True
  out['end']=safe()
  if 'error' not in out:out['combined']=out['metric']
 except BaseException:out['post_error']=traceback.format_exc()[-2000:]
 save('result.json',out)
 print(enc(out))
