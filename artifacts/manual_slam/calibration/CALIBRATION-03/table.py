import csv,json,math
from pathlib import Path
d=Path('deliver/CALIBRATION-03')
with (d/'IMU_YAW_CALIBRATION.csv').open('w') as f:
 w=csv.writer(f,lineterminator='\n')
 w.writerow('trial topic target_deg ref_deg_approx ref_uncertainty_deg n bias_z_rad_s sd_z_rad_s integral_z_deg corrected_z_deg quat_change_deg signed_nominal_error_deg abs_nominal_error_deg nominal_over_corrected validity'.split())
 for t,v in zip(['D01B',*['F04'+i for i in 'abcdef']],[0,90,-90,180,-180,360,90]):
  p=d/(t+'_analysis.json')
  if not p.exists():w.writerow([t,'imu_raw',v]+['']*11+['NOT_MEASURED']);continue
  s=json.loads(p.read_text())['summary'];m=s.get('imu_raw',s['imu']);q=s['imu']['quat_delta_deg'];a=m['integral_deg'][2]
  if v and not m["active"]:w.writerow([t,"imu_raw",v,None,None,m["n"],None,None,a,None,q,None,None,None,"INVALID_TIMEOUT"]);continue
  b=m['bias_corrected_deg'][2] if v else None
  w.writerow([t,'imu_raw' if v else 'imu',v,v,'UNKNOWN',m['n'],m['bias'][2],m['sd'][2],a,b,q,b-v if v else a,abs(b-v) if v else abs(a),v/b if v else None,'MEASURED_LIMITED'])
