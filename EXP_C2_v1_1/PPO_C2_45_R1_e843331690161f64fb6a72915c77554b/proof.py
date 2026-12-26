"""Các điều kiện tĩnh, mẫu tính tay và chứng cứ của lần sửa duy nhất."""
from numeric import *
import record
static='r1.txt c45.txt config.diff patch.diff allowlist.json checks.json probe.json before.json records.json cause.json scope.txt smoke.json smoke_inputs.json prelock.json'.split()
results='freeze.sha256 load.json preflight.json cohort.jsonl trace.gz guard.gz extra.gz events.jsonl last.jsonl episodes.jsonl finish.json hold.gz pairs.csv pairs.json summary.json'.split()
def proof():
 o=record.old;s=record.origin
 v=raw(F/'records.json');same(v,record.evidence())
 for j,n in [(J,'r1'),(o.name[-32:],'c45')]:
  l,r,h,*_=raw(F/'before.json')['jobs'][j]
  assert sha(enc([l,r,(F/(n+'.txt')).read_text()]).encode())==h
 for f in ['score.py','numeric.py','checks.py','precision.py','design.md']:
  assert digest(W/f)==digest(s/f)
 assert digest(W/'once.py')=='85cd572a321896b6f68c992b8f7a04fc362bba9c64b89ebabd1522eee8fefb46'
 old=(s/'once.py').read_text();new=(W/'once.py').read_text()
 assert old.splitlines()[49]=="exec(compile(adapted,'<R2-C39>','exec'))"
 assert new==old.replace(old.splitlines()[49],old.splitlines()[49][:-1]+',globals())')
 assert [x[0] for x in (F/'patch.diff').read_text().splitlines() if x.startswith(('+','-'))]==['-','+','-','+']
 for f in W.glob('*.py'):compile(f.read_bytes(),str(f),'exec')
 assert (W/'probe.py').read_text().startswith(''.join(old.splitlines(True)[:103]))
 pr=raw(F/'probe.json')
 assert pr['same'] and not pr['ns'] and pr['available']==[] and pr['line91']==['LOAD_GLOBAL']
 assert 'q' in compile(old,'once.py','exec').co_varnames
 assert 'from support import *' in old and 'from meter import *' in (s/'support.py').read_text() and "q=P('/proc/126411')" in (s/'meter.py').read_text()
 cause=raw(F/'cause.json')
 assert [u[3:] for u in cause]==[[True,False,False,'NameError'],[True,True,True,1]]*2
 assert raw(o/'result.json')['zero'] and raw(o/'stop.json')['ticks']==0 and raw(o/'result.json')['pairs']==0
 for f in ['events.jsonl','cohort.jsonl','episodes.jsonl']:assert (o/f).stat().st_size==0
 for f in ['guard.gz','extra.gz','trace.gz']:assert gzip.open(o/f).read()==b''
 sm=raw(F/'smoke.json')
 assert sm['script']==digest(W/'once.py') and sm['before']=='checkpoint' and sm['calls']==[[v['B'],B]]
 assert sm['counts']==dict(cases=0,eval=0,attempt=0) and sm['ticks']==0
 snap=raw(F/'smoke_inputs.json')
 assert sha(snap['manifest'].encode())==snap['sha']
 for row in snap['manifest'].splitlines():
  h,k=row.split('  ',1);assert digest(canonical(k))==h
 names=sm['bound']
 assert len(names)==len(set(names))==16 and 'checkpoint' in names
 text=get(E).read_text()
 block='\n'.join(ast.get_source_segment(text,n) for n in ast.parse(text).body if getattr(n,'name',None) in names).replace('env.step(a)','env.step(self.choice)')
 assert sha(block.encode())==pr['adapted']==read(D/'preflight.json')['adapted']
 assert [t.name for t in ast.parse(block).body]==names
 assert not set('torch proxy candidate precision clearance metrics geometry stable_baselines3 gymnasium score once'.split())&sys.modules.keys()
 checks=raw(F/'checks.json')
 for k in ['flow','cases','rejections','geometry','plan']:same(checks[k],raw(o/'checks.json')[k])
 assert len(checks['cases'])==10 and checks['rejections']==11
 same(checks['flow'],source_check())
 cfg,streams=plan()
 assert len(cfg['cases'])==16 and len(streams)==2 and cfg['checkpoint']==B
 assert raw(F/'allowlist.json')==allowed
 assert pr['adapted']==read(H/'preflight.json')['adapted']
 return dict(job=J,checkpoint=v['B'],guard=digest(S/'clearance.py'),precision=digest(W/'precision.py'),limiter=digest(T/'proxy.py'),cohort=digest(D/'plan.json'),before=digest(s/'once.py'),after=digest(W/'once.py'),bound=names,changes=1,algorithm=0)
def synthetic():
 # Phanh từ 0,20 m/s, khoảng cách ban đầu 40 mm, bước 10 ms.
 w=[.2,0.,0.];d=Dec('.04');run=0;rows=[];held=None
 for t in range(1,141):
  u=issue(w,zero);ds=(dec(w[0])+dec(u[0]))/200;d-=ds
  run=runlength(run,d,u,True,False)
  if t==34:assert d==Dec('.0009') and u[0]==.03
  if run==101:held=t
  rows.append((t,bool(run),not any(u),float(d),float(ds)))
  w=u
 assert held==134 and span50(rows,1)[:3]==[34,140,107] and span50(rows,2)[:3]==[40,140,101]
 assert span50([(i,i>=41,False,0,0) for i in range(1,141)],1)[:4]==[41,140,100,.99]
 assert span50([(i,i!=51,False,0,0) for i in range(1,102)],1)[2]==50
 assert [terminal(*([False]*i+[True]*(4-i)),12000) for i in range(5)]==['collision','goal','OOB','stuck','horizon']
 assert terminal(False,False,False,False,3000) is None
 assert gap([0,0],[1,0],[.2,.4,.33,.6])[0]==Dec('.10')
 return dict(held=held,window=span50(rows,1),zero=span50(rows,2),early=100)
