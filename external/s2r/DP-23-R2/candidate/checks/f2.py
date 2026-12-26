"""Đo cùng một ma trận trên hai bản. Chỉ thay biên I/O và đồng hồ tổng hợp."""
import sys
from pathlib import Path
sys.path.insert(0,str(Path('checks').resolve()))
from common import Channel,SessionLink,external_entry,m,SID,E,C,tag,SEC,dump,sha,DIGEST
folder=C/tag
folder.mkdir()
failed=[]
class Sender(Channel):
 def __init__(self,case):
  super().__init__(case)
  self.events=[]
 def emit(self,code,data):
  event=[self.t,code,data,True]
  self.events.append(event)
  if code=='receipt' and self.case=='empty':
   event[-1]='OSError'
   raise OSError()
  if (code=='receipt' and self.case in ('reject','offline')) or (code=='failure' and self.case=='offline'):
   event[-1]=False
   return False
  return super().emit(code,data)
 def cleanup(self,end):
  super().cleanup(end)
  return self.case!='earlier'

class Receiver(Channel):
 def __init__(self,source,root,answer=True,delta=None):
  super().__init__('ok')
  self.mail=list(source)
  self.root=root
  self.events=[]
  self.answer=answer
  self.delta=delta
 def wait_event(self,end):
  ev=super().wait_event(end)
  self.events.append([self.t,'wait',end,ev])
  # Sau cleanup, mô hình không còn tiến trình con trong lần kiểm tiếp theo.
  if ev==('stage',4):self.rows={}
  return ev
 def verify_receipt(self,r,end):
  value=(r['manifest']==DIGEST and r['session']==SID and r['epoch']==E
   and set(r['files'])=={'raw.ndjson','events.json','trace.json','comparison.ndjson'}
   and all(sha((self.root/k).read_bytes())==v for k,v in r['files'].items()))
  self.events.append([self.t,'verify',end,value])
  return value
 def ack(self,r,end):
  start=self.t
  if self.delta is not None:self.t=end+self.delta
  self.events.append([self.t,'ack',end,self.answer,start])
  return self.answer

def record(name,port,child,parent,ok):
 data=dict(name=name,emit=f.events,mail=f.mail,child=child,receive=port.events,parent=parent,
           end_ns=port.t,expected_met=ok)
 (folder/(name+'.json')).write_bytes(dump(data))
 print(name,'PASS' if ok else 'FAIL','phiên',child['errors'],'cha',parent['errors'],'ok',parent['ok'],'ns',port.t,flush=True)
 if not ok:failed.append(name)

for case,errors,first in [('reject',['notify'],'notify'),('empty',['OSError'],'OSError'),
                          ('offline',['notify','notify/failure'],'timeout'),('earlier',['cleanup'],'cleanup'),
                          ('success',[],None)]:
 root=C/(tag+'-'+case)
 f=Sender(case)
 child=m.Manager().run(f,SessionLink(f,0),SID,E,root)
 assert child['receipt']['callbacks']==222 and child['report']['ray_checks']==55000 and not child['ok']
 assert [(k,d) for t,k,d in f.mail[:4]]==[('stage',n) for n in range(1,5)]
 port=Receiver(f.mail,root)
 parent=external_entry(port,0,10,1000)
 tail=[z[1] for z in f.events[4:]]
 expected={'earlier':['failure'],'success':['receipt']}.get(case,['receipt','failure'])
 history=child['watchdog']
 if case=='success':delivery=history==[('submitted','receipt')]
 else:
  status='failed' if case=='offline' else 'submitted'
  delivery=(history==[('submitting','failure'),(status,'failure')] and
            f.events[-1][2]==errors[0] and f.events[-1][3]==(case!='offline'))
 ok=(child['errors']==errors and child['first']==next(iter(errors),None) and tail==expected and delivery
     and parent['first']==first and parent['ok']==(case=='success') and port.t==f.mail[3][0]+(15*SEC if case=='offline' else 0)
     and (first in ('timeout',None) or (parent['errors'].count(first)==1 and 'timeout' not in parent['errors'])))
 record('F21-'+case,port,child,parent,ok)

# Phát lại bốn stage có thật và giữ im lặng để đo timeout không phụ thuộc lỗi gửi.
port=Receiver(f.mail[:4],root)
p=external_entry(port,0,10,1000)
record('F21-silent',port,child,p,p['first']=='timeout' and not p['ok'] and port.t==f.mail[3][0]+15*SEC)
for answer in (False,True):
 for delta in (-1,0,1):
  port=Receiver(f.mail,root,answer,delta)
  p=external_entry(port,0,10,1000)
  expected=([] if answer else ['ACK'])+(['timeout'] if delta>=0 else [])
  ack=[v for v in port.events if v[1]=='ack']
  ok=(len(ack)==1 and port.t==ack[0][2]+delta==f.mail[3][0]+15*SEC+delta
      and p['errors']==expected and p['first']==next(iter(expected),None)
      and p['ok']==(not expected) and p['watchdog'][-1]==('ACK',not expected))
  record(f'F22-{answer}-{delta:+d}',port,child,p,ok)
print('Sai khác',failed)
sys.exit(int(bool(failed)))
