import sys,time
from pathlib import Path
sys.path.insert(0,str(Path('checks').resolve()))
from common import *
# Sự kiện đầu được giao đúng mốc hết hạn. Ghi thêm vi phạm thời gian.
p=Channel('ok')
p.mail=[(35*SEC,'failure','origin')]
r=external_entry(p,0,10,1000)
print('biên',r['errors'])
# Giao failure rồi census thay đổi trong cùng lượt chờ.
class Changed(Channel):
 def wait_event(self,end):
  event=super().wait_event(end)
  if event:self.rows[11]=(10,1000,999,51,11)
  return event
p=Changed('ok')
p.mail=[(1,'failure','origin')]
r2=external_entry(p,0,10,1000)
print('census',r2['errors'])
class Unconfirmed(m.Native):
 kind='SYNTHETIC'
 def __init__(self,port):super().__init__(port)
 def bind(self,cap,epoch):
  self.cap=cap
  raise ValueError('bind')
 def detach(self,end):return False
 def cleanup(self,end):return False
f=Channel('ok')
obj=Unconfirmed(f)
rr=session(obj,'pending',SessionLink(f,obj.now()))
print('luồng ghi',obj.cap.worker.is_alive(),obj.cap.w.sink.closed)
if tag=='v1':
 assert r['first']=='timeout' and r2['first']=='reuse' and obj.cap.worker.is_alive()
 obj.cap.finish(obj.now()+SEC)
 obj.cap.w.sink.close()
else:
 assert rr['first']=='bind' and not rr['receipt']['detached'] and not rr['receipt']['clean']
 assert r['first']==r2['first']=='origin' and 'timeout' in r['errors'] and 'reuse' in r2['errors']
 assert not obj.cap.worker.is_alive() and obj.cap.w.sink.closed
 print('PASS tình huống trùng lỗi')
