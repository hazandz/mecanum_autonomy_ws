"""Chỉ dùng bản ghi đã ghim và callback giả, không cấp phiên."""
import ast
import csv
from dataclasses import replace
import io
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from PyQt5.QtWidgets import QApplication
from . import backend, main
from .control import Player
from .data import DEFAULT, LITE, PPO, Stream, catalog, replay, scan
from .render import export, REPLAY
from .ui import Window


class Demo(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.scenes = catalog()
        cls.scene = cls.scenes['fk00']
        cls.frames = replay(cls.scene)

    def test_catalog(self):
        self.assertEqual({s.kind for s in self.scenes.values()}, {'open', 'static', 'wide'})
        for s in self.scenes.values():
            self.assertEqual(s.seed, 671200000+int(s.key[2:]))
        backend.validate_layout(self.scene, self.scene.start, self.scene.goal)
        for start, frame in [(self.scene.start, 'odom'), ((0, 0, 0), 'world'),
                             ((0, 0, float('nan')), 'world')]:
            with self.assertRaises(ValueError):
                backend.validate_layout(self.scene, start, self.scene.goal, frame)

    def test_replay(self):
        self.assertEqual(len(self.frames), 163)
        first, second, final = self.frames[0], self.frames[1], self.frames[-1]
        self.assertEqual((first.ns, second.issued_ns, final.ns),
                         (1200000000, 1280000000, 17400000000))
        self.assertEqual(len(first.rays), 360)
        self.assertEqual(second.issued, (-.008, .008, .001682))
        self.assertNotEqual(second.measured, second.issued)
        self.assertIsNone(final.issued)
        self.assertIsNone(final.reward)
        self.assertEqual(final.state, 'Đạt T5 · giữ 3 s')
        with self.assertRaises(AttributeError):
            first.ns = 0
        self.assertFalse({'torch', 'adapter', 'fixture_env', 'rclpy'} & sys.modules.keys())

    def test_corrupt(self):
        with self.assertRaisesRegex(ValueError, 'SHA256'):
            replay(replace(self.scene, samples='0'*64))
        with self.assertRaisesRegex(ValueError, 'epoch'):
            Stream(self.scene).add(dict(kind='obs', ns=0, epoch=9))

    def test_missing_ray(self):
        row = dict(frame='lidar_frame', amin=-3.1415927410125732, amax=3.1241393089294434,
                   inc=.01745329238474369, rmin=.10000000149011612, rmax=8.,
                   r=['inf', None, 0, float('nan')]+[1.]*356)
        self.assertEqual(scan(row)[:5], (None, None, None, None, 1.))
        with self.assertRaises(ValueError):
            scan(dict(row, frame='world'))

    def test_pause_speed(self):
        calls = []

        def callback():
            calls.append(1)
            return self.frames[len(calls)], len(calls) == 2

        p = Player(self.frames[:1], callback)
        with self.assertRaises(ValueError):
            p.request('resume')
        p.request('start')
        p.tick()
        p.request('pause')
        p.pace(4.)
        self.assertEqual(p.delay, 25)
        p.tick()
        self.assertEqual(calls, [1])
        self.assertIs(p.current, self.frames[1])
        p.request('resume')
        p.tick()
        p.tick()
        self.assertEqual(p.state, 'Kết thúc')
        self.assertEqual(calls, [1, 1])
        p.request('reset')
        self.assertEqual(p.state, 'Đã đóng')
        with self.assertRaises(ValueError):
            p.pace(0)

    def test_stale(self):
        for bad in (self.frames[0], self.frames[2], replace(self.frames[1], epoch=111)):
            p = Player(self.frames[:1], lambda: (bad, False))
            p.request('start')
            p.tick()
            self.assertEqual((p.state, p.index), ('INVALID', 0))
            self.assertEqual(p.frames, self.frames[:1])

    def test_ui(self):
        window = Window(self.scenes, 'fk00', DEFAULT)
        self.addCleanup(window.close)
        window.show()
        self.app.processEvents()
        window.buttons['start'].click()
        window.tick()
        window.buttons['pause'].click()
        window.speed.setCurrentIndex(4)
        self.assertFalse(window.timer.isActive())
        self.assertEqual(window.player.index, 1)
        window.buttons['resume'].click()
        window.buttons['reset'].click()
        self.assertEqual(window.player.index, 0)
        window.selector.setCurrentIndex(16)
        window.slider.setValue(205)
        window.full.click()
        self.assertEqual(window.canvas.content[0].key, 'fk16')
        self.assertEqual(window.canvas.content[2:5], (205, REPLAY, True))
        self.assertFalse(window.grab().isNull())
        window.close()
        self.assertFalse(window.timer.isActive())

    def test_export(self):
        with TemporaryDirectory() as base:
            dest = Path(base)/'test'
            export(dest, self.scene, self.frames, 1)
            meta = json.loads((dest/'source.json').read_bytes())
            self.assertEqual(meta['mode'], REPLAY)
            self.assertEqual(meta['scene']['samples'], self.scene.samples)
            self.assertEqual(meta['ns'], 1300000000)
            rows = list(csv.DictReader((dest/'data.csv').read_text().splitlines()))
            self.assertNotEqual(rows[1]['fk_vx'], rows[1]['cmd_vx'])
            self.assertEqual(rows[-1]['cmd_vx'], '')
            for img in ('snapshot.png', 'plots.png'):
                self.assertEqual((dest/img).read_bytes()[:4], b'\x89PNG')
            with self.assertRaises(FileExistsError):
                export(dest, self.scene, self.frames, 1)

    def test_no_runtime(self):
        for args in (['2d', '--live'], ['3d']):
            with patch.object(sys, 'argv', ['demo', *args]), patch('subprocess.Popen') as popen:
                with self.assertRaisesRegex(PermissionError, 'RUNTIME_NOT_APPROVED'):
                    main.main()
                popen.assert_not_called()
        tree = ast.parse((LITE/'session/live.py').read_text())
        self.assertIsInstance(tree.body[0], ast.Raise)
        for fn in (backend.basic, backend.attach):
            self.assertEqual(fn.__code__.co_names[0], 'locked')

    def test_gui(self):
        backend.check_view()
        with TemporaryDirectory() as base:
            file = Path(base)/'bad.config'
            file.write_text(backend.CONFIG.read_text().replace('MinimalScene', 'WorldControl'))
            with self.assertRaises(ValueError):
                backend.check_view(file)
        launch = (LITE/'session/launch.inc').read_text()
        self.assertEqual(launch.count('gz_sim.launch.py'), 1)
        self.assertIn('-s --headless-rendering --seed', launch)
        self.assertNotIn('/cmd_vel', launch)
        self.assertNotIn('/cmd_vel', backend.CONFIG.read_text())

    def test_isolation(self):
        part = 'pf03-'+'a'*32
        values = dict(servers=(10,), runner_server=10, seed=self.scene.seed,
                      epoch=501, world=self.scene.world, partition=part,
                      server_partition=part, ip='127.0.0.1', private_network=True,
                      ros_domain=10, namespace='/sim/'+part.replace('-', '_'),
                      domain_exclusive=True, external_publishers=0, ros_cmd_endpoints=0,
                      input_confined=True)
        backend.check_isolation(self.scene, SimpleNamespace(**values))
        for changes in [dict(servers=(10, 11)), dict(server_partition='default'),
                        dict(private_network=False), dict(input_confined=False),
                        dict(ros_cmd_endpoints=1), dict(ros_domain=0), dict(epoch=502),
                        dict(external_publishers=1), dict(namespace='/')]:
            with self.assertRaises(ValueError):
                backend.check_isolation(self.scene, SimpleNamespace(**(values | changes)))

    def test_basic_source(self):
        # Kiểm ghép đúng định nghĩa, không tạo Env, không gọi reset, step hay actor.
        source = (PPO/'training/core.py.src').read_bytes()
        tree = ast.parse(source)
        env, = [x for x in tree.body if isinstance(x, ast.ClassDef) and x.name == 'Env']
        self.assertEqual(ast.unparse(env.bases[0]), 'F.Fixture')
        self.assertEqual(ast.literal_eval(env.body[0].value), 'B')
        self.assertEqual({n.name for n in env.body if isinstance(n, ast.FunctionDef)},
                         {'__init__', 'layout', 'reset', 'sweep', 'step'})
        self.assertIn("branch='C'", ast.unparse(env))
        self.assertIn('super().step(a)', ast.unparse(env))
        self.assertIn('super().reset(', ast.unparse(env))
        for path, names in [(PPO/'training/core.py.src', {'moving', 'travel', 'scan', 'Env'}),
                            (PPO/'training/candidate/world.py.src', {'approach'})]:
            tree = ast.parse(path.read_bytes())
            nodes = [n for n in tree.body if getattr(n, 'name', '') in names]
            self.assertEqual(len(nodes), len(names))
            compile(ast.Module(nodes, []), str(path), 'exec')

    def test_runner_feed(self):
        # Kiểm parser cửa sổ phụ trên bản ghi thật, không kết nối transport.
        from .data import lines
        stream = Stream(self.scene)
        path = DEFAULT/self.scene.key/'samples.jsonl.zst'
        count = 0
        for line in lines(path, self.scene.samples):
            for event in backend.available(io.BytesIO(line.encode())):
                frame = stream.add(event)
                if frame:
                    self.assertEqual(frame, self.frames[count])
                    count += 1
        self.assertEqual(count, len(self.frames))

    def test_partial(self):
        buf = io.BytesIO(b'{"kind": "gt", "ns": 10}\n{"kind": "obs"')
        self.assertEqual(list(backend.available(buf)), [dict(kind='gt', ns=10)])
        self.assertEqual(buf.read(), b'{"kind": "obs"')
