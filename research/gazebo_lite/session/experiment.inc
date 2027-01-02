exec(open('obs.inc').read())
import ast
from types import SimpleNamespace
from local_training_reset import Reset
from b23_runner import r02b_admission_release_target_ns
axes={'open':[1,-1],'left':[2],'right':[-2],'wideL':[3],'wideR':[-3],'probe':[1],'rest':[0]}[scene]
def collision(t):
 return [p for p in contacts.get(t,[]) if not (len(p)==2 and "ground_plane::link::collision" in p and any(a.startswith("ROBOT_URDF_final::Wheel_") for a in p))]
def floor(t):
 return {a.split('::')[1] for p in contacts.get(t,[]) if 'ground_plane::link::collision' in p for a in p if a.startswith('ROBOT_URDF_final::Wheel')}=={'Wheel_'+i+'_1' for i in ('LF','RF','LB','RB')}
def checkrows(t):
 return dynamic.get(t)==[['odom'],['base_link']] and t in wheels and t in odoms['gt'] and t in odoms['odom'] and floor(t) and complete(t) and odoms['odom'][t].header.frame_id=='odom' and odoms['odom'][t].child_frame_id=='base_link'
for i in range(12):step(10,None if i<9 else 10 if i==9 else 1)
origin=clock[-1]
wait(lambda:origin in raw and checkrows(origin))
assert 'lidar_frame' in tf and scans[-4:]==[origin-j*10*dt for j in (3,2,1,0)]
assert mount.header.frame_id=='base_link' and list(message_to_ordereddict(mount.transform.translation).values())==[S.OFFSET,0.,.14] and list(message_to_ordereddict(mount.transform.rotation).values())==[0.,0.,0.,1.]
assert origin==r02b_admission_release_target_ns(origin-10*dt,10*dt)
# Cửa sổ đo độc lập trước hành động, dùng thứ tự mẫu clock tăng thực.
ticks=list(dict.fromkeys(clock))
assert ticks[-21:]==list(range(origin-20*dt,origin+1,dt))
window=[]
for t in ticks[-21:]:
 assert checkrows(t) and not collision(t)
 x=odoms['gt'][t];p=x.pose.pose;v=x.twist.twist;r=p.orientation
 a=math.atan2(2*(r.w*r.x+r.y*r.z),1-2*(r.x*r.x+r.y*r.y))
 b=math.asin(2*(r.w*r.y-r.z*r.x))
 c=math.atan2(2*(r.w*r.z+r.x*r.y),1-2*(r.y*r.y+r.z*r.z))
 pos=(p.position.x,p.position.y,c)
 gap=ph.gap(pos,box)[0]
 assert math.dist(pos,p0)<.01 and abs(a)<.05 and abs(b)<.05 and gap>(0 if scene=='probe' else .05)
 window.append(SimpleNamespace(iteration=ticks.index(t),stamp_ns=t,x_m=pos[0],y_m=pos[1],z_m=p.position.z,roll_rad=a,pitch_rad=b,yaw_rad=c,linear_xyz_mps=(v.linear.x,v.linear.y,v.linear.z),angular_xyz_radps=(v.angular.x,v.angular.y,v.angular.z),contact_healthy=floor(t),contact_active=bool(collision(t)),footprint_clear=gap>.05))
Reset.validate_standstill_window(window)
assert max(map(abs,readfk(origin)))<.01
emit('reset',origin,epoch=epoch,gap=gap,n=len(window))
sys.path.insert(0,str(Path.cwd().parent))
import domain as dom
postfile=open(Path.home()/'phase.tsv')
import fresh_check
freshfile=open(Path.home()/'fresh.tsv')
known=None
def physical(k):
 global known
 while True:
  line=postfile.readline()
  dom.need(line.endswith('\n'),'S_MISSING')
  row=line.split()
  if row[0]!='post' or int(row[2])<k:continue
  dom.need(len(row)==37 and int(row[1])*dt==int(row[2])==k and int(row[3])==dt,'PHASE')
  def vec(i):return tuple(float.fromhex(x) for x in row[8+i:23:4])
  body=dom.project(tuple(float.fromhex(x) for x in row[23:36]))
  dom.need(vec(0)==rates(wheels[k],0) and vec(1)==rates(wheels[k],1),'WIRE')
  emit('physical',k,body=list(map(float,body)),epoch=epoch)
  import uncertainty
  uncertainty.verify(tuple(float.fromhex(x) for x in row[23:36]))
  while True:
   line=freshfile.readline()
   dom.need(line.endswith('\n'),'FRESH_MISSING')
   rec=line.split()
   if int(rec[1])>=k:break
  sample=fresh_check.check(rec,k,row[6],known)
  dom.need(int(row[-1])<=int(rec[4])<=time.monotonic_ns(),'FRESH_TIME')
  known=rec[2:4]
  emit('witness',k,body=list(map(float,sample)),epoch=epoch,ids=known,frame='base_link',source='ECM/WorldVelocity/offset0',units=['m/s','m/s','rad/s'],quality='OK')
  return
