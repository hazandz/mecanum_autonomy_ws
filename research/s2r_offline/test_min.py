"""SYNTHETIC. Các mẫu không xuất ra ROS."""
from test_pair import example
from minbin import select,bins,np,math
from copy import deepcopy
from pairing import reduce_min
import lidar,unittest

def fixture():
    s,c=example()
    s.intensities=[0.]*len(s.ranges)
    return s,c

class Test(unittest.TestCase):
    def test_near(self):
        s,c=fixture()
        out,_,ref,t=select(s,c)
        self.assertEqual(len(t),1)
        self.assertAlmostEqual(out.ranges[186],.2)
        self.assertEqual(s.ranges[186],2.)
        self.assertEqual(s.header,out.header)
        self.assertEqual(s.time_increment,out.time_increment)
        self.assertEqual(s.intensities,out.intensities)
        self.assertEqual(np.isfinite(ref).sum(),2)
        self.assertTrue(np.all(np.array(out.ranges)<=s.ranges))
        self.assertTrue(np.array_equal(np.array(out.ranges)==0,np.array(s.ranges)==0))
    def test_tie_and_reversed(self):
        for v in (2.,3.):
            s,c=fixture()
            c.points[0].x=v*math.cos(.113)
            c.points[0].y=v*math.sin(.113)
            self.assertEqual(select(s,c)[0],s)
    def test_exact(self):
        s,c=fixture()
        self.assertEqual(list(bins(np.array([s.angle_min,0.,s.angle_max]),s)),[0,180,359])
        self.assertEqual([lidar._sector(a) for a in [-math.pi,math.pi,0.]],[0,0,36])
        s.angle_increment=.25
        s.angle_min=-1.
        self.assertEqual(list(bins(np.array([-.00001,0.,.00001]),s)),[4,4,5])
    def test_wrap_ambiguous(self):
        for sign in [-1,1]:
            s,c=fixture()
            c.points[0].x=-.2
            c.points[0].y=sign*0.
            self.assertEqual(select(s,c)[0],s)
    def test_invalid(self):
        for x in [0.,.09,8.01,math.nan,math.inf,-math.inf]:
            s,c=fixture()
            c.points[0].x=x
            c.points[0].y=0.
            with self.assertRaises(ValueError):select(s,c)
    def test_bounds(self):
        for v in (float(np.float32(.1)),8.):
            s,c=fixture()
            c.points[0].x=v
            c.points[0].y=0.
            s.ranges[180]=v
            self.assertEqual(select(s,c)[0].ranges[180],v)
    def test_provenance(self):
        for field in ('frame','time','z','flags','invalid','unknown','quality'):
            s,c=fixture()
            c.header=deepcopy(s.header)
            if field=='frame':c.header.frame_id='base_link'
            if field=='time':c.header.stamp.nanosec+=1
            if field=='z':c.points[0].z=.01
            if field=='flags':c.channels[0].name='near_object'
            if field=='quality':c.channels[0].values[0]=1.
            if field=='invalid':s.ranges[186]=.05
            if field=='unknown':s.ranges[186]=0.
            with self.assertRaises(ValueError):select(s,c)
    def test_sectors(self):
        m=reduce_min(np.arange(72),np.ones(72))
        self.assertTrue(np.isfinite(m).all())
        self.assertTrue(np.isinf(reduce_min(np.arange(71),m[:71])[71]))
