"""SYNTHETIC. Chỉ kiểm tra phép đối chiếu mới."""
from test_research import fake,f,bin32
from pairing import pair
import unittest,copy,math

def example():
    s,c=fake()
    for i in range(339,360):
        c.points.append(copy.deepcopy(c.points[-1]))
        c.channels[0].values.append(0.)
        c.channels[1].values.append(f(i*s.time_increment))
    return s,c
class Tests(unittest.TestCase):
    def test_account(self):
        s,c=example()
        r,w,m=pair(s,c)
        self.assertEqual([r[x] for x in ('grid','absent','collision','residual','pad','near_le034_lost')],[22,335,1,0,22,1])
        self.assertAlmostEqual(m[37],.2)
        self.assertEqual(w[37],2.)
    def test_incomplete_padding(self):
        with self.assertRaises(ValueError):pair(*fake())
    def test_ns(self):
        s,c=example()
        c.header=copy.deepcopy(c.header)
        c.header.stamp.nanosec+=1
        with self.assertRaises(ValueError):pair(s,c)
    def test_spurious(self):
        s,c=example()
        s.ranges[50]=1.
        with self.assertRaises(ValueError):pair(s,c)
    def test_order(self):
        s,c=example()
        c.channels[1].values[1]=c.channels[1].values[0]
        with self.assertRaises(ValueError):pair(s,c)
    def test_wrap(self):
        s,c=example()
        c.points[0].x=-.2
        c.points[0].y=0.
        s.ranges[0]=.2
        rec,_,m=pair(s,c)
        self.assertEqual(rec['uncertain_rays'],1)
        self.assertTrue(math.isinf(m[0]))
    def test_nan(self):
        s,c=example()
        c.points[1].y=math.nan
        with self.assertRaises(ValueError):pair(s,c)
if __name__=='__main__':unittest.main()
