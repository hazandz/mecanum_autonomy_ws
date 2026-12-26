"""Tính lại trên log tĩnh. Không nạp mô hình."""
import sys,math,json,resource
from pathlib import Path
from collections import Counter,defaultdict
from itertools import groupby
from statistics import mean
sys.path.insert(0,str(Path(__file__).parent))
from pins import *
import numpy as np
H=E/'round1'
Y=L/'round1'
def guard():
 assert elapsed()<1230 and resource.getrusage(resource.RUSAGE_SELF).ru_maxrss<2097152
def load(p):return json.loads(p.read_bytes())
def stream(p):
 with p.open() as f:
  for line in f:
   guard()
   yield json.loads(line)
def slow(v):return math.hypot(*v[:2])<=.03 and abs(v[2])<=.05
def streak(a):
 n=b=0
 for v in a:
  n=n+1 if v else 0
  b=max(n,b)
 return b
def continuous(events,tick,last):
 return last>=tick and all(e['t']>tick for e in events)
def episode(rows,s,c):
 assert rows and s['length']==len(rows) and s['case']==c['id']
 prev=[0.]*3
 d=c['d']
 for k,r in enumerate(rows,1):
  assert (r['case'],r['tick'],r['seed'])==(c['id'],10*k,c['noise'])
  assert r['health'] and len(r['obs'])==len(r['next_obs'])==81
  if k==1:assert r['obs'][75:]==[0]*6 and abs(r['d0']-d)<1e-12
  else:assert rows[k-2]['next_obs']==r['obs'] and r['d0']==d
  assert all(abs(t-min(1,max(-1,z))*v)<1e-14 for z,v,t in zip(r['raw'],[.25,.20,.80],r['target']))
  g=np.random.default_rng([k*10,*c['id'].encode(),c['noise']])
  V=np.array([.25,.2,.8])
  assert np.array_equal(r['measured'],np.clip(r['v']+g.normal(0,[.002,.002,.005]),-V,V))
  info=r['info']
  part=info['parts']
  u=[(a-b)/v for a,b,v in zip(r['issued'],prev,V)]
  clear=max(0.,8*min(r['next_obs'][:72])-.23)
  oracle=dict(progress=max(-1,min(1,2*(d-r['distance']))),time=-.01,clearance=-.2*max(0,1-clear/.3),smooth=max(-1,-.05*sum(x*x for x in u)),terminal={'collision':-15,'goal':15,'stuck':-3}.get(info['reason'],0))
  assert all(abs(part[z]-v)<3e-7 for z,v in oracle.items()),(part,oracle)
  assert math.fsum(part.values())==info['raw']==r.get('pre_bootstrap',info['raw']) and r.get('b',0)==0
  assert r['bonus']==(part['terminal']==15)==(info['reason']=='goal')
  prev=r['issued']
  d=r['distance']
 end=rows[-1]
 assert s['return_to_date']==math.fsum(r['info']['raw'] for r in rows) and s.get('b_sum',0)==0
 assert (s['end']=='goal')==end['bonus'] and s['censored']==end['cutoff']
 assert sum(r['bonus'] for r in rows)==int(end['bonus'])
 assert s['end']==(end['info']['reason'] or ('COLLECTION_CUTOFF' if 'cycle' in s else 'censored'))
 lost=[e for r in rows for e in r['events'] if e['lost']]
 assert lost==s['lost']
 H0=c['id'][0]=='H'
 h=[H0 and continuous(lost,t,end['tick']) for t in [10,20]]
 if H0:
  for t,a in zip([10,20],h):assert a==(len(rows)>=t//10 and rows[t//10-1]['hold']==0)
 entered=bool(end['entries'])
 assert entered==bool(s['entries'])
 if 'entered' in s:assert entered==bool(s['entered'])
 return dict(case=c['id'],n=len(rows),goal=int(end['bonus']),end=s['end'],entered=entered,
  outside=s['path']<.1 and not entered,brake=streak(slow(r['target']) and r['d0']>.15 for r in rows)>=10,
  turn=s['turn']>=2*math.pi,positive=s['return_to_date']>0 and not end['bonus'],H10=h[0],H20=h[1],
  first=rows[0]['target'],loss=lost[0]['t'] if lost else None,initial_run=lost[0]['t']-1 if lost and H0 else end['tick'] if H0 else None,
  longest=end['longest'],reentries=s['reentries'],path=s['path'],ret=s['return_to_date'],k=c['k'],d=c['d'])
def agg(a):
 return dict(episodes=len(a),ends=Counter(r['end'] for r in a),**{k:sum(r[k] for r in a) for k in ('n','goal','entered','outside','brake','turn','positive','H10','H20','reentries')})
def evaluation(root,label,ev):
 scores=[s for s in stream(root/'results.jsonl') if s['arm']==label]
 assert [s['case'] for s in scores]==[c['id'] for c in ev]
 rows=(r for r in stream(root/'eval_steps.jsonl') if r['arm']==label)
 a=[]
 for (case,chunk),s,c in zip(groupby(rows,key=lambda r:r['case']),scores,ev,strict=True):
  z=list(chunk)
  assert case==c['id'] and len(z)<=c['cap'] and (not s['censored'] or len(z)==c['cap'])
  a.append(episode(z,s,c))
 return a
def groups(a):
 return {g:agg([r for r in a if g=='all' or r['case'].startswith(g)]) for g in ['H','J','E','N','all']}
def pairs(a,b):
 old={r['case']:r for r in b}
 return {g:{k:[x['case'] for x in a if x['case'][0]==g and test(x,old[x['case']])] for k,test in [
 ('win',lambda x,y:x['goal']>y['goal']),('loss',lambda x,y:x['goal']<y['goal']),('tie',lambda x,y:x['goal']==y['goal']),('lost_entry',lambda x,y:y['entered'] and not x['entered']),('gain_entry',lambda x,y:x['entered'] and not y['entered'])]} for g in 'HJEN'}
def phase(i):return 'L0' if i<=5 else 'L1' if i<=15 else 'L2'
def train(root,base,historical=False):
 cases={c['id']:c for c in stream(base/'Acases.jsonl')}
 cy=list(stream(root/'cycles.jsonl'))
 assert len(cy)==20
 steps=stream(root/'steps.jsonl')
 eps=list(stream(root/'episodes.jsonl'))
 result=defaultdict(list)
 total=0
 used=set()
 for (case,block),s in zip(groupby(steps,key=lambda r:r['case']),eps,strict=True):
  rows=list(block)
  c=cases[case]
  assert s['manifest']==c and case not in used
  used.add(case)
  for r in rows:
   i=total//1024+1
   assert r['cycle']==s['cycle']==i and r['step']==total+1 and r['index']==total%1024
   assert historical or r['stage']==c['stage']==phase(i)
   total+=1
  result[phase(i)].append(episode(rows,s,c))
 assert total==sum(r['length'] for r in eps)==20480
 batches=stream(root/'minibatches.jsonl')
 adam=0
 opt=defaultdict(Counter)
 kl=defaultdict(list)
 for (i,block),s in zip(groupby(batches,key=lambda r:r['cycle']),cy,strict=True):
  assert i==s['cycle']
  cover=set()
  n=0
  rows=list(block)
  for j,r in enumerate(rows):
   assert r['attempted'] and r['order']==j+1 and len(set(r['ids']))==64 and r['adam_before']==adam
   assert min(r['ids'])>=0 and max(r['ids'])<1024
   assert (r['kl']>.03)==r['blocked']==(not r['updated'])
   if r['updated']:
    cover.update(r['ids'])
    n+=1
    adam+=1
   else:assert j==len(rows)-1
   assert r['adam_after']==adam
   kl[phase(i)].append(r['kl'])
  assert s['unique']==len(cover) and s['increment']==n and s['full_epochs']==n//16
  opt[phase(i)].update(mb=len(rows),adam=n,blocked=len(rows)-n,coverage=len(cover),full=int(n>=16),epochs=n//16)
 out={}
 for k,a in result.items():
  out[k]=dict(**agg(a),**opt[k],kl_mean=mean(kl[k]),kl_max=max(kl[k]),bins=Counter(x['k'] for x in a),distance=[min(x['d'] for x in a),mean(x['d'] for x in a),max(x['d'] for x in a)])
 assert sum(v['goal'] for v in out.values())==sum(s['goals'] for s in cy)
 assert sum(v['n'] for v in out.values())==total and sum(v['episodes'] for v in out.values())==sum(s['episode'] for s in cy)
 counts=Counter(r[2] for r in stream(base/'counts.jsonl') if r[1]=='A')
 assert counts['train']==total and counts['adam']==adam and (historical or counts['mb']==sum(v['mb'] for v in out.values()))
 return out,counts
def valid(a):
 z=a['L0']
 return (sum(u['full'] for u in a.values())>=10 and sum(u['coverage'] for u in a.values())>=10240 and z['full']>=4 and z['coverage']>=4096 and z['episodes']>=32 and len(z['bins'])==8)
def fixture():
 ev=load(D/'eval.json')
 a=evaluation(H/'A','A',ev)
 f=evaluation(Y,'F',ev)
 assert len(a)==len(f)==48 and len(a[:8])==8 and groups(a[:8])['all']['n']<=960
 assert groups(a)['all']['n']==7861 and not groups(a)['all']['goal']
 assert sum(len(z['tie']) for z in pairs(a,f).values())==48
 for t in [10,20]:
  assert continuous([{'t':t+1}],t,t) and not continuous([{'t':t}],t,t) and not continuous([{'t':1}],t,t)
  assert not continuous([],t,t-1)
 a,c=train(H/'A',H,True)
 assert sum(x['adam'] for x in a.values())==3092 and c['eval']==7861
 print('Đối chiếu log A10, F, tổng bước/episode/đếm, R0, ghép cặp và biên H đạt')
def main():
 assert sha(D/'lock.sha256')==sys.argv[2]
 ev=load(D/'eval.json')
 a,c=train(D/'A',D)
 sets={'F':evaluation(Y,'F',ev),'A10':evaluation(H/'A','A',ev),'ck05':evaluation(D/'A','ck05',ev[:8]),'ck20':evaluation(D/'A','ck20',ev)}
 groups_all={k:groups(z) for k,z in sets.items()}
 assert c['eval']==sum(groups_all[k]['all']['n'] for k in ['ck05','ck20'])<=13120 and c['attempt']==56
 assert all(c[k]==v for k,v in load(D/'budget.json')['total'].items())
 pairs_all={u+'-'+v:pairs(sets[u],sets[v]) for u,v in [('ck20','F'),('ck20','A10'),('ck05','A10'),('ck05','ck20')]}
 out=dict(train=a,valid=valid(a),counts=c,groups=groups_all,pairs=pairs_all,cases=sets)
 with (D/'metrics.json').open('x') as f:json.dump(out,f,allow_nan=False)
 print(a,c,valid(a),groups_all)
if __name__=='__main__':main()
