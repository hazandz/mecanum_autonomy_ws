#!/__S2R_A__/DP-14/venv/bin/python -IB
"""Điều phối một phiên duy nhất, không có cờ cấp quyền."""
import os,sys,time,signal
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
import manager as m,storage
from host import Host,serve
from channel import Channel,report,now
from guards import SEC
from wire import require
from contracts import dump
from boundary import Live

class Integration:
 boundary=Live
 kind='LIVE'
 def passive(self,spec):
  from boundary import NativeGraph
  from isolation import Registry
  self.registry=Registry(spec)
  return NativeGraph(spec,self.home,self.pin,self.registry)
 def create(self,role,spec):
  require(m.RUNTIME,'RUNTIME_NOT_APPROVED')
  owner=self.boundary(role,spec[4],spec[3],self.home,self.pin)
  owner.registry=self.registry
  return owner
 def native(self,host):
  require(m.RUNTIME,'RUNTIME_NOT_APPROVED')
  return m.Native(host)
 def manager(self,host,root):
  from watchdog import SessionLink
  io=self.native(host)
  require(io.kind==self.kind,'boundary')
  return m.Manager().run(io,SessionLink(host,host.start),host.sid,host.epoch,root)
 def process(self,role,spec,channels,link,err):
  sid,epoch,digest,part,domain,start,parent=spec
  k,payload=link.recv(start+35*SEC)
  require(k=='bind','bind')
  pins={r:tuple(row) for r,row in payload.items()}
  require(pins[role][0]==os.getpid() and m.assets.verify()==digest,'binding')
  require(hasattr(self,'phases'),'phase/unavailable')
  b=self.opened if role!='collector' else self.create(role,spec)
  b.phases=self.phases
  require(b.kind==self.kind,'kind')
  if role!='collector':
   serve(b,Channel(channels[role],sid,pins['collector'][0]),start+90*SEC)
  else:
   host=Host(b,spec,{r:Channel(ch,sid,pins[r][0]) for r,ch in channels.items()},link,pins,err)
   root=storage.session(sid)/'writer'
   require(self.home==root.parent and storage.pin(self.home)==self.pin,'root')
   result=self.manager(host,root)
   if root.exists():
    result['post']=host.history
    result['post_payload']=host.post_payload
    result['effective']=getattr(host,'effective',None)
    result['witness']=self.phases.log
    if not result['errors']:self.phases.complete()
    import receipts
    h=storage.save(root/'manager.json',dump(result))
    receipts.emit(self.records,dict(pid=os.getpid(),manager=h,at=now()))
   if result['errors']:
    error=ValueError('session/failed')
    acc=result['receipt'].get('accounting',{})
    if ('writer/timeout' in result['errors'] or 'drain/timeout' in result['errors']) and (
         acc.get('unfinished') or acc.get('joined') is False):error.stop_code=82
    if acc.get('active_callbacks') and 'detach/timeout' in result['errors']:error.stop_code=81
    raise error
  link.send('done',role)
 def verify(self,root,receipt,spec):
  sid,epoch,digest=spec[:3]
  require(root==storage.session(sid)/'writer' and storage.pin(self.home)==self.pin,'verify/path')
  require({x.name for x in root.iterdir()}=={'manager.json','raw.ndjson','events.json','trace.json','comparison.ndjson'},'verify/files')
  require((receipt['session'],receipt['epoch'],receipt['manifest'],receipt['kind'])==
          (sid,epoch,digest,self.kind),'receipt/id')
  require(receipt['accounting']['complete'] is True,'receipt/accounting')
  require(all(receipt[k] is True for k in ('drain','flush','fsync','readback','detached','clean','window','observed'))
          and receipt['callbacks']-receipt['before_stability']==222,'receipt/incomplete')
  files=receipt['files']
  require(set(files)=={'raw.ndjson','trace.json','comparison.ndjson','events.json'},'files')
  for name,h in files.items():require(m.sha(storage.load(root/name))==h,'readback/'+name)
  binding=m.parse(storage.load(root/'events.json'))['binding']
  require(binding['isolated'] is True and (binding['session'],binding['epoch'],binding['manifest'],
          binding['partition'],binding['domain'])==spec[:5],'binding')
  result=m.parse(storage.load(root/'manager.json'))
  require(result['receipt']==receipt and not result['errors'],'manager')
  r=result['report']
  require(r['classification']=='DIAGNOSTIC_ONLY' and r['complete'] is r['common_loss_excluded'] is False
          and r['window_consistent'] is True and r['callbacks']==r['persisted']==222 and
          (r['warmup'],r['main'],r['ray_checks'])==(10,100,55000),'report')

def main():
 import packet
 result=packet.run_authorized(Integration)
 print(dump(result).decode())
 return 0 if result.get('accepted') else 83
if __name__=='__main__':sys.exit(main())
