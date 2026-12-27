"""Tái tính ngoại tuyến theo header ROS, không khởi tạo DDS."""
import sys,sqlite3,json,csv,math,numpy as np
from pathlib import Path
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from rclpy.serialization import deserialize_message
from sensor_msgs.msg import Imu
from std_msgs.msg import String
t=sys.argv[1];d=Path('raw')/t;o=Path('deliver/CALIBRATION-03')
if t=='D01B':d=Path(sys.argv[2])/'04_lidar/bg_raw'
db=sqlite3.connect('file:'+str(next((d/'bag').glob('*.db3')))+'?mode=ro&immutable=1',uri=True)
data={};cal=[];idx=[json.loads(v) for v in (d/'index.jsonl').read_text().splitlines()]
records=list(db.execute('select name,timestamp,data from messages m join topics t on t.id=m.topic_id order by m.id'))
assert len(idx)==len(records)
for x,(topic,w,b) in zip(idx,records):
 assert topic==x[-1] and w==x[1]
 if topic.endswith('calib_status'):cal.append([w,deserialize_message(b,String).data]);continue
 if not topic.startswith('/bno055/imu'):continue
 m=deserialize_message(b,Imu);g=m.angular_velocity;a=m.linear_acceleration;q=m.orientation
 assert m.header.frame_id=='imu_link' and m.header.stamp.sec*10**9+m.header.stamp.nanosec==x[3]
 data.setdefault(topic,[]).append([w,x[2],x[3],g.x,g.y,g.z,a.x,a.y,a.z,q.x,q.y,q.z,q.w,*m.angular_velocity_covariance,*m.linear_acceleration_covariance,*m.orientation_covariance])
print('status',len(cal),cal[-1:] if cal else [])
summary={}
for topic,rows in data.items():
 name=topic.split('/')[-1]; u=np.array([r[:3] for r in rows],dtype=np.int64)
 times=(u[:,2]-u[0,2])/1e9
 g=np.array([r[3:6] for r in rows]);q=np.array([r[9:13] for r in rows])
 assert np.isfinite(g).all() and np.all(np.diff(times)>0)
 x,y,z,w=q.T
 yaw=np.unwrap(np.arctan2(2*(w*z+x*y),1-2*(y*y+z*z)))
 dt=np.diff(times); i=np.where(np.max(abs(g),axis=1)>.075)[0]
 l=max(0,int(i[0])-50) if len(i) else 0
 h=min(len(g)-1,int(i[-1])+50) if len(i) else len(g)-1
 bias=g[:150].mean(0) if len(i) else g.mean(0)
 angles=np.vstack([np.zeros(3),np.cumsum(dt[:,None]*(g[1:]+g[:-1])/2,axis=0)])*180/math.pi
 net=angles[h]-angles[l];correct=net-np.rad2deg(bias*(times[h]-times[l]))
 def stats(v):return np.percentile(v,[0,50,95,99,100]).tolist()
 result=dict(n=len(g),window=[l,h],active=len(i),bias=bias.tolist(),sd=np.std(g[:150] if len(i) else g,axis=0,ddof=1).tolist(),integral_deg=net.tolist(),bias_corrected_deg=correct.tolist() if len(i) else None,quat_delta_deg=np.rad2deg(yaw[h]-yaw[l]) if name=='imu' else None,header_ms=stats(dt*1e3),arrival_ms=stats(np.diff(u[:,1])*1e-6),age_ms=stats((u[:,0]-u[:,2])*1e-6),over30ms=int(sum(dt>.03)),norm_bad=int(sum(abs(np.linalg.norm(q,axis=1)-1)>.001)) if name=='imu' else None)
 summary[name]=result;print(name,result)
 if t=='D01B':continue
 with (o/(t+'_'+name+'.csv')).open('w') as f:
  writer=csv.writer(f,lineterminator='\n')
  writer.writerow('wall_ns steady_ns header_ns gx gy gz ax ay az qx qy qz qw'.split()+[f'{k}_{j}' for k in ('cov_g','cov_a','cov_q') for j in range(9)])
  writer.writerows(rows)
 if name=='imu':
  f,aa=plt.subplots(2,1,sharex=True,figsize=(9,5));aa[0].plot(times,g);aa[0].legend(['X','Y','Z']);aa[0].set_ylabel('Gyro (rad/s)')
  aa[1].plot(times,angles[:,2]-angles[l,2],label='Gyro Z');aa[1].plot(times,np.rad2deg(yaw-yaw[l]),label='Quaternion');aa[1].legend();aa[1].set(xlabel='Thời gian theo header (s)',ylabel='Thay đổi yaw (°)')
  f.tight_layout();f.savefig(o/(t+'.png'),dpi=128)
(o/(t+'_analysis.json')).write_text(json.dumps(dict(summary=summary,calibration=cal),indent=2)+'\n')
