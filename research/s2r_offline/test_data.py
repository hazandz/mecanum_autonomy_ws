"""Phản ví dụ tổng hợp và đối chiếu KIN. Không khởi tạo node."""
import math
from dataclasses import replace
from types import SimpleNamespace as NS
import unittest
import numpy as np
import lidar
import sensor
from mecanum_base_bridge import sim_eval_wheel_odometry_emulator as k
from candidate import counters, Observer, TelemetryPacket, x3, verify81, Fixture
from test_min import fixture
from test_session import frame


P = TelemetryPacket(1, 7, 4, 1, 0, 0, 0, 0, 0, 0, 2)
Q = replace(P, telemetry_sequence=2, mcu_monotonic_time_us=19001,
            ticks_fl=1, ticks_fr=7, ticks_rl=5, ticks_rr=3)
SESSION = (7, 4, 'a'*64, 'b'*64, 'SIM_OR_SYNTHETIC')
GEOM = (.1, .3, .1, 1000, (1, 1, 1, 1))


def joints(k, ns, rates):
    return NS(header=NS(stamp=NS(sec=1, nanosec=ns)),
              name=[k.JOINT_NAMES[w] for w in ('FL', 'FR', 'RL', 'RR')], velocity=rates)


class Encoder(unittest.TestCase):
    def test_channels(self):
        self.assertEqual(counters(dict(RR=-3, FR=5, RL=6, FL=-7)), (-7, 5, 6, -3))
        for v in (None, {}, dict(FL=0, FR=0, RL=0), dict(FL=True, FR=0, RL=0, RR=0),
                  dict(FL=0, FR=0, RL=0, RR=2**63)):
            with self.assertRaises(ValueError):
                counters(v)
        with self.assertRaises(ValueError):
            Observer(SESSION, (*GEOM[:-1], (1, 1, None, 1)))

    def test_latched_fault(self):
        for a, b, stamp in [(P, replace(Q, **{key: value}), 20000001) for key, value in (
                ('telemetry_sequence', 1), ('telemetry_sequence', 3), ('mcu_boot_id', 8),
                ('mcu_monotonic_time_us', 1), ('mcu_monotonic_time_us', 200001),
                ('reset_epoch', 5), ('mcu_fault_bits', 4096), ('last_accepted_command_sequence', 1),
                ('estop_aux_active', 0), ('ticks_rr', None))] + [
                (replace(P, telemetry_sequence=2**32-1), replace(Q, telemetry_sequence=0), 2),
                (replace(P, ticks_fl=2**63-1), replace(Q, ticks_fl=-2**63), 2),
                (P, Q, 1), (P, Q, 200000001)]:
            r = Observer(SESSION, GEOM)
            r.push(a, 1)
            with self.assertRaises(ValueError):
                r.push(b, stamp)
            with self.assertRaisesRegex(ValueError, 'aborted'):
                r.push(Q, 20000002)

    def test_corrupt_wire(self):
        bad = bytearray(frame(Q))
        bad[-2] ^= 1
        for data in (bytes(bad), frame(Q)[:-1], b''):
            obs = Observer(SESSION, GEOM)
            obs.push(frame(P), 1, wire=True)
            with self.assertRaises(ValueError):
                obs.push(data, 2, wire=True)
            self.assertTrue(obs.aborted)

    def test_integration_stamp(self):
        od = k.SimEvalWheelOdometryEmulator()
        for t, rates in ((1, [1]*4), (2, []), (1, [1]*4), (3, [1]*4)):
            self.assertIsNone(od.process(joints(k, t, rates)))

    def test_signed_crosscheck(self):
        g = (k.WHEEL_RADIUS_M*2, k.WHEELBASE_M, k.TRACK_M, 1000, (-1, 1, -1, 1))
        tel = Observer(SESSION, g)
        tel.push(P, 1)
        dt, delta, a = tel.push(Q, 21000001)
        self.assertEqual((dt, delta), (19000, (1, 7, 5, 3)))
        sim = k.SimEvalWheelOdometryEmulator()
        sim.process(joints(k, 0, [0]*4))
        b = sim.process(joints(k, dt*1000, [v*math.tau/1000/.019 for v in (-1, 7, -5, 3)]))
        np.testing.assert_allclose([a.vx, a.vy, a.wz, a.x, a.y, a.yaw],
                                   [b.linear_x, b.linear_y, b.angular_z, b.x, b.y, b.yaw],
                                   rtol=1e-11, atol=1e-14)


