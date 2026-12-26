"""Lời gọi native chỉ nằm sau hai khóa nguồn. Không nhận thư viện qua CLI."""
import os,ctypes as c,threading
import manager as m,storage
from manager import assets,require
from host import remember

class Live:
 kind='LIVE'
 def __init__(self,role,domain,partition,home,pin):
  require(m.RUNTIME,'RUNTIME_NOT_APPROVED')
  os.environ.clear()
  storage.enter(home,pin)
  require(home.resolve()==home and home.stat().st_uid==os.getuid() and home.stat().st_mode&0o777==0o700,'home')
  os.chdir(home)
  os.environ.update(HOME=str(home),TMPDIR=str(home),ROS_DOMAIN_ID=str(domain),
   ROS_AUTOMATIC_DISCOVERY_RANGE='LOCALHOST',GZ_PARTITION=partition,GZ_IP='127.0.0.1',
   AMENT_PREFIX_PATH=str(assets.R),GZ_SIM_RESOURCE_PATH=os.pathsep.join(map(str,[assets.D,assets.D/assets.ct.ROBOT/'models'])),
   GZ_SIM_SYSTEM_PLUGIN_PATH=str(assets.C/'native'))
  self.lib=l=c.CDLL(str(assets.C/'native/libhost.so'))
  ptr=c.c_void_p
  for fn,ret,args in [(l.new_config,ptr,[]),(l.start_owner,ptr,[ptr,c.c_char_p,c.c_uint]),
      (l.gz_node,ptr,[ptr]),(l.ros_node,ptr,[ptr]),(l.local_info,c.c_char_p,[ptr]),(l.end_owner,c.c_bool,[ptr])]:
   fn.argtypes=args
   fn.restype=ret
  self.domain,self.role=domain,role
  self.home,self.partition=home,partition
  self.error_lock=threading.Lock()
  self.error=None
  self.entities=None
 def forwarder(self,post):
  def send(w,l,i,t,x):
   try:
    require(x is not None and (self.entities is None or self.entities==[w,l]),'postupdate')
    self.entities=[w,l]
    post([w,l,i,t,x])
   except BaseException as e:remember(self,e)
  return send
 def effective(self):
  from bindings import effective
  return effective(self.role,self.home,self.domain,self.partition)
 def open(self,post):
  config=yaml=None
  if self.role=='server':
   config=self.lib.new_config()
   require(config,'config')
   send=self.forwarder(post)
   self.keep=m.configure_server(config,send)
  if self.role=='bridge':yaml=os.fsencode(assets.D/assets.ct.BRIDGE)
  self.obj=self.lib.start_owner(config,yaml,self.domain)
  require(self.obj,'startup')
  if self.role=='collector':
   self.gz_node=self.lib.gz_node(self.obj)
   self.ros_node=self.lib.ros_node(self.obj)
 def attach(self,io,relay,epoch):
  require(m.RUNTIME,'RUNTIME_NOT_APPROVED')
  io._connect(relay,epoch,c.CDLL(str(assets.C/'native/libingress.so')))
 def info(self):
  if self.error:raise self.error
  raw=self.lib.local_info(self.obj)
  require(raw is not None,'native/info')
  if not raw or self.role=='server' and not self.entities:return None
  head,*rows=raw.decode().splitlines()
  uid,part,domain=head.split('\t')
  data=[uid,part,int(domain) if domain else None,[r.split('\t') for r in rows]]
  if self.role=='collector':
   data.append([row[1:] for row in data[3] if row[0]=='D'])
   data[3]=[row for row in data[3] if row[0]!='D']
  if self.role=='server':
   scene=self.keep[0].observed_scene
   scene.argtypes=[]
   scene.restype=c.c_char_p
   measured=scene()
   require(measured,'probe/scene')
   data.extend([measured.decode().splitlines(),self.entities])
  from host import endpoint
  if not endpoint(self.role,data,self.partition,self.domain):return None
  self.binding=self.effective()
  self.registry.send(self.role,'info',data)
  return data
 def pump(self):pass
 def close(self):
  try:require(self.lib.end_owner(self.obj),'shutdown')
  except BaseException as e:remember(self,e)
  if self.error is not None:raise self.error
  if self.role!='observer':self.registry.send(self.role,'close',None)

class NativeGraph:
 def __init__(self,spec,home,pin,registry):
  self.registry=registry
  self.spec,self.home,self.pin=spec,home,pin
 def start(self):
  self.owner=Live('observer',self.spec[4],self.spec[3],self.home,self.pin)
  lib=self.owner.lib
  lib.start_observer.argtypes=[c.c_uint]
  lib.start_observer.restype=c.c_void_p
  lib.passive_info.argtypes=[c.c_void_p]
  lib.passive_info.restype=c.c_char_p
  self.owner.obj=lib.start_observer(self.spec[4])
  require(self.owner.obj,'observer/start')
  self.binding=self.owner.effective()
 def snapshot(self,phase):
  from channel import now
  raw=self.owner.lib.passive_info(self.owner.obj)
  require(raw,'observer/unavailable')
  shot=decode_graph(raw,self.spec[0],now())
  return self.registry.observe(shot,phase)
 def close(self):self.owner.close()

def decode_graph(raw,sid,at):
 head,*lines=raw.decode().splitlines()
 part,domain=head.split('\t')
 rows=[x.split('\t') for x in lines]
 names=[x[1] for x in rows if x[0]=='N' and len(x)==2]
 names.remove('/dp23_observer')
 require(all(len(x)==(2 if x[0]=='N' else 6) for x in rows),'observer/format')
 return dict(at=at,session=sid,partition=part,domain=int(domain),nodes=sorted(names),
             rows=[x for x in rows if x[0]!='N'])
