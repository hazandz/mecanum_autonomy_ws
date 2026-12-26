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
   if root==F and l[2]:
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
   prefix=pre,turn_tick=turn)
 assert all(next(it,None) is None for it in [Q,U,Z])
def main():
 old=P(os.environ['U'])
 plan=read(old/'plan.json')
 pairs=[]
 with gzip.open(F/'hold.gz','xt',compresslevel=2) as f:
  for a,b,c in zip(score(old,None),score(F,f),plan['cases'],strict=True):
   assert a['id']==b['id']=='H_'+c['id']
   gates={'clearance':b['gap']>=.10,'goal_hold':b['goal'] and b['samples']>=101,'zone':not a['zone'] or bool(b['zone']),'clean_zone':not c['clean_applicable'] or not a['clean_zone'] or b['clean_zone'],'return':a['returned'] or not b['returned']}
   fail=[k for k,v in gates.items() if not v]
   if b['reason']!='goal':fail.append(b['reason'])
   delta={k:b[k]-a[k] if None not in (a[k],b[k]) else None for k in 'gap path seconds end_d samples trigger_tick zero_s stop_m zone'.split()}
   pairs.append(dict(id=c['id'],old=a,new=b,delta=delta,failures=fail,applicable=c['clean_applicable'],both_pass=bool(a['pass_tick'] and b['pass_tick'])))
 assert len(pairs)==16
 save(F/'pairs.json',pairs)
 with (F/'pairs.csv').open('x') as f:
  for i,r in enumerate(pairs):
   data={k+'_'+a:enc(v) for k in ['old','new','delta'] for a,v in r[k].items()}
   data.update(id=r['id'],failures=enc(r['failures']),applicable=r['applicable'],both_pass=r['both_pass'])
   if not i:writer=csv.DictWriter(f,fieldnames=list(data));writer.writeheader()
   writer.writerow(data)
 save(F/'summary.json',dict(official=sum(not r['failures'] for r in pairs),supplemental=sum(r['new']['met'] for r in pairs),both=sum(not r['failures'] and r['new']['met'] for r in pairs)))
if __name__=='__main__':main()
