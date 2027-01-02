from gz.transport13 import Node
from gz.msgs10.world_control_pb2 import WorldControl
from gz.msgs10.boolean_pb2 import Boolean
import sys
gz=Node()
from gz.msgs10.pose_pb2 import Pose
for line in sys.stdin:
 if line.startswith('pose '):
  p=Pose(name='ROBOT_URDF_final')
  p.position.x,p.position.y=map(float,line.split()[1:])
  p.position.z=.1;p.orientation.w=1.
  ok,b=gz.request('/world/wp06_scan_probe_world/set_pose',p,Pose,Boolean,2000)
  print(ok and b.data,flush=True)
  continue
 ok,b=gz.request('/world/wp06_scan_probe_world/control',WorldControl(pause=True,multi_step=int(line)),WorldControl,Boolean,2000)
 print(ok and b.data,flush=True)
