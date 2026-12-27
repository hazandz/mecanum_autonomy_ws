import ctypes as c, numpy as np, math,sys
from types import SimpleNamespace as NS
from pathlib import Path
sys.path.insert(0,str(next(Path('02_backup/pi').glob('**/install/mecanum_base_bridge/lib/python*/site-packages/mecanum_base_bridge'))))
from wheel_odometry import WheelOdometry
class Cfg(c.Structure):_fields_=[(s,c.c_float) for s in 'dbtrm']
class Out(c.Structure):_fields_=[('raw',c.c_float*4),('target',c.c_float*4),('scale',c.c_float),('limited',c.c_uint8)]
ik=c.CDLL('05_encoder/ik.so').mecanum_kinematics_compute
ik.argtypes=[c.POINTER(Cfg),c.c_float,c.c_float,c.c_float,c.POINTER(Out)]
ik.restype=c.c_bool
cfg=Cfg(.097,.216,.19,937.2,2000)
# Mỗi hàng là hình chiếu vận tốc tiếp tuyến tại tâm bánh theo hướng con lăn.
A=[]
for x,y,s in [(.108,.095,-1),(.108,-.095,1),(-.108,.095,1),(-.108,-.095,-1)]:
 A.append([1,s,-y+s*x])
A=np.array(A)
mpt=math.pi*.097/(11*4*21.3)
def packet(i,u):
 return NS(telemetry_sequence=i,mcu_boot_id=14,reset_epoch=0,mcu_monotonic_time_us=100000*i,**dict(zip(['ticks_fl','ticks_fr','ticks_rl','ticks_rr'],map(int,u))))
err=[]
for v in [*np.eye(3),*-np.eye(3),*np.random.default_rng(27).uniform(-1,1,(500,3))]:
 out=Out()
 assert ik(c.byref(cfg),*v,c.byref(out))
 oracle=(A@v)/mpt
 target=oracle*min(1,2000/np.abs(oracle).max())
 assert np.allclose(out.raw,oracle,atol=.002,rtol=0)
 assert np.allclose(out.target,target,atol=.002,rtol=0)
 ticks=np.rint(target*.1)
 o=WheelOdometry(.097,.216,.19,937.2,(1,1,1,1))
 assert o.update(packet(1,[0]*4),1) is None
 f=o.update(packet(2,ticks),100000001)
 u=np.linalg.lstsq(A,ticks*mpt/.1,rcond=None)[0]
 err.append(max(abs(np.array([f.vx,f.vy,f.wz])-u)))
 if len(err)<=6:print(v,np.sign(ticks),u)
assert max(err)<1e-12
print('n,max_FK',len(err),max(err),'m/tick',mpt,'cps@172rpm',172*937.2/60,'sai số giả định 906/937.2',906/937.2-1)
for sign in [-1,1]:
 y=sign*np.linspace(0,4*math.pi,161)
 w=np.arctan2(np.sin(y),np.cos(y))
 assert np.allclose(np.unwrap(w),y)
 t=np.array([[0,0],[0,1],[1,0]])
 a=.743
 R=np.array([[math.cos(a),-math.sin(a)],[math.sin(a),math.cos(a)]])
 r=t@np.diag([1,sign])@R.T+[.2,-.1]
 assert np.sign(np.linalg.det(r[1:]-r[0]))==-sign
assert abs(4686/5-937.2)<1e-12
print('Kiểm tra tổng hợp unwrap, định hướng và CPR đạt. Không phải dữ liệu robot.')
