raise RuntimeError("PF02 chỉ cung cấp nguồn LITE, khóa phiên trực tiếp")
exec(open('base.inc').read())
import sys
sys.path.insert(0,str(Path.cwd().parents[1]/'ppo2d'))
sys.path.insert(0,str(Path.cwd().parent))
import sim_limiter as L, physics as ph,sensor as S, numpy as np
profile_path=Path.cwd().parent/'profile.json'
sim_op=json.loads(profile_path.read_text())
cap=L.operating_limit(sim_op)
L.require(cap==(249400,199275,250000),'trần DEV')

from gz.msgs10.world_control_pb2 import WorldControl
from gz.msgs10.boolean_pb2 import Boolean
from gz.msgs10.model_pb2 import Model
from gz.msgs10.contacts_pb2 import Contacts
from gz.msgs10.pose_v_pb2 import Pose_V
scene,epoch,p0,goal,box=json.load(open('case.json'))
odoms={'odom':{},'gt':{}}
dynamic={};raw={};wheels={};contacts={};nextmet=0
def stamp(m):return m.header.stamp.sec*10**9+m.header.stamp.nsec
bad_wire=set()
identity={}
def joint(m):
 t=stamp(m)
 with lock:
  emit('joint_raw',t,rx=time.monotonic_ns(),epoch=epoch,thread=threading.get_native_id(),wire=m.SerializeToString().hex())
  j={a.name:(a.axis1.position,a.axis1.velocity) for a in m.joint}
  if len(j)!=len(m.joint) or set(j)-{'Camera_Joint','Lidar_Joint'}!={'Wheel_'+w+'_Joint' for w in ('LF','RF','LB','RB')} or m.name!='ROBOT_URDF_final':bad_wire.add(t)
  if t in wheels:
   if wheels[t]!=j:bad_wire.add(t)
   return
  identity[t]=(epoch,m.id,tuple(sorted((a.name,a.id) for a in m.joint)))
  emit('joint',t,j=j)
  wheels[t]=j
exec(open('observe.inc').read())
def pose(m):
 for a in m.pose:
  dynamic[stamp(a)]=[list(b.value) for b in a.header.data]
  emit('dynamic',stamp(a),frame=[list(b.value) for b in a.header.data],x=a.position.x,y=a.position.y,qz=a.orientation.z,qw=a.orientation.w,wire=a.SerializeToString().hex())
gz.subscribe(Model,'/joint_states',joint)
for link,sensor in [('base_link','s3_d3_base_contact_sensor')]+[('Wheel_'+w+'_1','Wheel_'+w+'_1_contact') for w in ('LF','RF','LB','RB')]:
 gz.subscribe(Contacts,f'/world/wp06_scan_probe_world/model/ROBOT_URDF_final/link/{link}/sensor/{sensor}/contact',touch)
gz.subscribe(Pose_V,'/tf',pose)
def spin():
 global nextmet
 rclpy.spin_once(node,timeout_sec=.002)
 if sec()>=nextmet:
  if not safe(met()):raise RuntimeError('Tài nguyên')
  nextmet=sec()+.5
 for k,p in children.items():
  if p.poll()!=None and (k not in ('create','topic') or p.returncode):raise RuntimeError((k,p.returncode))
def wait(test,timeout=3):
 limit=sec()+timeout
 while not test():
  spin()
  if sec()>limit:raise TimeoutError((test.__code__.co_firstlineno,clock[-2:],scans[-3:],list(wheels)[-2:]))
def step(n,first=None):
 health()
 now=clock[-1] if clock else 0
 emit('step_request',now,n=n,mono=time.monotonic_ns())
 print(n,file=ctrl.stdin,flush=True)
 assert ctrl.stdout.readline().strip()=='True'
 target=now+n*10000000
 wait(lambda:clock and clock[-1]>=target and (first is None or all(t in odoms["gt"] and t in odoms["odom"] for t in range(now+first*10000000,target+1,10000000))),6)
 assert clock[-1]==target
 return target
exec((Path.cwd().parent/'panel/io.inc').read_text())
try:
 assert receive(2,15.)==b'OK'
 exec('if True:\n'+open('launch.inc').read())
 spawn=start('create',lib+'ros_gz_sim/create','-world','wp06_scan_probe_world','-file',os.path.abspath('model.urdf'),'-name','ROBOT_URDF_final','-allow_renaming','false','-x',str(p0[0]),'-y',str(p0[1]),'-z','0.1','-Y',str(p0[2]))
 wait(lambda:spawn.poll()==0,12)
 pub=gz.advertise('/cmd_vel',Twist)
 wait(lambda:pub.has_connections(),5)
 check=start('topic','gz','topic','-i','-t','/cmd_vel')
 wait(lambda:check.poll()==0)
 graph()
 import re
 out=Path('topic.log').read_text()
 assert out.count('gz.msgs.Twist')==3 and out.count('tcp://127.0.0.1:')==3
 assert not node.get_publishers_info_by_topic('/cmd_vel') and not node.get_subscriptions_info_by_topic('/cmd_vel')
 ctrl=sp.Popen([sys.executable,'control.inc'],stdin=sp.PIPE,stdout=sp.PIPE,text=True,start_new_session=True)
 children['control']=ctrl
 log('control pid',ctrl.pid)
 batch=Path('batch').exists()
 cases=json.load(open('scenes.json'))
 for index,case in enumerate(['open','left','right','wideL','wideR'] if batch else [scene]):
  if index:
   assert q==L.REST and not hit and not box and max(map(abs,readfk(finish)))<1e-7
   assert all(max(map(abs,readfk(finish-i*dt)))<1e-7 for i in range(21))
   p0,goal,_=cases[case]
   before=clock[-1]
   print('pose',*p0[:2],file=ctrl.stdin,flush=True)
   assert ctrl.stdout.readline().strip()=='True'
   epoch+=1
   emit('set_pose',before,epoch=epoch,p0=p0,goal=goal,mono=time.monotonic_ns())
  (Path.home()/'epoch.new').write_text(f'{epoch} {clock[-1] if clock else 0}')
  os.replace(Path.home()/'epoch.new',Path.home()/'epoch')
  emit('begin',clock[-1] if clock else 0,epoch=epoch,case=case,p0=p0,goal=goal,box=box)
  exec(open('experiment.inc').read())
  emit('end_episode',finish,epoch=epoch,index=index,hit=hit)
 if not fault:graph()
finally:
 Path('closing').touch()
 exec('if True:\n'+open('close.inc').read())
 events.close()

 assert arc==0
