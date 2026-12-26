"""Biên nhận nội bộ. Không thu biến ngoài danh sách, không ghi argv thô."""
import os,sys
from pathlib import Path
from contracts import sha,dump,parse
from channel import now
from host import identity
from wire import require

def describe(role,sid):
 pid=os.getpid()
 parent,birth,_=identity(pid)
 keys=('HOME','TMPDIR','XDG_CACHE_HOME','LC_ALL','GIT_OPTIONAL_LOCKS')
 return dict(role=role,session=sid,pid=pid,parent=parent,birth=birth,uid=os.getuid(),
  exe=sha(Path('/proc/self/exe').read_bytes()),argv=sha(Path('/proc/self/cmdline').read_bytes()),
  env=sha(dump({k:os.environ.get(k) for k in keys})),keys=list(keys),at=now())

def emit(fd,obj):
 data=dump(obj)+b'\n'
 require(len(data)<=4096 and os.write(fd,data)==len(data),'receipt/pipe')

def read_pipe(fd):
 try:data=os.read(fd,65536)
 except BlockingIOError:return []
 return [parse(b) for b in data.splitlines()]

FILES=['raw.ndjson','events.json','trace.json','comparison.ndjson']
def evidence(root,ctx,expected):
 from storage import load
 out=dict(manager=None,files={},errors=[],issues=[],writer=None)
 def get(name):
  try:return load(root/'writer'/name)
  except Exception as e:
   out['issues'].append(name+'/'+type(e).__name__)
 b=get('manager.json')
 if b is not None:
  out['manager']=sha(b)
  try:
   v=parse(b)
   if expected is None and isinstance(v,dict):
    out['unverified_first']=v.get('first')
    out['unverified_errors']=v.get('errors')
   require(dump(v)==b and expected==sha(b),'manager/hash')
   w=v['receipt']
   require((w['session'],w['epoch'],w['manifest'],w['kind'])==
           (ctx['session'],1,ctx['manifest'],ctx['mode']),'manager/identity')
   require(type(v['errors']) is list and all(type(x) is str for x in v['errors'])
           and v['first']==next(iter(v['errors']),None) and isinstance(w.get('files',{}),dict),'manager/schema')
   out.update(writer=w,errors=v['errors'])
  except Exception as e:out['issues'].append('manager/unverified/'+type(e).__name__)
 hashes=(out['writer'] or {}).get('files',{})
 if set(hashes)!=set(FILES):out['issues'].append('writer/inventory')
 for name in FILES:
  b=get(name)
  digest=sha(b) if b is not None else None
  status='missing_or_unreadable' if digest is None else 'unverified' if name not in hashes else 'verified' if hashes[name]==digest else 'mismatch'
  out['files'][name]=dict(observed=digest,status=status)
  if status!='verified':out['issues'].append(name+'/'+status)
 return out
