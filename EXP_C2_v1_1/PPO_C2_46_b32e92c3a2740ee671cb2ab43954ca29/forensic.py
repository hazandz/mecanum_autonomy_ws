from method import *
import pins,score
def analysis():
 root=pins.V
 cfg=raw(D/'plan.json')
 old=list(score.score(D,None));new=list(score.score(root,None))
 events=[];log=raw(root/'interventions.json')
 lookup={(z['id'],z['tick']):z for z in log}
 links=[]
 tr,ex,gd=[lines(root/(k+'.gz')) for k in ['trace','extra','guard']]
 for o,r,au,pair,c,v in zip(old,new,raw(root/'audit_rows.json'),raw(root/'pairs.json'),cfg['cases'],cfg['validation'],strict=True):
  safe()
  ident=c['id'];assert o['id']==r['id']=='H_'+ident
  for k in ['blocked','interventions','s50','z','gap','end_d','hold_tick','samples']:
   assert pair['new'][k]==r[k] and pair['old'][k]==o[k]
  assert au['proof_new']['blocked']==r['blocked']
  links.append(dict(id=ident,C44=o,C45R1=r))
  w=zero;pos=v['start'][:2];box=v['boxes'][c['scene']];latched=False;turn=None;prev=None
  for j in range(r['steps']):
   a,b,g=map(take,[tr,ex,gd]);s=j*10
   assert a[0]==b[0]==g[0]==r['id'] and b[3]==s and b[16] is True
   body,x=obs(b[4]);assert sha(body)==a[2]==a[3]
   assert x[78:]==[fp(i/k) for i,k in zip(w,V)]
   h,branch,brake=independent(x,a[7],latched)
   if branch!='B' and turn is None:turn=s
   latched|=branch=='stop'
   model=g[3];assert branch==g[4] and h==model['h'] and latched==b[7] and b[8]==model['options'][model['index']]
   assert b[9]==scale(b[8]) and (not latched or not any(b[9]))
   prior=w;start=gap(pos,pos,box)[0];gaps=[];issued=[]
   for pt,row in zip(a[17],b[12],strict=True):
    w=issue(w,b[9]);assert row[1]==w and row[4] and not row[3]
    issued.append(w);z=float(gap(pos,pt,box)[0]);close(z,row[-1]);gaps.append(z);pos=pt
   assert w==a[9]
   if model['no_feasible']:
    q=lookup[ident,s];chk,err=check_guard(x,h,latched,b[8],model)
    assert q['logged_bounds']==model['bounds'] and issued==q['issued'] and b[9]==zero and q['prior']==prior
    close(min(gaps),q['actual'])
    bnd=model['bounds'];best=max(bnd)
    assert best<.1 and min(gaps)>=.1
    events.append(dict(id=ident,tick=s,time=s/100,turn=turn,latch=r['trigger_tick'],phase=branch,obs=x,sha=a[2],mu=a[5],clip=a[7],decoded=a[8],prior=prior,guard=model,recalc=chk['bounds'],err=err,selected=bnd[model['index']],best=best,shortfall=.1-best,issued=issued,start=float(start),actual=min(gaps),actual_tick=s+1+gaps.index(min(gaps)),previous=prev,next_change=next((t for t in r['interventions'] if t>s),None),recovery=next((t for t in range(s+10,r['steps']*10,10) if t not in r['blocked']),None),hold=r['hold_tick'],terminal=a[16],C44blocked=o['blocked']))
   prev=[s,model['mode'],model['bounds'][model['index']]]
 assert len(events)==11==sum(z['no_feasible'] for z in log)
 assert sum(len(z['interventions']) for z in new)==176 and sum(len(z['interventions']) for z in old)==111
 return dict(events=events,links=links,at=time.time_ns(),go=True)
if __name__=='__main__':
 allowed.update(raw(F/'inputs.json'))
 z=analysis();save('forensic.json',z)
 for v in z['events']:print(*[v[k] for k in 'id tick phase turn latch prior selected best start actual recovery hold C44blocked'.split()])
 for k in ['C44','C45R1']:
  rows=[r[k] for r in z['links']]
  print(k,[(key,min(vals),max(vals),sum(v>=1 for v in vals)) for key in ['z','s50','end_d'] if (vals:=[a[key][3] if key!='end_d' else a[key] for a in rows])],sum(a['met'] for a in rows))