class Scan(unittest.TestCase):
    def test_edges(self):
        for k in range(1, 72):
            a = math.radians(5*k-180)
            self.assertEqual([lidar._sector(x) for x in
                              (math.nextafter(a, -math.inf), a, math.nextafter(a, math.inf))],
                             [k-1, k, k])
        self.assertEqual(lidar._sector(math.pi), 0)

    def test_minimum(self):
        s, c = fixture()
        sectors, rec, trace = x3(s, c, 900000000)
        self.assertEqual(len(sectors), 72)
        self.assertAlmostEqual(sectors[37], .2)
        self.assertEqual((s.ranges[186], rec['overwritten_nearer'], len(trace)), (2., 1, 1))
        self.assertEqual(sectors.count(None), 70)

    def test_bad_time(self):
        for key, value in [('time_increment', 0.), ('scan_time', float('nan')),
                           ('angle_increment', -1.)]:
            s, c = fixture()
            setattr(s, key, value)
            with self.assertRaises(ValueError):
                x3(s, c, 1)
        for old in (1000000000, 1000000001, None):
            with self.assertRaises(ValueError):
                x3(*fixture(), old)

    def test_empty(self):
        s, c = fixture()
        c.points = []
        for channel in c.channels:
            channel.values = []
        s.ranges = [0.]*360
        with self.assertRaisesRegex(ValueError, 'empty'):
            x3(s, c, 1)


class Features(unittest.TestCase):
    def setUp(self):
        r = Observer(SESSION, GEOM)
        r.push(frame(P), 80000000, wire=True)
        _, _, o = r.push(frame(Q), 100000000, wire=True)
        # Cùng fixture FK, goal odom đặt cách 3 m dọc trục y cục bộ.
        goal = (o.x-3*math.sin(o.yaw), o.y+3*math.cos(o.yaw))
        def sample(tag, frame_id, data, t=10):
            return Fixture(tag, frame_id, 3, sensor.Sample(4, t, t*10000000, data, tag))
        self.args = [sample(sensor.SRC, 'lidar_frame', tuple(1+i//5/16+(i%5)/10 for i in range(360))),
                     sample('LOCAL_GOAL', 'odom', goal),
                     sample('FK', 'base_link', ((o.x, o.y, o.yaw), (o.vx, o.vy, o.wz))),
                     sample('Q23', 'base_link', (-.025, .04, -.24), 8)]
        self.info = dict(generation=3, epoch_id=4, tick=10)

    def test_full(self):
        v = np.frombuffer(verify81('SIM_OR_SYNTHETIC', *self.args, **self.info), dtype=np.float32)
        scale = .1*math.pi/1000/.019
        expected = [(1+i/16)/8 for i in range(72)] + [.3, 1., 0., 4*scale/.25,
                    2*scale/.2, scale/.2/.8, -.1, .2, -.3]
        np.testing.assert_allclose(v, expected, rtol=1e-6, atol=1e-7)

    def test_forbidden(self):
        for mode in ('CURRENT_REAL', 'HISTORICAL_REAL_FIELDS'):
            with self.assertRaises(ValueError):
                verify81(mode, *self.args, **self.info)
        for i, f in enumerate(self.args):
            for bad in (None, replace(f, generation=4), replace(f, frame='map'),
                        replace(f, sample=replace(f.sample, epoch=5)),
                        replace(f, sample=replace(f.sample, ns=f.sample.ns-1)),
                        *(replace(f, source=tag, sample=replace(f.sample, source=tag))
                          for tag in ('GT', 'EKF', 'candidate', 'raw_action', 'command'))):
                args = self.args.copy()
                args[i] = bad
                with self.assertRaises(ValueError):
                    verify81('SIM_OR_SYNTHETIC', *args, **self.info)

    def test_invalid(self):
        for bad in ((1.,)*340, (), *[(x,)*360 for x in (0., .01, 8.1, math.inf, math.nan, -1.)]):
            f = self.args[0]
            with self.assertRaisesRegex(ValueError, 'scan'):
                verify81('SIM_OR_SYNTHETIC', replace(f, sample=replace(f.sample, data=bad)),
                         *self.args[1:], **self.info)

class Boundaries(unittest.TestCase):
    def test_history_no_fabricated_wire(self):
        r = Observer((*SESSION[:-1], 'HISTORICAL_REAL_FIELDS'))
        with self.assertRaisesRegex(ValueError, 'wire'):
            r.push(frame(P), 1, wire=True)
        for wrong in ((*SESSION[:-1], 'CURRENT_REAL'), (0, *SESSION[1:]),
                      (7, 4, 'bad', 'b'*64, 'SIM_OR_SYNTHETIC')):
            with self.assertRaises(ValueError):
                Observer(wrong)

    def test_timestamp_and_epoch(self):
        from audit import epoch
        for new, age, expected in [((2, 4, 1), .1, 'NO_EPOCH_CHANGE'),
                                   ((2, 5, 1), .61, 'STALE'),
                                   ((1, 5, 1), .1, 'CONFLICT'),
                                   ((0, 5, 1), .1, 'REGRESSION')]:
            self.assertEqual(epoch((1, 4, 1), new, age), expected)
