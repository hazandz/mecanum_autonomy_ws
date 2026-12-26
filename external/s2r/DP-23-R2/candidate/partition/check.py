"""Kiểm trực tiếp nguồn G ngoại tuyến, chỉ dùng hàm tên, không tạo Node."""
import ast,sys,os,subprocess,io,json,uuid,time,hashlib
from pathlib import Path as P
sys.path.insert(0,str(P('src').resolve()))
import manager as m,supervisor as s
from guards import WORLD,Observer,Clock,Stability
assert not m.RUNTIME and sys.flags.isolated and sys.dont_write_bytecode
mode=sys.argv[1]
assert mode in ('before','after')
end=int(os.environ['DEADLINE_NS'])
print(time.monotonic_ns(),mode,end)
def sha(p):return hashlib.sha256(P(p).read_bytes()).hexdigest()
for f in ('src/guards.py','src/manager.py','src/supervisor.py','src/boundary.py','src/ingress.cpp','partition/name','partition/check.py'):
 print(f,sha(f))
assert str(P('src/guards.py').resolve())==Observer.source.__code__.co_filename
assert next(x.strip() for x in P('src/ingress.cpp').read_text().splitlines() if 'auto meta=' in x) in P('partition/name.cpp').read_text().splitlines()[0:] or any(x.strip() in P('partition/name.cpp').read_text() for x in P('src/ingress.cpp').read_text().splitlines() if 'auto meta=' in x)
# Dừng ngay sau khi Supervisor tạo định danh, trước khi mở khóa tệp hoặc tạo IPC.
class Stop(Exception):pass
class Job:kind='SYNTHETIC'
spec={}
def observe(frame,event,arg):
 if frame.f_code==s.supervise.__code__ and event=='line' and 'partition' in frame.f_locals:
  spec.update({k:frame.f_locals[k] for k in ('sid','domain','partition')})
  raise Stop
 return observe
sys.settrace(observe)
try:s.supervise(Job(),4*10**9)
except Stop:pass
finally:sys.settrace(None)
print('Supervisor',spec)
if mode=='before':P('partition/session.json').open('x').write(json.dumps(spec))
# Lấy đúng biểu thức cấu hình, không gọi Live.
envexpr,=[x.value for x in ast.walk(ast.parse(P('src/boundary.py').read_text())) if isinstance(x,ast.keyword) and x.arg=='GZ_PARTITION']
assert ast.unparse(envexpr)=='partition'
lib=P(os.environ['LIB']).resolve(strict=True)
def real(partition):
 env=eval(compile(ast.Expression(envexpr),'boundary.py','eval'),{},dict(partition=partition))
 print('GZ_PARTITION',repr(env),'namespace="" topic="/b2/scan" type="gz.msgs.LaserScan"')
 assert time.monotonic_ns()+420*10**9<end
 q=subprocess.run(['partition/name'],env=dict(os.environ,GZ_PARTITION=env),capture_output=True)
 print('exit',q.returncode,'stdout',repr(q.stdout),'stderr',repr(q.stderr))
 q.check_returncode()
 config,fq,p,t,topic,typ,info,meta,*maps=q.stdout.decode().splitlines()
 assert maps and all(row.split()[-1]==str(lib) and int(row.split()[4])==lib.stat().st_ino for row in maps)
 assert sha(lib)=='5ef3b411610f91a77070086d33823092272c10b4c2c86de4fcac758981388e7c'
 assert config==partition and p==info and t==topic=='/b2/scan' and typ=='gz.msgs.LaserScan'
 assert meta=='\t'.join((topic,typ,info))
 return info,meta
