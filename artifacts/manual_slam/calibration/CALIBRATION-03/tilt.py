"""So trục vận tốc góc trội với hướng gia tốc lúc nghỉ. Không suy góc lắp từ một tư thế."""
import numpy as np,json,csv
from pathlib import Path
d=Path('deliver/CALIBRATION-03')
with (d/'axis.csv').open('w') as f:
 w=csv.writer(f,lineterminator='\n');w.writerow('trial nx ny nz axis_to_Z_deg rest_accel_to_Z_deg dot_rest_axis_fraction energy_first pre_norm_m_s2 post_norm_m_s2'.split())
 for p in sorted(d.glob('F04?_analysis.json')):
  t=p.name[:4];m=json.loads(p.read_text())['summary']['imu_raw']
  if not m['active']:continue
  a=np.loadtxt(d/(t+'_imu_raw.csv'),delimiter=',',skiprows=1);g=a[:,3:6]-m['bias']
  acc=a[:,6:9];pre=acc[:150].mean(0);post=acc[-150:].mean(0)
  u,v=np.linalg.eigh(g[np.linalg.norm(g,axis=1)>.1].T@g[np.linalg.norm(g,axis=1)>.1])
  n=v[:,-1]*np.sign(v[2,-1])
  def angle(z):return np.degrees(np.arccos(z[2]/np.linalg.norm(z)))
  w.writerow([t,*n,angle(n),angle(pre),pre@n/np.linalg.norm(pre),u[-1]/u.sum(),np.linalg.norm(pre),np.linalg.norm(post)])
