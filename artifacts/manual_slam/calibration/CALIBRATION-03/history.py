"""Đọc log Pi đã kiểm hash. Oracle hình học theo tọa độ từng bánh, tích phân số tại trung điểm."""
import csv,sys,json,math,numpy as np,hashlib
from types import SimpleNamespace as NS
from pathlib import Path
sys.path.insert(0,sys.argv[1])
from wheel_odometry import WheelOdometry
out=Path('deliver/CALIBRATION-03')
def table(name,cols):
 w=csv.writer((out/name).open('w'),lineterminator='\n')
 w.writerow(cols.split());return w
s=table('uart_sessions.csv','file sha256 status reason config_status hardware_config_hash boot epoch n seq_first seq_last gaps dt_us_median dt_us_max delta_FL delta_FR delta_RL delta_RR command_tx')
a=table('uart_ticks.csv','file boot epoch seq mcu_us FL FR RL RR')
v=table('replay.csv','file adjacent changed max_twist_error_SI max_pose_error_SI')
P=np.linalg.pinv([[1,k,x*k-y] for x,y,k in [(.108,.095,-1),(.108,-.095,1),(-.108,.095,1),(-.108,-.095,-1)]])*math.pi*.097/937.2
for p in sorted(Path('pi').glob('*.json')):
 j=json.loads(p.read_bytes()); obs=j['counter_observations'];b=j['boot_id'];e=j['epoch']
 row=[p.name,hashlib.sha256(p.read_bytes()).hexdigest(),j['result'],j['termination_reason'],(j['config_status'] or {}).get('config_status'),j['hardware_config_hash'],b,e,len(obs)]
 if not obs:
  s.writerow(row+['']*9+[j['tx_counts']['command']]);continue
 assert j['config_status']['hardware_config_hash']==j['hardware_config_hash']
 od=WheelOdometry(.097,.216,.19,937.2,(1,1,1,1));xy=complex(0);theta=0;errors=[];m=[];seq=[];changed=0
 for i,r in enumerate(obs):
  t=r['mcu_monotonic_time_us'];n=r['telemetry_sequence'];q=np.array([r['cumulative_ticks'][k] for k in ['FL','FR','RL','RR']])
  assert b==r['mcu_boot_id'] and e==r['reset_epoch'] and not r['mcu_fault_bits']
  a.writerow([p.name,b,e,n,t,*q])
  f=od.update(NS(mcu_boot_id=b,reset_epoch=e,mcu_monotonic_time_us=t,telemetry_sequence=n,**dict(zip('ticks_fl ticks_fr ticks_rl ticks_rr'.split(),map(int,q)))),t*1000)
  if not i:first=q
  if i and n==seq[-1]+1:
   assert t>m[-1]
   ds=q-old;changed+=int(bool(ds.any()))
   dx,dy,dt=P@ds;u=P@ds*1e6/(t-m[-1])
   # Tích phân bằng 32 đoạn cho mỗi khoảng lấy mẫu.
   if ds.any():xy+=complex(dx,dy)*np.exp(1j*(theta+dt*(np.arange(32)+.5)/32)).mean()
   theta+=dt
   errors.append([max(abs(u-[f.vx,f.vy,f.wz])),max(abs(xy-complex(f.x,f.y)),abs(math.remainder(theta-f.yaw,2*math.pi)))])
  else:assert f is None
  old=q;seq.append(n);m.append(t)
 s.writerow(row+[seq[0],seq[-1],sum(np.diff(seq)-1),np.median(np.diff(m)),max(np.diff(m)),*(q-first),j['tx_counts']['command']])
 v.writerow([p.name,len(errors),changed,*np.max(errors,axis=0)])
