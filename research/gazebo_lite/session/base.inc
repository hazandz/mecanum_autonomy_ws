import threading
lock=threading.RLock()
import time, os, subprocess as sp, shlex, signal, json, datetime, math
from pathlib import Path
import rclpy
from rclpy.qos import qos_profile_sensor_data, QoSProfile, DurabilityPolicy
from sensor_msgs.msg import LaserScan
from rosgraph_msgs.msg import Clock
from tf2_msgs.msg import TFMessage
t0=time.monotonic()
def sec():return round(time.monotonic()-t0,3)
def log(*a):
 with lock:print(sec(),*a,flush=True)
cg=Path('/sys/fs/cgroup'+Path('/proc/self/cgroup').read_text().strip().split(':')[-1])
def met():
 m={s.split(':')[0]:int(s.split()[1]) for s in Path('/proc/meminfo').read_text().splitlines() if s.startswith(('MemAvailable','SwapFree'))}
 fs=os.statvfs('.')
 ev=dict(x.split() for x in (cg/'memory.events').read_text().splitlines())
 m.update(diskMiB=fs.f_bavail*fs.f_frsize//1048576,inodes=fs.f_favail,oom_kill=int(next(s.split()[1] for s in Path('/proc/vmstat').read_text().splitlines() if s.startswith('oom_kill '))),events=ev,scopeMiB=int((cg/'memory.current').read_text())//1048576,peakMiB=int((cg/'memory.peak').read_text())//1048576)
 m.update(load=os.getloadavg(),cpu=(cg/'cpu.stat').read_text().splitlines()[0])
 log('telemetry',json.dumps(m))
 return m
log(datetime.datetime.now().astimezone().isoformat(),cg)
log({k:os.environ.get(k) for k in ['ROS_DOMAIN_ID','GZ_PARTITION','GZ_IP','ROS_AUTOMATIC_DISCOVERY_RANGE','AMENT_PREFIX_PATH']})
init=met()
def health():
 assert os.getppid()==int(os.environ['MONITOR']) and not Path('stop').exists() and 0<=time.monotonic()-float(Path('pulse').read_text())<2
 stamp=time.monotonic()
 if stamp-getattr(health,'prev',0)>.12:
  Path('running.tmp').write_text(json.dumps([stamp,clock[-1] if globals().get('clock') else 0]))
  os.replace('running.tmp','running')
  health.prev=stamp
def safe(m):
 health()
 return m['MemAvailable']>0 and os.statvfs('.').f_bavail>0 and m['inodes']>0 and m['oom_kill']==init['oom_kill'] and m['events']['oom']=='0'
if not safe(init):raise RuntimeError('Dừng trước launch do tài nguyên')
children={}
def start(name,*args):
 log(name,shlex.join(args))
 with open(name+'.log','xb') as f:
  p=sp.Popen(args,stdout=f,stderr=sp.STDOUT,stdin=sp.DEVNULL,start_new_session=True)
 children[name]=p
 log(name,'pid',p.pid)
 return p
from gz.transport13 import Node
from gz.msgs10.twist_pb2 import Twist
from nav_msgs.msg import Odometry
from rclpy.serialization import serialize_message
from rosidl_runtime_py.convert import message_to_ordereddict
from pathlib import Path
world=os.path.abspath('boxes.sdf')
rclpy.init()
node=rclpy.create_node('b23_suite_observer')
gz=Node()
events=open('samples.jsonl','x',buffering=1)
clock=[]; scans=[]; tf=[]
def ns(t):return t.sec*10**9+t.nanosec
def emit(kind,t,**kw):
 with lock:print(json.dumps(dict(kind=kind,ns=t,wall=sec(),**kw),allow_nan=False),file=events)
def onclock(x):
 t=ns(x.clock)
 if clock and t<clock[-1]:raise RuntimeError('Clock giảm')
 clock.append(t);emit('clock',t)
def ontf(x):
 global mount
 for tr in x.transforms:
  if tr.child_frame_id=='lidar_frame':mount=tr
  tf.append(tr.child_frame_id);emit('tf',ns(tr.header.stamp),data=message_to_ordereddict(tr))
def onscan(x):
 raw[ns(x.header.stamp)]=x
 t=ns(x.header.stamp)
 if not scans:Path('first.cdr').write_bytes(serialize_message(x))
 scans.append(t)
 emit('scan',t,clock=clock[-1] if clock else None,frame=x.header.frame_id,amin=x.angle_min,amax=x.angle_max,inc=x.angle_increment,rmin=x.range_min,rmax=x.range_max,dt=x.time_increment,period=x.scan_time,r=[v if math.isfinite(v) else str(v) for v in x.ranges])
def odom(k,x):
 odoms[k][ns(x.header.stamp)]=x
 p=x.pose.pose;v=x.twist.twist;q=p.orientation
 emit(k,ns(x.header.stamp),full=message_to_ordereddict(x.twist.twist),pose=message_to_ordereddict(x.pose.pose),frame=x.header.frame_id,child=x.child_frame_id,x=p.position.x,y=p.position.y,z=p.position.z,yaw=math.atan2(2*(q.w*q.z+q.x*q.y),1-2*(q.z*q.z+q.y*q.y)),vx=v.linear.x,vy=v.linear.y,wz=v.angular.z)
subs=[node.create_subscription(Clock,'/clock',onclock,rclpy.qos.QoSProfile(depth=128,reliability=rclpy.qos.ReliabilityPolicy.BEST_EFFORT)),node.create_subscription(LaserScan,'/scan',onscan,qos_profile_sensor_data),node.create_subscription(TFMessage,'/tf_static',ontf,QoSProfile(depth=10,durability=DurabilityPolicy.TRANSIENT_LOCAL)),node.create_subscription(Odometry,'/ground_truth/odom',lambda x:odom('gt',x),qos_profile_sensor_data),node.create_subscription(Odometry,'/odom',lambda x:odom('odom',x),qos_profile_sensor_data)]
lib='/opt/ros/jazzy/lib/'
pub=None
zero=(0.,0.,0.)
seq=0
mode=Path('mode').read_text().strip()
readers={}
def send(phase,u):
 global seq
 if phase!='shutdown':health()
 seq+=1
 assert all(math.isfinite(v) and abs(v)<=.25 for v in u)
 if phase=='shutdown':
  assert u==zero
 else:
  assert phase in ('initial','Q23') and u==L.velocity(q)
  assert all(abs(v)<=m/1e6 for v,m in zip(u,cap,strict=True))
 msg=Twist();msg.linear.x,msg.linear.y,msg.angular.z=u
 t=clock[-1]
 if phase!='shutdown':
  assert pub.has_connections() and not node.get_publishers_info_by_topic('/cmd_vel') and not node.get_subscriptions_info_by_topic('/cmd_vel')
  if mode!='stock':
   meta=msg.header.data.add();meta.key='b23_seq';meta.value.append(str(seq))
   msg.header.stamp.sec,msg.header.stamp.nsec=divmod(t,10**9)
   time.sleep((0,.002,.007)[seq%3])
 issue=time.monotonic_ns()
 ok=pub.publish(msg)
 sent=time.monotonic_ns()
 emit('cmd',t,phase=phase,u=u,ok=ok,seq=seq,issue=issue,sent=sent,epoch=epoch)
 if mode!='stock' and phase!='shutdown':
  limit=time.monotonic()+1.
  for plugin in ('VelocityControl','MecanumDrive'):
   if plugin not in readers:readers[plugin]=open(Path.home()/(plugin+'.csv'))
   f=readers[plugin]
   while time.monotonic()<limit:
    index=f.tell();row=f.readline()
    if not row.endswith('\n'):
     f.seek(index);time.sleep(.0003);continue
    tag,mono,ns,it,num,*values=row.strip().split(',')
    if tag!='rx':continue
    assert (int(num),int(ns),tuple(map(float,values)))==(seq,t,tuple(u)) and int(mono)>=issue
    break
   else:raise TimeoutError(plugin)
  emit('barrier',t,seq=seq,mono=time.monotonic_ns())
 if not ok:raise RuntimeError('Gửi lệnh thất bại')
def graph():
 log('ROS',[(a,[i.node_name for i in node.get_publishers_info_by_topic(a)]) for a in ['/scan','/clock','/tf_static','/tf','/ground_truth/odom','/odom','/cmd_vel']])
 log('GZ',gz.topic_list())
