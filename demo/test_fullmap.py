"""Đối chiếu trình xem với bản ghi gốc, không khởi động mô phỏng."""
from dataclasses import replace
import math
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

import numpy as np
from PyQt5.QtCore import QPointF
from PyQt5.QtWidgets import QApplication

from .data import DEFAULT, ROOT, catalog, replay
from .main import main
from .overview import trail
from .render import image
from .ui import Window
from .world import Camera, beams, rotation, solids


class FullMap(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.scenes = catalog()
        cls.scene = cls.scenes['fk44']
        cls.frames = replay(cls.scene)
        cls.boxes = solids(cls.scene)

    def test_all_worlds_fit(self):
        for scene in self.scenes.values():
            boxes = solids(scene)
            self.assertEqual(len(boxes), 4 + bool(scene.box))
            for tilted in (False, True):
                xy = Camera(boxes, tilted)
                np.testing.assert_allclose(xy.axes @ xy.axes.T, np.eye(3), atol=1e-14)
                for l, r, b, t, h in boxes.values():
                    self.assertEqual(h, 1)
                    for x in (l, r):
                        for y in (b, t):
                            for z in (0, h):
                                p = xy(x, y, z)
                                self.assertTrue(12 < p.x() < 734 and 12 < p.y() < 644)
                if not tilted:
                    self.assertAlmostEqual(xy(1, 0).x()-xy(0, 0).x(), xy.unit)
                    self.assertAlmostEqual(xy(0, 0).y()-xy(0, 1).y(), xy.unit)
                self.assertEqual(Camera(boxes, tilted, scene.goal)(*scene.goal), QPointF(373,328))

    def test_shadows_and_invalid(self):
        f = self.frames[0]
        rays = list(f.rays)
        rays[:6] = None, math.inf, math.nan, .09, 8.1, 6.
        # Tia thứ sáu bị kéo dài sai qua hộp để kiểm tra loại bỏ.
        _, _, visible, filled = beams(replace(f, rays=tuple(rays)), self.boxes)
        self.assertFalse(visible[:6].any())
        self.assertFalse(filled[:6].any() or filled[-1])
        _, _, visible, filled = beams(f, self.boxes)
        self.assertTrue(visible.all())
        self.assertGreater(filled.sum(), 340)
        jumps = np.abs(np.diff(f.rays)) > .5
        self.assertTrue(jumps.any())
        self.assertFalse(filled[:-1][jumps].any())

    def test_source_markers_and_direct(self):
        f = self.frames[120]
        self.assertEqual(f.ns, 13200000000)
        self.assertAlmostEqual(math.dist(self.scene.start, self.frames[0].pose), 0, places=7)
        self.assertAlmostEqual(math.dist(self.scene.goal, f.pose[:2]), f.distance)
        self.assertAlmostEqual(math.atan2(rotation(f)[1,0], rotation(f)[0,0]), f.pose[2])
        self.assertEqual(trail(self.frames, 0), [self.frames[0].pose[:2]])
        self.assertEqual(trail(self.frames, 120), [a.pose[:2] for a in self.frames[:121]])
        # Tọa độ độc lập từ home/beams.tsv.zst, đơn vị mét.
        o, pts, _, _ = beams(self.frames[0], self.boxes)
        np.testing.assert_allclose(o, [-.9856569665637462, -.7963785996510908, .2058721825199153],
                                   atol=1e-12, rtol=0)
        np.testing.assert_allclose(pts[0], [.0681294948, -.1597041397, .2058720627],
                                   atol=1e-7, rtol=0)
        self.assertEqual(len(f.observation), 81)
        self.assertIsNone(f.hit)
        self.assertIs(self.frames[-1].hit, False)
        self.assertFalse(self.frames[-1].observation)

    def test_synchronization(self):
        window = Window(self.scenes, 'fk44', DEFAULT)
        self.addCleanup(window.close)
        window.slider.setValue(120)
        window.projection.setCurrentIndex(1)
        self.assertTrue(window.canvas.tilted)
        self.assertEqual(window.player.current, self.frames[120])
        for tilted in (True, False):
            window.projection.setCurrentIndex(int(tilted))
            self.assertEqual(window.canvas.content[2], 120)
            im = image(*window.canvas.content, tilted=tilted)
            self.assertFalse(im.isNull())
            xy = Camera(self.boxes, tilted)
            for pt, color in [(xy(*self.scene.start[:2]), '#5037ad'),
                              (xy(*self.scene.goal), '#bd2349')]:
                x, y = round(2*pt.x()), round(2*pt.y())
                self.assertTrue(any(im.pixelColor(x+i,y+j).name() == color
                                    for i in range(-10,11) for j in range(-10,11)))
        window.follow.click()
        window.full.click()
        self.assertFalse(window.follow.isChecked())
        window.buttons['reset'].click()
        self.assertEqual(window.player.index, 0)

    def test_offline_only(self):
        with patch('sys.argv', ['demo', 'replay3d', '--live']), patch('demo.session.run') as run:
            with self.assertRaises(ValueError):
                main()
            run.assert_not_called()
        config = ET.fromstring('<gui>'+(ROOT/'demo/overview.config').read_text()+'</gui>')
        self.assertEqual([p.get('filename') for p in config.findall('plugin')],
                         ['MinimalScene', 'TransportSceneManager', 'InteractiveViewControl'])
        self.assertEqual(config.findtext('plugin/camera_pose'), '-6 0 16 0 1.212025657 0')
