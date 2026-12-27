from pathlib import Path
import numpy as np,csv,hashlib,re,os,yaml,difflib
d=Path('deliver/CALIBRATION-03')
o=Path(os.environ['O'])
with (d/'x3_grid.csv').open('w') as f:
 w=csv.writer(f,lineterminator='\n')
 w.writerow('trial scans grid warnings slots_over_grid excess_min excess_max source_sha256'.split())
 for a,b in [('bg','metrics_bg'),('d02','d02_events'),('d03','d03_events'),('d04','d04_events')]:
  p=o/'04_lidar'/(a+'_raw')/('x3.log' if a=='bg' else 'driver.log')
  q=list(csv.DictReader((o/'04_lidar'/b/'lidar_measurements.csv').open()))
  v=[int(x)-int(y) for x,y in re.findall(rb'Real points (\d+) > fixed points (\d+)',p.read_bytes())]
  w.writerow([a,len(q),q[0]['n'],len(v),sum(v),min(v,default=''),max(v,default=''),hashlib.sha256(p.read_bytes()).hexdigest()])
a=(o/'08_calibration_candidate/x3_inverted_only.yaml').read_bytes()
assert hashlib.sha256(a).hexdigest()=='06f7b763877ea6a9ea497f59a4304da68677ca4d551d8d734ee32c088f46d46a'
b=a.replace(b'fixed_resolution: true',b'fixed_resolution: false')
x,y=[yaml.safe_load(c)['ydlidar_ros2_driver_node']['ros__parameters'] for c in (a,b)]
assert x['inverted'] and x['fixed_resolution'] and not y['fixed_resolution'] and dict(x,fixed_resolution=False)==y
Path('checks/x3_grid_only.yaml').write_bytes(b)
(d/'x3_grid_only.patch').write_text(''.join(difflib.unified_diff(a.decode().splitlines(True),b.decode().splitlines(True),'x3_real.yaml','x3_grid_only.yaml')))
print(hashlib.sha256(b).hexdigest())
