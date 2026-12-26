"""Phản ví dụ tối thiểu cho ACK, môi trường, quyền và isolation."""
from pathlib import Path as P
import sys,os,json,copy
sys.path[:0]=[str(P('src').resolve()),str(P('checks').resolve())]
import manager,bindings as b,storage as st,packet as pk,supervisor as sv
from processes import Trial
from contracts import sha,parse,dump
from guards import SEC
from channel import now
def deny(name,fn,*args):
 try:fn(*args)
 except ValueError as e:print('BÁC',name,str(e),flush=True)
 else:raise AssertionError(name)
assert not manager.RUNTIME and not sv.LIVE_SIGNALS and pk.LIVE_AUTHORITY is None
deny('chưa cấp quyền',pk.run_authorized,None if False else object)
raw=b.assets.MAN.read_bytes()
b.startup(raw,None,False)
deny('manifest chưa duyệt',b.startup,raw,sha(raw),True)
deny('thiếu hash',b.startup,raw,None,True)
deny('hash lạ',b.startup,raw,'0'*64,False)
s=st.QUOTA
st.budget(s-2,1,1)
deny('vượt quota',st.budget,s-2,2,1)
deny('hết dự trữ',st.budget,s-1024,0,1025)
links=parse(b.LINK.read_bytes())
for name,h in links['files'].items():b.check(name,h)
print('PASS liên kết',len(links['files']))
deny('sai hash',b.check,sys.executable,'a'*64)
for code in (81,82):
 un='EXIT_CAUSE_UNVERIFIED'
 expected='CALLBACK_ACTIVE_AT_DEADLINE' if code==81 else 'WRITER_DRAIN_TIMEOUT'
 record=dict(receipt=dict(accounting=dict(active_callbacks=1,unfinished=2,joined=False)),errors=['detach/timeout' if code==81 else 'writer/timeout'])
 assert sv.classify(code,'collector',record)==expected
 assert sv.classify(code,'bridge',record)==sv.classify(code,'collector',None)==sv.classify(code,'collector',dict(record,errors=[]))==un
 record['receipt']['accounting']={}
 assert sv.classify(code,'collector',record)==un
 print('PASS',code,expected,un)
for role in ('server','bridge','collector','observer'):
 env=b.expected_env(st.ZONE,24,'fixture')
 want=b.required(role)
 exe=sha(P('/proc/self/exe').read_bytes())
 row=dict(pid=os.getpid(),exe=exe,role=role,env=sha(dump(env)),verified=want,manifest=sha(raw))
 args=role,os.getpid(),exe,env,want
 b.compare(row,*args)
 for k,v in [('env',sha(dump(dict(env,UNKNOWN='x')))),('verified',dict(want,unknown='x')),('verified',{}),('manifest','mismatch'),('pid',-1),('exe','wrong')]:
  deny(role+'/'+k,b.compare,dict(row,**{k:v}),*args)
out=st.ZONE/'isolation'
st.create(out)
for case,error in [('foreign_pid','observer/pid'),('foreign_source','endpoint'),('extra_entity','observer/entity'),
                   ('spoof','endpoint'),('birth','observer/pid'),('no_inventory','observer/inventory')]:
 assert now()+350*SEC<int(os.environ['DEADLINE_NS'])
 v=sv.supervise(Trial(case),8*SEC)
 st.save(out/(case+'.json'),dump(v))
 print(case,v['errors'],v['exits'],flush=True)
 assert not v['ACK'] and error in v['errors'] and v['residue']=={} and set(v['owners'].values())==set(v['exits'])
 assert not P('/proc/self/task',str(os.getpid()),'children').read_text().strip()
