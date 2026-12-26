"""Chạy nguyên mã đã biên dịch với đầu ra ảo và điểm dừng trước bộ nạp."""
import sys,os,io,builtins,types
sys.path.insert(0,os.path.dirname(os.path.abspath(__file__)))
from record import *
assert identity()['jobs']==raw(F/'before.json')['jobs']
assert evidence()==raw(F/'records.json')
script=W/'once.py'
assert digest(script)=='85cd572a321896b6f68c992b8f7a04fc362bba9c64b89ebabd1522eee8fefb46'
files=sorted(W.iterdir())
manifest=''.join(digest(p)+'  '+str(p)+'\n' for p in files)
save('smoke_inputs.json',dict(manifest=manifest,sha=sha(manifest.encode())))
ns=dict(__name__='__main__',__file__=str(script))
sys.argv=[str(script),sha(manifest.encode())]
ck=P(raw(F/'records.json')['B'])
outputs=set('trace.gz guard.gz extra.gz cohort.jsonl events.jsonl episodes.jsonl load.json stop.json'.split())
assert all(not (F/k).exists() for k in outputs|{'freeze.sha256'})
real=builtins.open;other=io.open
opened=[];calls=[];obs={};run=True
class Halt(BaseException):pass
def stub(file,h):
 assert file==ck and h==B and not calls
 frame=sys._getframe(1)
 assert frame.f_code is ns['load_policy'].__code__ and frame.f_lineno==91 and frame.f_globals is ns
 assert frame.f_back.f_code.co_name=='evaluate' and frame.f_back.f_lineno==126
 assert frame.f_locals['env'].state is None
 calls.append([str(file),h])
 raise Halt()
def wrapper(fn):
 def intercept(file,mode='r',*args,**kw):
  if isinstance(file,(str,P)):
   p=P(file)
   if p==F/'freeze.sha256':
    assert mode in ('r','rb')
    return io.BytesIO(manifest.encode()) if 'b' in mode else io.StringIO(manifest)
   if p.parent==F and p.name in outputs:
    assert 'x' in mode and p.name not in opened
    opened.append(p.name)
    return io.BytesIO() if 'b' in mode else io.StringIO()
  return fn(file,mode,*args,**kw)
 return intercept
def watch(ev,x):
 if run and ev=='open' and x[2]&(os.O_WRONLY|os.O_RDWR|os.O_CREAT|os.O_TRUNC):
  assert isinstance(x[0],int) or x[0]=='/dev/null' or F in P(os.fsdecode(x[0])).parents,x[0]
def trace(fr,event,arg):
 if fr.f_code.co_filename==str(script) and fr.f_code.co_name=='<module>':
  if event=='line' and fr.f_lineno==52:
   assert fr.f_globals is ns and ns['F']==F and ns['W']==W
   assert len(ns['names'])==16 and all(k in ns for k in ns['names'])
   f=ns['checkpoint']
   assert f.__code__.co_filename=='<R2-C39>' and f.__globals__ is ns
   assert ns['adapted'].encode() and sha(ns['adapted'].encode())==raw(F/'probe.json')['adapted']
   obs.update(bound=ns['names'],before=f.__code__.co_name)
   ns['checkpoint']=stub
   sys.settrace(None)
  return trace
code=compile(script.read_bytes(),str(script),'exec')
sys.addaudithook(watch)
builtins.open=wrapper(real);io.open=wrapper(other)
sys.settrace(trace)
try:exec(code,ns)
except Halt:pass
else:raise AssertionError
finally:
 sys.settrace(None);builtins.open=real;io.open=other;run=False
assert len(calls)==1 and set(opened)==outputs and ns['c']==dict(cases=0,eval=0,attempt=0) and ns['ticks']==0
assert not any((F/k).exists() for k in outputs)
save('smoke.json',dict(**obs,calls=calls,virtual=opened,counts=ns['c'],ticks=ns['ticks'],pid=os.getpid(),usage=safe(),script=digest(script)))
print(calls,opened)
