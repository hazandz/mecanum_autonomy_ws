"""Tất cả phép kích thích bên dưới đều tổng hợp và chỉ chạy trong bộ nhớ."""
import ast,csv,os,unittest
from pathlib import Path
from dataclasses import replace
from sensor_msgs.msg import LaserScan,PointCloud,ChannelFloat32
from geometry_msgs.msg import Point32
import sensor
from x3 import *
from rx import *
from mecanum_base_bridge.uart_v1_codec import build_wire_frame,serialize_telemetry,CrcMismatchError
from mecanum_base_bridge.cobs_codec import cobs_encode,cobs_decode
from mecanum_base_bridge.wheel_odometry import WheelOdometry

p=TelemetryPacket(1,7,4,10000,0,0,0,0,0,0,2)
session=(7,4,'a'*64,'f'*64,'SIM_OR_SYNTHETIC')
wire=build_wire_frame(2,serialize_telemetry(p))
f=lambda x:float(np.float32(x))
def fake(second=.1131):
    s=LaserScan(angle_min=f(-math.pi),angle_max=f(math.pi),angle_increment=f(f(math.tau)/359),
        range_min=f(.1),range_max=8.,scan_time=f(.084),time_increment=f(f(.084)/338),ranges=[0.]*360)
    s.header.frame_id='lidar_frame';s.header.stamp.sec=1
    c=PointCloud(header=s.header,channels=[ChannelFloat32(name=x) for x in ('intensities','stamps')])
    for j,a,r in [(1,.113,.2),(2,second,2.),(337,.567,1.),(338,.567,1.)]:
        c.points.append(Point32(x=f(r*math.cos(a)),y=f(r*math.sin(a))))
        c.channels[0].values.append(0.)
        c.channels[1].values.append(f(j*s.time_increment))
        s.ranges[bin32(a,s)]=r
    return s,c