def admit(k,code):
 global admitted
 admitted=None
 with lock:
  dom.need(not bad_wire and identity[k]==identity[k-dt]==identity[origin] and identity[k][0]==epoch,'WIRE_ID')
 v=readfk(k)
 meta=(epoch,k-dt,k,'GZ/Model/joint_states','base_link','rad','rad/s','LF RF LB RB','OK')
 emit('before',k,meta=meta,v=v,code=code)
 dom.provenance(meta,k,epoch)
 physical(k)
 e=dom.lattice(rates(wheels[k-dt],0),rates(wheels[k],0),rates(wheels[k],1),code,v)
 emit('checked',k,residual=e,epoch=epoch)

 if k>origin:
  for name,stream0 in extra.items():
   while True:
    r=stream0.readline()
    dom.need(r.endswith('\n'),'APPLY_MISSING')
    kind,mono,stamp0,it,seq0,*values=r.strip().split(',')
    if kind!='apply' or int(stamp0)<k:continue
    dom.need(int(seq0)==seq and int(stamp0)==k==int(it)*dt,'APPLY_TIME')
    want=L.velocity(q)
    if name=='MecanumDrive':want=tuple(map(float,ph.wheels(want)))
    dom.need(all(abs(float(a)-b)<1e-7 for a,b in zip(values,want,strict=True)),'APPLY')
    break
 admitted=(epoch,k,v)
variant='B'
extra={a:open(Path.home()/(a+'.csv')) for a in ('VelocityControl','MecanumDrive')}

q=L.REST
admit(origin,(0,0,0))
smoke_begin=time.monotonic()
send('initial',L.velocity(q))
issued=(epoch,clock[-1],q)
est=tuple(x+y for x,y in zip(p0,json.load(open('bias.json')),strict=True))
hit=False
exec((Path.cwd().parent/'panel/evaluator.inc').read_text())
fault=False
for j in range(6150):
 t=clock[-1]
 assert t==origin+2*j*dt and pub.has_connections()
 if j%5==0:
  wait(lambda:t in raw)
  assert scans[-1]==t and scans[-2]==t-10*dt
  z=encode(epoch,origin,t,raw[t],(epoch,t,est,readfk(t)),issued,goal)
  emit('obs',t,epoch=epoch,pose=est,v=readfk(t),issued=issued[1],z=z.tolist())
  target=infer(z,t)
 if j:
  q=L.update(q,target,t-issued[1],sim_op=sim_op)
  assert not node.get_subscriptions_info_by_topic('/cmd_vel')
  send('Q23',L.velocity(q))
  issued=(epoch,clock[-1],q)
 finish=step(2)
 wait(lambda:checkrows(finish) and checkrows(t+dt))
 for k in (t+dt,finish):
  assert checkrows(k) and k in clock
  try:admit(k,tuple(a for a,b in q))
  except ValueError as ex:
   emit('reject',k,epoch=epoch,reason=str(ex),mono=time.monotonic_ns())
   fault=True
  v=readfk(k)
  est=ph.advance(est,v,.01)
  emit('fk',k,v=v,p=est)
  consume(k)
  if collision(k):
   emit('collision',k,pairs=collision(k),epoch=epoch,consumer=time.monotonic_ns(),clock_at_consume=clock[-1]);hit=True
  observe_tick(k)
 if fault:
  reason='INVALID';break
 if hit:
  reason='collision';break
 if success and finish==success+3000000000:break
 if not success and reason:break
else:raise RuntimeError('Thiếu điều kiện kết thúc')
assert not node.get_publishers_info_by_topic('/cmd_vel') and not node.get_subscriptions_info_by_topic('/cmd_vel')
if not fault and finish%(10*dt)==0:wait(lambda:finish in raw)
emit('outcome',finish,reason=reason,success=success,hit=hit,epoch=epoch)
log('Đánh giá',model,reason,success,finish)
