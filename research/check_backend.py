"""Kiểm tra ngoại tuyến bằng fixture cố định. Không khởi tạo phiên mô phỏng."""
import csv
import hashlib
import json
from pathlib import Path
import sys
import subprocess
import unittest
import xml.etree.ElementTree as ET

import numpy as np

ROOT = Path(__file__).resolve().parent
LITE = ROOT / 'gazebo_lite'
PPO = ROOT / 'ppo2d'
sys.path[:0] = [str(PPO), str(LITE)]
import adapter
import domain
import fixture_env
import lidar
import limiter
import physics
import sensor
import sim_limiter
from b23_runner import r02b_admission_release_target_ns


def read(path):
    return json.loads(path.read_bytes())


class Backend(unittest.TestCase):
    def test_frozen(self):
        oracle = read(PPO / 'expected.json')
        vectors = read(PPO / 'tailFK.vectors.json')['vectors']
        with (PPO / 'synthetic24.csv').open() as file:
            extra = list(csv.DictReader(file))
        self.assertEqual((len(vectors), len(extra), len(oracle)), (114, 24, 138))
        policy = adapter.load('tailFK')
        inputs = [np.array(v['obs'], '<f') for v in vectors]
        inputs.extend(np.frombuffer(bytes.fromhex(v['vector']), '<f') for v in extra)
        for x, (digest, expected) in zip(inputs, oracle, strict=True):
            before = x.tobytes()
            self.assertEqual(hashlib.sha256(before).hexdigest(), digest)
            result = adapter.pack(*adapter.target(policy, x))
            self.assertEqual(result, bytes.fromhex(expected))
            self.assertEqual(before, x.tobytes())
        for x in (np.zeros(80, 'f'), np.zeros(81), np.full(81, np.nan, 'f'),
                  np.full(81, 1.1, 'f'), np.full(81, -0.1, 'f')):
            with self.assertRaises(AssertionError):
                adapter.target(policy, x)
        print('ACTUAL114 + boundary24 khớp 138/138 từng byte')

    def test_actor_pipe(self):
        v = read(PPO / 'tailFK.vectors.json')['vectors'][0]
        expected = read(PPO / 'expected.json')[0][1]
        reply = subprocess.run(
            [sys.executable, '-I', '-B', '-u', str(LITE / 'panel/actor.py'), 'tailFK'],
            input=np.array(v['obs'], '<f').tobytes(), stdout=subprocess.PIPE,
            check=True, timeout=60)
        self.assertEqual(reply.stdout, b'OK' + bytes.fromhex(expected))

    def test_schema(self):
        for name in ('fixture_env', 'sensor', 'physics', 'limiter', 'lidar', 'settling'):
            digest = hashlib.sha256((PPO / (name+'.py')).read_bytes()).hexdigest()
            self.assertEqual(digest, adapter.config['source']['candidate/'+name+'.py'])
        env = fixture_env.Fixture(branch='C')
        self.assertEqual(env.observation_space.shape, (81,))
        self.assertEqual(env.action_space.shape, (3,))
        ranges = [4.] * 360
        ranges[1], ranges[2] = .5, float('inf')
        sample = sensor.Sample
        scan = sample(2, 10, 100000000, tuple(ranges), sensor.SRC)
        odom = sample(2, 10, 100000000, ((0.,)*3, (.125, -.1, .2)), 'FK')
        last = sample(2, 8, 80000000, (.1, -.2, .3), 'Q23')
        x, _ = sensor.assemble(2, 10, (3., 4.), scan, odom, last)
        self.assertEqual(x.dtype, np.dtype('<f'))
        self.assertFalse(x.flags.writeable)
        np.testing.assert_array_equal(x, np.array(
            [.0625] + [.5]*71 + [.5,.8,.6,.5,-.5,.25,.1,-.2,.3], '<f'))
        self.assertEqual(lidar.classify_ray(float('inf'), .1, 8.), (lidar.Ray.NO_RETURN, 8.))
        for bad in (0., -1., float('nan')):
            with self.assertRaises(ValueError):
                sensor.classify((bad,) + (4.,)*359, 100000000)
        for bad in (sample(2, 10, 100000000, last.data, 'Q23'),
                    sample(1, 8, 80000000, last.data, 'Q23'),
                    sample(2, 8, 80000000, last.data, 'PPO')):
            with self.assertRaises(ValueError):
                sensor.assemble(2, 10, (3., 4.), scan, odom, bad)

    def test_control(self):
        profile = read(LITE / 'profile.json')
        self.assertEqual(sim_limiter.operating_limit(profile), (249400,199275,250000))
        target = limiter.decode(np.array([1, -1, 1], 'f'))
        self.assertEqual(target, (250000,-200000,800000))
        for bad in (np.zeros(3), np.zeros(4,'f'), np.full(3,np.inf,'f'), np.full(3,1.1,'f')):
            with self.assertRaises(ValueError):
                limiter.decode(bad)
        state = limiter.REST
        for period in (10000000, 20000001, True):
            with self.assertRaises(ValueError):
                sim_limiter.update(state, target, period, sim_op=profile)
        for i in range(200):
            state = sim_limiter.update(state, target, 20000000, sim_op=profile)
            if i == 0:
                self.assertEqual(state, ((800,800),(-800,-800),(1600,1600)))
        self.assertEqual(tuple(u for u,b in state), (249400,-199275,250000))
        v = (.12, -.08, .21)
        np.testing.assert_allclose(list(map(float, physics.fk(physics.wheels(v)))), v)
        with self.assertRaises(ValueError):
            domain.encode((.125, -.1, .9), np.zeros(81,'f'), 'B')
        z, raw, bounded = domain.encode((.25000000025, -.1, .2), np.zeros(81,'f'), 'B')
        self.assertGreater(raw[0], 1.)
        np.testing.assert_array_equal(z[75:78], [1.,-.5,.25])
        self.assertEqual(r02b_admission_release_target_ns(100000000,100000000),200000000)

    def test_reward(self):
        env = fixture_env.Fixture(branch='C')
        for reason, value in [('collision', -15.), ('goal', 15.), (None, -.01)]:
            result, parts = env.reward(0., 0., 0., 0., 0., 0., 1., (0.,)*3, (0.,)*3, reason)
            self.assertEqual(result, value)
            self.assertEqual(parts['S'], 0.)

    def test_direct360(self):
        import math
        from types import SimpleNamespace as NS
        import fresh_check
        from local_training_reset import Reset, ResetMeasurement

        t = 100000000
        v = (.125, -.1, .2)
        env = dict(np=np, math=math, ph=physics, L=sim_limiter, S=sensor,
                   dom=domain, variant='B', admitted=(1, t, v), bad_wire=False,
                   ns=lambda stamp: stamp, emit=lambda *args, **kwargs: None)
        path = LITE / 'session/obs.inc'
        exec(compile(path.read_bytes(), str(path), 'exec'), env)
        angles = env['wire']
        scan = NS(header=NS(frame_id='lidar_frame', stamp=t),
                  angle_min=angles[0], angle_max=angles[1], angle_increment=angles[2],
                  range_min=angles[3], range_max=angles[4], ranges=[4.]*360)
        scan.ranges[3] = .5
        scan.ranges[4] = math.inf
        fk = (1, t, (0., 0., 0.), v)
        previous = (1, 80000000, ((25000,0),(-40000,0),(240000,0)))
        args = (1, 0, t, scan, fk, previous, (3., 4.))
        z = env['encode'](*args)
        np.testing.assert_array_equal(z, np.array(
            [.0625]+[.5]*71+[.5,.8,.6,.5,-.5,.25,.1,-.2,.3], '<f'))
        for bad in ((1,t,previous[2]), (2,80000000,previous[2])):
            with self.assertRaises(ValueError):
                env['encode'](*args[:5], bad, args[6])
        env['bad_wire'] = True
        with self.assertRaises(ValueError):
            env['encode'](*args)
        with self.assertRaises(ValueError):
            fresh_check.check([], t, '1', None)
        window = [ResetMeasurement(i,i*10000000,0.,0.,0.,0.,0.,0.,
                  (0.,)*3,(0.,)*3,True,False,True) for i in range(21)]
        Reset.validate_standstill_window(window)
        with self.assertRaises(ValueError):
            Reset.validate_standstill_window(window[:-1])

    def test_lite_sources(self):
        cases = read(LITE / 'cases.json')
        self.assertEqual([x['id'] for x in cases], [f'fk{i:02}' for i in range(48)])
        blind = read(PPO / 'blind.json')
        for i, item in enumerate(cases):
            case = blind[i]
            self.assertEqual(item['case'][2:], [case['start'], case['goal'],
                             case['blocks'][0] if case['blocks'] else []])
            self.assertEqual(item['bias'], case['bias'])
            self.assertEqual(item['seed'], case['seed'])
            self.assertEqual(item['seed'], 671200000+i)
            # SDF dùng tiền tố gz: trong tệp gốc. Chỉ gắn namespace cho bộ đọc XML.
            sdf = (LITE / 'worlds' / item['world']).read_text()
            world = ET.fromstring(sdf.replace('<sdf ', '<sdf xmlns:gz="urn:gz" ', 1))
            self.assertEqual(world.findtext('.//{urn:gz}system_priority'), '100')
            self.assertEqual(float(world.findtext('.//max_step_size')), .01)
            self.assertIn('Direct.so', {p.get('filename') for p in world.iter('plugin')})
        robot = ET.parse(LITE / 'session/model.urdf')
        meshes = {m.get('filename') for m in robot.iter('mesh')}
        self.assertEqual(len(meshes), 7)
        for name in meshes:
            self.assertTrue((ROOT.parent/'ros2_ws/src'/name.removeprefix('package://')).is_file())
        for file in LITE.rglob('*.inc'):
            src = file.read_text()
            if file.name in ('launch.inc','close.inc'):
                src = 'if True:\n' + src
            compile(src, str(file), 'exec')


if __name__ == '__main__':
    unittest.main()