class Research(unittest.TestCase):
    def test_wrap(self):
        self.assertEqual([lidar._sector(a) for a in (-math.pi,math.pi,0.,math.radians(25),math.radians(30),math.radians(45))],[0,0,36,41,42,45])
        self.assertEqual(lidar._sector(math.nextafter(math.radians(30),-1.)),41)
    def test_native(self):
        y=native([(0,.113,.2,'MEASURED'),(1,.114,2.,'MEASURED')])
        self.assertEqual(y[37],.2);self.assertEqual(y.count(None),71)
        for rr in [0.,.05,8.1,math.nan,math.inf]:
            with self.assertRaises(ValueError):native([(0,.1,rr,'MEASURED')])
        with self.assertRaises(ValueError):native([(0,.1,2.,'UNKNOWN')])
    def test_cloud_collision(self):
        u,v=fake(.114)
        self.assertEqual((bin32(.113,u),bin32(.114,u)),(186,187))
        self.assertEqual(cloud(u,v)[1]["duplicate"],0)
        s,c=fake()
        a,b=cloud(s,c)
        self.assertEqual((len(a),b['pad'],b['near_overwritten'],b['unmatched']),(3,1,1,0))
        self.assertAlmostEqual(min(x[2] for x in a),.2)
        self.assertEqual(s.ranges[bin32(.113,s)],2.)
    def test_cloud_bad(self):
        for mode in ('time','order','pad','grid','missing'):
            s,c=fake()
            if mode=='time':c.header=type(s.header)()
            if mode=='order':c.channels[1].values[1]=c.channels[1].values[0]
            if mode=='pad':c.points[-1].x=0.
            if mode=='grid':s.angle_increment=f(math.tau/360)
            if mode=='missing':s.time_increment=0.
            with self.assertRaises(ValueError):cloud(s,c)
    def test_crc(self):
        self.assertEqual(decode(wire),p)
        raw=bytearray(cobs_decode(wire[:-1])); raw[21]^=1
        with self.assertRaises(CrcMismatchError):decode(cobs_encode(bytes(raw))+b'\0')
        for bad in (wire[:-1],wire+wire,b'\0',b'\x07a\0'):
            with self.assertRaises(ValueError):decode(bad)
    def test_rx_only(self):
        for path in ('rx.py','x3.py'):
            a=ast.parse(Path(__file__).with_name(path).read_text())
            for n in ast.walk(a):
                if isinstance(n,ast.Call):
                    self.assertNotIn(ast.unparse(n.func).split('.')[-1],('open','write','publish','create_node','Serial','send','system','Popen','build_wire_frame'))
    def test_breaks(self):
        prev=(p,10,session);p1=replace(p,telemetry_sequence=2,mcu_monotonic_time_us=26000)
        self.assertEqual(project(p1,12,session,prev)[1],16000)
        for change,why in [({'telemetry_sequence':4},'GAP'),({'telemetry_sequence':1},'ORDER_OR_WRAP'),({'mcu_monotonic_time_us':999},'CLOCK'),({'mcu_fault_bits':8},'FAULT')]:
            m,d=project(replace(p1,**change),12,session,prev)
            self.assertIsNone(d);self.assertEqual(m.status[0].message,why)
        self.assertIsNone(project(p1,10,session,prev)[1])
        for key,x in [('mcu_boot_id',9),('reset_epoch',1),('ticks_fr',2**63),('ticks_fl',True)]:
            with self.assertRaises(ValueError):project(replace(p1,**{key:x}),12,session,prev)
        m,d=project(replace(p1,ticks_rl=-2**63),12,session,(replace(p,ticks_rl=2**63-1),10,session))
        self.assertIsNone(d);self.assertEqual(m.status[0].message,'COUNTER')
        self.assertIsNone(project(replace(p1,telemetry_sequence=0),12,session,(replace(p,telemetry_sequence=2**32-1),10,session))[1])
    def test_fk(self):
        for ticks4,ref in [((1,1,1,1),(1,0,0)),((-1,1,1,-1),(0,1,0)),((-1,1,-1,1),(0,0,1/.203)),((0,0,0,0),(0,0,0))]:
            fk=WheelOdometry(.097,.216,.190,937.2,(1,1,1,1))
            self.assertIsNone(fk.update(p,100))
            m=fk.update(TelemetryPacket(2,7,4,26000,*ticks4,0,0,2),20000100)
            np.testing.assert_allclose([m.vx,m.vy,m.wz],np.array(ref)*math.pi*.097/937.2/.016)
            np.testing.assert_allclose([m.x,m.y,m.yaw],np.array(ref)*math.pi*.097/937.2)
            self.assertIsNone(fk.update(replace(p,reset_epoch=5),30000000))
    def test_se2(self):
        fk=WheelOdometry(.5,1.,1.,1.,(1,1,1,1));fk.update(p,1)
        fk.update(TelemetryPacket(2,7,4,30000,-1,1,-1,1,0,0,2),2)
        m=fk.update(TelemetryPacket(3,7,4,50000,0,2,0,2,0,0,2),3)
        np.testing.assert_allclose([m.x,m.y,m.yaw],[0,math.pi/2,math.pi/2],atol=1e-15)
    def test_81(self):
        s=sensor.Sample(1,10,100000000,(4.,)*360,sensor.SRC)
        o=sensor.Sample(1,10,100000000,((0.,0.,0.),(.125,-.1,.2)),'FK')
        u=sensor.Sample(1,8,80000000,(.1,-.2,.3),'Q23')
        obs,_=sensor.assemble(1,10,(3.,4.),s,o,u)
        self.assertTrue(obs.dtype==np.float32 and not obs.flags.writeable and obs.shape==(81,))
        np.testing.assert_allclose(obs,[.5]*72+[.5,.8,.6,.5,-.5,.25,.1,-.2,.3])
        for args in [(s,None,u),(s,o,None),(replace(s,data=(0.,)+s.data[1:]),o,u),(s,replace(o,epoch=2),u),(s,o,replace(u,ns=1)),(s,o,replace(u,source='PPO'))]:
            with self.assertRaises(ValueError):sensor.assemble(1,10,(3.,4.),*args)
if __name__=='__main__':unittest.main(verbosity=2)
