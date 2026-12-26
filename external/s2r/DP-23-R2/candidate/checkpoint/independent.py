"""Ánh xạ thật của interpreter, không gọi middleware. Biên IPC cô lập."""
import sys,os
from pathlib import Path as P
sys.path.insert(0,str(P('src').resolve()))
import session_main,packet,bindings as b,isolation as iso,storage
from contracts import dump,sha,parse
from channel import now
from boundary import decode_graph
assert not packet.m.RUNTIME and packet.LIVE_AUTHORITY is None
def deny(label,fn,*args):
 try:fn(*args)
 except (ValueError,KeyError,OSError) as e:print('BÁC',label,repr(e),flush=True)
 else:raise AssertionError(label)
env=b.expected_env(storage.ZONE,34,'fixture')
os.environ.clear()
os.environ.update(env)
observed=b.effective('interpreter',storage.ZONE,34,'fixture')
assert any('/_ctypes.' in p for p in observed['verified'])
print('PASS effective',dump(observed).decode(),flush=True)
actual=b.mapped()
for role in ('observer','server','collector','bridge'):
 want=b.required(role)
 assert set(actual)<set(want)
 for p,h in want.items():b.check(p,h)
 print('ELF',role,len(want),sha(dump(want)))
 deny(role+'/thiếu native',b.verify_maps,want,actual)
deny('ngoài danh mục',b.verify_maps,observed['verified'],dict(actual,other=None))
deny('SHA',b.check,sys.executable,'0'*64)
deny('thiếu đường dẫn',b.check,str(storage.ZONE/'absent'),'0'*64)
deny('sai miền',b.effective,'interpreter',storage.ZONE,35,'fixture')
deny('vai trò',b.required,'unknown')
spec=('session',1,'hash','part',34,now(),os.getpid())
s=decode_graph(b'part\t34\nN\t/dp23_observer\n','session',now())
deny('R1 thiếu kiểm kê',iso.inventory,s)
registry=iso.Registry(spec)
here=os.getpid()
ns=iso.spaces(here)
assert iso.group({here},ns,[(here,ns)])==[here]
deny('thiếu PID',iso.group,{here},ns,[])
deny('khác IPC',iso.group,{here},ns,[(here,[ns[0],-1])])
r,w=os.pipe()
a,z=os.pipe()
pid=os.fork()
if not pid:
 os.close(w)
 os.close(a)
 try:
  os.read(r,1)
  registry.send('server','info',['u','part',None,[['P','/b2/scan','u','n','gz.msgs.LaserScan','a'],
   ['P','/clock','u','q','gz.msgs.Clock','b']],['b2_training_arena','mecanum_b2','base_link','B2_GENERIC_2D_V1'],[1,2]])
  os.write(z,b'x')
  os.read(r,1)
 except BaseException:os._exit(83)
 os._exit(0)
os.close(r)
os.close(z)
fd=os.pidfd_open(pid)
try:
 birth=iso.identity(pid)[1]
 registry.send('server','register',[pid,here,birth])
 os.write(w,b'x')
 assert os.read(a,1)==b'x'
 registry.drain()
 assert registry.registered=={'server':[pid,here,birth]}
 lines=iso.tagged(registry.active['server'],'server',pid,'part',34)
 assert len(lines)==2
 rows=[(here,ns),(pid,iso.spaces(pid))]
 deny('tiến trình ngoài danh sách',iso.group,{here},ns,rows)
 assert iso.group({here,pid},ns,rows)==sorted([here,pid])
 shot=dict(s,actual=registry.registered,members=registry.registered,scene=registry.active['server'][4:],
           processes=[pid],owned=lines,rows=[v[1:] for v in lines])
 iso.inventory(shot)
 deny('nguồn dư',iso.inventory,dict(shot,rows=shot['rows']+[shot['rows'][0]]))
 deny('thực thể dư',iso.inventory,dict(shot,scene=shot['scene']+[1]))
 deny('đổi chủ',iso.inventory,dict(shot,processes=[here]))
 registry.send('server','close',None)
 deny('giả SCM',registry.drain)
 print('PASS IPC',pid,birth,lines)
finally:
 os.close(w)
 os.close(a)
 info=os.waitid(os.P_PIDFD,fd,os.WEXITED)
 assert info.si_pid==pid and info.si_code==os.CLD_EXITED and info.si_status==0
 os.close(fd)
