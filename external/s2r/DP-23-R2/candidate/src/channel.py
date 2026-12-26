"""Kênh riêng từng cặp, kiểm chứng danh tính người gửi trên từng gói."""
import os,socket,struct,time,select
import manager,threading
from contracts import parse,dump
from wire import require
from guards import SEC
now=time.monotonic_ns
def pair():
 a,b=socket.socketpair(socket.AF_UNIX,socket.SOCK_SEQPACKET)
 for sock in (a,b):
  sock.setblocking(False)
  sock.setsockopt(socket.SOL_SOCKET,socket.SO_PASSCRED,1)
 return a,b

class Channel:
 def __init__(self,sock,sid,peer):
  self.sock,self.sid,self.peer=sock,sid,peer
  self.tx=self.rx=0
  self.lock=threading.Lock()
 def send(self,k,data):
  with self.lock:return self._send(k,data)
 def failure(self,fd,value,notes):
  # Cùng khóa với send. tx đếm đúng số gói đã gửi trước khi ghi ống.
  with self.lock:
   report(fd,value,self.tx)
   for note in notes:report(fd,note,self.tx)
   return self._send('failure',value)
 def _send(self,k,data):
  raw=dump([self.sid,self.tx,k,data])
  require(len(raw)<=65536 and self.sock.send(raw)==len(raw),'send')
  self.tx+=1
  return True
 def recv(self,end=0):
  if end:
   require(select.select([self.sock],[],[],max(0,(end-now())/SEC))[0],'ipc/timeout')
  raw,anc,flags,_=self.sock.recvmsg(65536,socket.CMSG_SPACE(12))
  if not raw:raise EOFError('disconnect')
  require(not flags and len(anc)==1 and anc[0][:2]==(socket.SOL_SOCKET,socket.SCM_CREDENTIALS)
          and struct.unpack('3i',anc[0][2])[:2]==(self.peer,os.getuid()),'credentials')
  sid,n,k,value=parse(raw)
  require(sid==self.sid and type(n) is int and n==self.rx and type(k) is str,'sequence')
  self.rx+=1
  return k,value

def report(fd,err,position=None):
 # Ống riêng, ghi nguyên tử ngay cả khi kênh chính đã đóng.
 prefix=b'- ' if position is None else str(position).encode()+b' '
 raw=prefix+(str(err) or type(err).__name__).encode()[:1000].replace(b'\n',b' ')+b'\n'
 try:os.write(fd,raw)
 except OSError:pass
