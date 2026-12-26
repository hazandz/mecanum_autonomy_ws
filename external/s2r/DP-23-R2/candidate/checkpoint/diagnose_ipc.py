"""Chẩn đoán riêng sequence bằng ba tiến trình của bộ thử. Không khởi tạo Node."""
import sys,os,select
from pathlib import Path
sys.path.insert(0,str(Path('src').resolve()))
import manager,isolation as iso
from channel import now,pair
from boundary import decode_graph
assert not manager.RUNTIME
parent=os.getpid()
s=('session',1,'hash','part',34,now(),parent)
rx=iso.Registry(s)
a,b=pair()
def get(sock):
 assert select.select([sock],[],[],3)[0]
 return sock.recv(256)
def reap(pid,fd):
 v=os.waitid(os.P_PIDFD,fd,os.WEXITED)
 os.close(fd)
 print('reap',pid,v.si_status,flush=True)
 assert v.si_pid==pid and v.si_uid==os.getuid() and v.si_code==os.CLD_EXITED and v.si_status==0
def deny(name,fn,*args):
 try:fn(*args)
 except ValueError as e:print('BÁC',name,e,flush=True)
 else:raise AssertionError(name)
observer=os.fork()
if not observer:
 a.close()
 try:
  assert get(b)==b'ready'
  rx.drain()
  pid,sv,birth=rx.registered['server']
  assert (sv,birth)==iso.identity(pid)[:2] and sv==parent
  ns=iso.spaces('self')
  rows=[(parent,iso.spaces(parent)),(os.getpid(),ns),(pid,iso.spaces(pid))]
  deny('ngoài danh sách',iso.group,{parent,os.getpid()},ns,rows)
  assert iso.group({parent,os.getpid(),pid},ns,rows)==sorted([parent,os.getpid(),pid])
  lines=iso.tagged(rx.active['server'],'server',pid,'part',34)
  raw=b'part\t34\nN\t/dp23_observer\nP\t/b2/scan\tu\tn\tgz.msgs.LaserScan\ta\nP\t/clock\tu\tq\tgz.msgs.Clock\tb\n'
  shot=decode_graph(raw,s[0],now())
  shot.update(actual={'server':[pid,sv,birth]},members=rx.registered,scene=rx.active['server'][4:],processes=[pid],owned=lines)
  iso.inventory(shot)
  deny('nguồn dư',iso.inventory,dict(shot,rows=shot['rows']+[shot['rows'][0]]))
  deny('thực thể dư',iso.inventory,dict(shot,scene=shot['scene']+[1]))
  deny('đổi chủ',iso.inventory,dict(shot,processes=[parent]))
  print('Nhận tách tiến trình',rx.sequence,lines,flush=True)
  b.send(b'checked')
  assert get(b)==b'wrong'
  deny('giả SCM',rx.drain)
  b.send(b'done')
 except BaseException as e:
  print('lỗi',repr(e),flush=True)
  os._exit(83)
 os._exit(0)
fd=os.pidfd_open(observer)
b.close()
r,w=pair()
pid=os.fork()
if not pid:
 w.close()
 try:
  assert get(r)==b'go'
  rx.send('server','info',['u','part',None,[['P','/b2/scan','u','n','gz.msgs.LaserScan','a'],
   ['P','/clock','u','q','gz.msgs.Clock','b']],['b2_training_arena','mecanum_b2','base_link','B2_GENERIC_2D_V1'],[1,2]])
  r.send(b'sent')
  get(r)
 except BaseException:os._exit(83)
 os._exit(0)
owner=os.pidfd_open(pid)
r.close()
try:
 rx.send('server','register',[pid,parent,iso.identity(pid)[1]])
 print('Bộ đếm sau gửi của cha',rx.sequence,flush=True)
 w.send(b'go')
 assert get(w)==b'sent'
 a.send(b'ready')
 assert get(a)==b'checked'
 rx.send('server','close',None)
 a.send(b'wrong')
 assert get(a)==b'done'
finally:
 w.close()
 a.close()
 try:reap(pid,owner)
 finally:reap(observer,fd)