digest=m.assets.verify()
raw=(m.assets.REF/'fixture/SYNTHETIC/0.G').read_bytes()
print('manifest',digest,'G',m.sha(raw))
def test(spec):
 sid,domain,config=[spec[k] for k in ('sid','domain','partition')]
 assert uuid.UUID(sid).version==4 and config=='dp15_'+uuid.UUID(sid).hex
 info,meta=real(config)
 base=meta[:meta.rindex('\t')+1]
 proof=dict(session=sid,scene=WORLD,partition=config,domain=domain,world=1,link=2,isolated=True,
  epoch=1,manifest=digest,owners=dict(server='sv',bridge='br',collector='co'),
  transport={(ch,o):(o+ch,'ipc-'+o) for ch in ('scan','clock') for o in ('server','bridge','collector') if (ch,o)!=('clock','collector')},
  ros=dict(scan=('/','dp17_bridge','31'*16),clock=('/','dp17_bridge','42'*16)))
 graph=[('P','/b2/scan','sv','serverscan','gz.msgs.LaserScan','ipc-server'),
  ('S','/b2/scan','br','bridgescan','gz.msgs.LaserScan','ipc-bridge'),
  ('S','/b2/scan','co','collectorscan','gz.msgs.LaserScan','ipc-collector'),
  ('R','/scan','/','dp17_bridge','sensor_msgs/msg/LaserScan','31'*16),
  ('P','/clock','sv','serverclock','gz.msgs.Clock','ipc-server'),
  ('S','/clock','br','bridgeclock','gz.msgs.Clock','ipc-bridge'),
  ('R','/clock','/','dp17_bridge','rosgraph_msgs/msg/Clock','42'*16)]
 print('proof',proof,'graph',graph)
 w=m.Window(sid,1,digest,io.BytesIO(),pin_factory=lambda *a:m.measurement(*a,'SYNTHETIC'))
 def check(label,value):
  o=Observer(proof,sid,domain,config)
  o.graph(10,graph)
  try:o.source('G',value)
  except ValueError as e:why=str(e)
  else:why=None
  state=Stability(1,2)
  for j in range(21):state.add((1,2),j,j*10**7,(0.,)*12)
  c=Clock(1,0);c.update(9,1,900000000);c.update(10,1,10**9)
  cap=m.Capture(o,c,state,w,lambda:11)
  cap.event('G',11,1,raw,value)
  row=cap.scans[0]
  print(label,repr(value),'Observer.source',why,'Capture.event',row['status'],cap.errors,cap.jobs.qsize())
  assert (why,row['status'],cap.errors,cap.jobs.qsize()) in [(None,'admitted',[],1),('G','rejected',['G'],0)]
  return why
 actual=check('library',meta)
 control=check('config-only',base+config)
 if mode=='before':
  assert (actual,control)==('G',None)
  print('REPRODUCED')
  return
 assert (actual,control)==(None,'G') and info=='/'+config
 for name,x in [('near',config[:-1]+('0' if config[-1]!='0' else '1')),('other','dp15_'+uuid.uuid4().hex)]:
  assert uuid.UUID(x[5:]).version==4 and x!=config
  _,wrong=real(x)
  assert check(name,wrong)=='G'
 for name,x in [('none',None),('empty',''),('missing',base[:-1]),('blank',base),('slash',base+'/'),('extra',base+'/'+info),('repeat',base+'//'+info),('tail',meta+'/'),('inner',base+info[:9]+'/'+info[9:]),('hyphens',base+'/dp15_'+sid),('bad',meta[:-1]+'z'),('prefix',base+'x'+info),('suffix',meta+'x'),('tabs',meta+'\t'),('space',meta+' '),('topic',meta.replace('/b2/scan','/scan')),('type',meta.replace('LaserScan','Clock'))]:
  assert check(name,x)=='G'
 for val in [None,'',info,config+'/',config[1:],config+'x','/'+info]:
  try:Observer(dict(proof,partition=val),sid,domain,val)
  except ValueError as e:assert str(e)=='isolation';print('config',repr(val),'isolation')
  else:raise AssertionError(val)
 print('PASS',sid)
test(spec)
if mode=='after':test(json.loads((m.assets.REF/'partition/session.json').read_bytes()))
print(time.monotonic_ns())
