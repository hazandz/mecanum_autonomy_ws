"""Tổng hợp trực tiếp mẫu đã ghi. Không gọi lại mô hình."""
from support import *
import gzip,math,csv
from decimal import Decimal as Dm
from collections import Counter
def records(root,key):
 with gzip.open(root/key,'rt') as f:
  yield from map(json.loads,f)
def longest(rows,flag):
 best=[];run=[]
 for row in rows:
  if row[flag]:
   run.append(row)
   if len(run)>len(best):best=run
  else:run=[]
 if not best:return [None,None,0,0.,None,0.]
 return [best[0][0],best[-1][0],len(best),(best[-1][0]-best[0][0])/100,max(a[1] for a in best),sum(a[2] for a in best[1:])]
def score(root,record):
 Q,U,Z=[records(root,k+'.gz') for k in ['trace','extra','guard']]
 for e in map(json.loads,(root/'episodes.jsonl').open()):
  checkres(measure())
  ticks=[];bounds=[];changes=[];blocked=[];fallback=[];modes=Counter();first=None;zt=None;stop=None
  start=None;held=None;longest150=0;distances=[];t=0;pos=None;pre=0;turn=None
  for j in range(e['steps']):
   q,u,l=next(Q),next(U),next(Z)
   assert q[0]==u[0]==l[0]==e['id'] and u[2]==l[1]==j+1 and u[3]==t
   z=l[3];modes[z['mode']]+=1
   if z['change']:changes.append(t)
   if z['no_feasible']:blocked.append(t)
   if z['mode'] in ['brake','blocked','latch_blocked']:fallback.append(t)
   if root==F and turn is None:
    pre+=1
    if l[4]!='B':turn=t
   b=z['bounds'][z['index']]
   bounds.append((b,q[13]-b))
   if u[6]:first=t
   for row,pt in zip(u[12],q[17],strict=True):
    t+=1
    s,w,d,contact,valid,st,frac,gap=row
    assert t==s and valid
    h=0 if st is None else t-st+1
    longest150=max(h,longest150)
    if h>=101 and held is None:held=t
    ok=not contact and abs(w[2])<=.05 and sum(Dm(str(v))**2 for v in w[:2])<=Dm('.0009')
    short=ok and d<=.05
    still=not any(w)
    ds=0. if pos is None else math.dist(pos,pt)
    ticks.append([t,d,ds,short,still])
    if first!=None:
     distances.append(ds)
     if still and zt==None:zt=t;stop=sum(distances)
    pos=pt
    if record:record.write(enc([e['id'],t,h,short,still])+'\n')
  s=longest(ticks,3);z=longest(ticks,4)
  yield dict(**{k:e[k] for k in 'id steps path seconds gap end_d reason zone clean_zone returned pass_tick goal'.split()},
   samples=longest150,hold_tick=held,trigger_tick=first,zero_tick=zt,stop_m=stop,zero_s=None if zt is None else (zt-first)/100,
   precision=e['end_d']<=.05,s50=s,z=z,met=s[2]>=101 and s[3]>=1,early=e['goal'] and s[2]<101,
   interventions=changes,blocked=blocked,fallback=fallback,modes=modes,min_bound=min(a for a,b in bounds),min_margin=min(b for a,b in bounds),
   turn_tick=turn)
 assert all(next(it,None) is None for it in [Q,U,Z])
def summarize(rows):
 def worst(key,fn,f):
  r=fn(rows,key=f);return [r['id'],f(r)]
 return dict(n=len(rows),actions=sum(r['steps'] for r in rows),ticks=sum(r['ticks'] for r in rows),
  min_gap=worst('gap',min,lambda r:r['gap']),max_error=worst('error',max,lambda r:r['end_d']),shortest=worst('hold',min,lambda r:r['s50'][3]),
  cleared=sum(r['gap']>=.1 for r in rows),goal_hold=sum(r['goal'] and r['samples']>=101 for r in rows),
  official=sum(not r['official_fail'] for r in rows),met=sum(r['met'] for r in rows),precision=sum(r['precision'] for r in rows),zero=sum(r['z'][2]>=101 for r in rows),
  zones=sum(bool(r['zone']) for r in rows),clean=sum(r['clean_zone'] and r['applicable'] for r in rows),applicable=sum(r['applicable'] for r in rows),
  passed=sum(bool(r['pass_tick']) for r in rows),returned=sum(r['returned'] for r in rows),reasons=Counter(r['reason'] for r in rows),
  interventions=sum(len(r['interventions']) for r in rows),affected=sum(bool(r['interventions']) for r in rows),blocked=sum(len(r['blocked']) for r in rows),blocked_cases=sum(bool(r['blocked']) for r in rows),
  bad_ms=sum(r['bad_ms'] for r in rows),failures={r['id']:r['fail'] for r in rows if r['fail']})
def main():
 plan=read(F/'plan.json');rows=[];issues=[]
 ex,gd=records(F,'extra.gz'),records(F,'guard.gz')
 with gzip.open(F/'hold.gz','xt',compresslevel=2) as f:
  for r,c in zip(score(F,f),plan['cases'],strict=True):
   assert r['id']=='H_'+c['id']
   gaps=[];prior=[0.]*3
   for j in range(r['steps']):
    b,g=next(ex),next(gd);d=g[3];s=b[3]
    act=[u[-1] for u in b[12]]
    if d['change'] or d['no_feasible']:
     best=max(d['bounds']);sel=d['bounds'][d['index']]
     issues.append(dict(id=c['id'],tick=s,prior=prior,phase=g[4],mode=d['mode'],no_feasible=d['no_feasible'],selected=sel,best=best,shortfall=max(0.,.1-best),chosen=b[8],target=b[9],issued=[u[1] for u in b[12]],actual=min(act),recovery=next((l for l in range(s+10,r['steps']*10,10) if l not in r['blocked']),None)))
    gaps.extend(act);prior=b[12][-1][1]
   bad=[t for t,v in enumerate(gaps,1) if v<.1]
   gates=dict(clearance=r['gap']>=.1,goal_hold=r['goal'] and r['samples']>=101,zone=bool(r['zone']),clean_zone=not c['clean_applicable'] or r['clean_zone'],no_return=not r['returned'])
   fail=[k for k,z in gates.items() if not z]
   if not r['goal']:fail.append(r['reason'])
   r.update(group=c['group'],applicable=c['clean_applicable'],ticks=len(gaps),margin=min(gaps)-.1,min_tick=1+gaps.index(min(gaps)),first_bad=bad[0] if bad else None,bad_ms=10*len(bad),official_fail=fail,fail=fail+([] if r['met'] else ['hold50']))
   rows.append(r)
 assert len(rows)==40
 out={k:summarize([r for r in rows if k=='all' or r['group']==k]) for k in ['G1','G2','G3','G4','all']}
 save(F/'rows.json',rows);save(F/'issues.json',issues);save(F/'groups.json',out)
 with (F/'rows.csv').open('x') as f:
  w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader()
  for r in rows:w.writerow({k:enc(v) for k,v in r.items()})
 print(out['all'])
if __name__=='__main__':main()
