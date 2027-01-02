"""Kiểm ngoại tuyến, không reset Env, không kết nối Gazebo hoặc phát hành guard."""
from dataclasses import replace
import io
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch, Mock
import xml.etree.ElementTree as ET

from PyQt5.QtWidgets import QApplication, QMessageBox
from . import permission as gate
from .data import ROOT, LITE, catalog, replay, verify
from .desktop import Desktop
from .episode import Episode, Halt
from .native import prepare, Display
from .world import solids, beams


class Offline(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.scenes = catalog()
        cls.scene = cls.scenes['fk44']
        cls.samples = replay(cls.scene)[:3]

    def test_presets(self):
        for k,s in self.scenes.items():
            if k in gate.PRESETS:
                gate.layout(s)
            else:
                with self.assertRaises(ValueError):
                    gate.layout(s)
        for kv in (dict(seed=1),dict(goal=(8.,2.)),dict(goal=(.12,-.56)),
                   dict(world='fake'),dict(start=(3.99,0.,0.)),dict(box=())):
            with self.assertRaises(ValueError):
                gate.layout(replace(self.scene,**kv))

    def test_no_permission(self):
        with TemporaryDirectory() as tmp, patch.object(gate,'AUTH',Path(tmp)/'missing'), \
                patch('subprocess.Popen') as proc, patch.object(gate,'lock') as lock:
            for mode in ('2d','3d','real'):
                with self.assertRaisesRegex(ValueError,'Chưa kích hoạt'):
                    gate.issue(mode,self.scene)
            proc.assert_not_called()
            lock.assert_not_called()
            with self.assertRaises(ValueError):
                gate.isolated('pf03-'+'0'*32,os.readlink('/proc/self/ns/net'))

    def test_revocation(self):
        with TemporaryDirectory() as tmp, patch.object(gate,'AUTH',Path(tmp)/'test'), \
                patch.object(gate,'RUNS',Path(tmp)):
            gate.AUTH.touch()
            with self.assertRaises(ValueError):
                gate.receipt()
            (Path(tmp)/'REVOKED').touch()
            with self.assertRaisesRegex(ValueError,'thu hồi'):
                gate.receipt()

    def test_capacity_once(self):
        with TemporaryDirectory() as tmp:
            p = Path(tmp)/'dummy'
            gate.write(p,dict(test=True))
            with gate.lock(p):
                with self.assertRaises(ValueError):
                    gate.lock(p)
            with gate.lock(p):
                with self.assertRaises(FileExistsError):
                    gate.write(p,dict(test=False))
            with self.assertRaises(ValueError):
                verify(p,'0'*64)

    def test_invalid_target_or_remote(self):
        with self.assertRaises(ValueError):
            gate.dependencies('real')
        with self.assertRaises(ValueError):
            gate.sandbox(ROOT,ROOT,ROOT,dict(DISPLAY='host:11',XAUTHORITY='/tmp/x'))
        with patch.object(gate,'receipt',return_value={}), \
                patch.object(gate.sys,'orig_argv',gate.PYTHON+['2d']), \
                patch.dict(os.environ,SSH_CONNECTION='test'):
            with self.assertRaisesRegex(ValueError,'desktop'):
                gate.authorize('2d',self.scene)

    def test_stale_pin(self):
        with patch.object(gate,'receipt',return_value=dict(candidate='0'*40)), \
                patch.object(gate.sys,'orig_argv',gate.PYTHON+['2d']), \
                patch.dict(os.environ,dict(DISPLAY=':0'),clear=True):
            with self.assertRaisesRegex(ValueError,'commit'):
                gate.authorize('2d',self.scene)

    def test_native_contract(self):
        xml = ET.fromstring('<gui>'+(ROOT/'demo/presentation.config').read_text()+'</gui>')
        self.assertEqual([p.get('filename') for p in xml.iter('plugin')],
                         ['MinimalScene','TransportSceneManager'])
        self.assertEqual(len(gate.dependencies('3d')),25)
        for key in gate.PRESETS:
            s = self.scenes[key]
            with TemporaryDirectory() as tmp:
                folder = Path(tmp)/'research/gazebo_lite'/key
                folder.mkdir(parents=True)
                self.assertEqual(len(prepare(folder,s)),8)
                expected = json.loads((ROOT/'demo/inputs.json').read_bytes())[key]
                self.assertEqual({p.name:gate.sha(p) for p in folder.iterdir() if p.is_file()},expected)
                self.assertEqual(json.loads((folder/'seed.json').read_bytes()),s.seed)
                self.assertEqual(json.loads((folder/'case.json').read_bytes())[1:],
                                 [s.epoch,list(s.start),list(s.goal),list(s.box)])
                exp = (folder/'experiment.inc').read_text()
                self.assertEqual(exp.replace('  display.show(globals(),t,z)\n  display.pace()\n','')
                                 .removesuffix('\ndisplay.end(globals())\n'),
                                 (LITE/'session/experiment.inc').read_text())
                self.assertNotIn('guard.py',[p.name for p in folder.iterdir()])
                self.assertIn('batch=False',(folder/'runner.inc').read_text())
                self.assertEqual((folder/'boxes.sdf').read_text().count('<collision '),len(solids(s))+1)
                for f in ('obs.inc','observe.inc','control.inc'):
                    self.assertEqual((folder/f).read_bytes(),(LITE/'session'/f).read_bytes())

    def test_pause_speed_stop_reset(self):
        # Chỉ dùng đồng hồ trơ trong kiểm thử.
        ep = Episode.__new__(Episode)
        ep.check_resources = Mock()
        ep.r = dict(id='test')
        ep.last = 500000000
        ep.due = 0.
        def control(state,speed):
            return json.dumps(dict(mono=10,seq=4,id='test',state=state,speed=speed)).encode()
        with patch('demo.episode.time.monotonic',return_value=10.), \
                patch('demo.episode.time.sleep'),patch('demo.episode.atomic') as ack:
            for speed in (.25,1.,4.):
                ep.due=0
                with patch.object(Path,'read_bytes',side_effect=[control('pause',speed),
                        control('pause',speed),control('play',speed)]):
                    ep.pace()
                    self.assertAlmostEqual(ep.due,10+.1/speed)
                    self.assertEqual(ep.last,500000000)
                    ack.assert_called_with('paused.json',dict(ns=500000000,seq=4))
            for key in ('stop','reset'):
                with patch.object(Path,'read_bytes',return_value=control(key,1.)):
                    with self.assertRaises(Halt):
                        ep.pace()
            for bad in [control('play',5.),control('bad',1.)]:
                with patch.object(Path,'read_bytes',return_value=bad),self.assertRaises(ValueError):
                    ep.pace()

    def test_frames(self):
        ep = Episode.__new__(Episode)
        ep.r = dict(epoch=self.scene.epoch)
        ep.path,ep.last,ep.trace = [],None,io.StringIO()
        first,second,third = self.samples
        ep.frame(first)
        for f in (first,third,replace(second,rays=()),replace(second,rays=(None,)*360)):
            with self.assertRaises(ValueError):
                ep.frame(f)
        partial = replace(second,rays=(None,)+second.rays[1:])
        ep.frame(partial)
        _,_,valid,fill = beams(partial,solids(self.scene))
        self.assertFalse(valid[0] or fill[0] or fill[-1])
        self.assertEqual(ep.path,[first.pose[:2],second.pose[:2]])

    def test_windows(self):
        for mode in ('2d','3d'):
            d = Desktop(mode)
            d.show()
            with patch.object(gate,'AUTH',ROOT/'missing'),patch.object(QMessageBox,'warning') as err:
                d.buttons['play'].click()
                err.assert_called_once()
                self.assertIsNone(d.proc)
            d.pick.setCurrentIndex(2)
            self.assertEqual(d.scene,self.scene)
            for w,h in ((1366,768),(1920,1080),(600,660)):
                d.resize(w,h)
                d.stack.setCurrentIndex(1)
                d.canvas.content = (self.scene,self.samples,2,'DEMO_NEW '+mode.upper(),True)
                self.app.processEvents()
                self.assertFalse(d.grab().isNull())
                self.assertLessEqual(d.width(),w)
                for b in (*d.buttons.values(),d.speed,d.pick,d.save,d.details):
                    if b.isVisible():
                        self.assertTrue(d.rect().contains(b.geometry()))
            d.buttons['reset'].click()
            self.assertIsNone(d.canvas.content)
            d.close()

    def test_hold(self):
        # Kiểm thuần phép tổng hợp với hàm đọc trơ, không ghi outcome.
        d = Display(SimpleNamespace(r={},scene=self.scene,last=3000000000))
        for v,ok in ((.01,True),(.01001,False)):
            self.assertFalse(d.hold(dict(finish=3000000000,success=0,hit=False,fault=False,reason='horizon',
                       state_at=lambda t:(self.scene.goal,v,0.))))
            self.assertEqual(d.hold(dict(finish=3010000000,success=10000000,hit=False,fault=False,reason='goal',
                       state_at=lambda t:(self.scene.goal,v,0.))),ok)

    def test_denied_without_launch(self):
        with patch.object(gate, 'receipt',side_effect=ValueError(gate.LOCAL)), \
                patch('demo.episode.run') as worker, patch.object(gate,'write') as writer:
            for key in gate.PRESETS:
                for target in gate.TARGETS:
                    with self.assertRaises(ValueError):
                        gate.issue(target,self.scenes[key])
            writer.assert_not_called()
            worker.assert_not_called()

    def test_no_historical_guard(self):
        from .backend import basic
        from .native import run_lite
        with patch('demo.session.validate',side_effect=PermissionError), \
                patch('demo.backend._definitions') as definitions:
            with self.assertRaises(PermissionError):
                basic(self.scene,Mock())
            definitions.assert_not_called()
        with self.assertRaises(ValueError):
            run_lite(object())
        with self.assertRaises(ValueError):
            ep = Episode.__new__(Episode)
            ep.r = {}
            ep.confirm('2d',self.scene)
