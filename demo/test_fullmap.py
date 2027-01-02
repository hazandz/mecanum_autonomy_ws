"""Đối chiếu trình xem với bản ghi gốc, không khởi động mô phỏng."""
from dataclasses import replace
import math
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

import numpy as np
from PyQt5.QtCore import QPointF, Qt, QTimer
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication, QPlainTextEdit, QWidget

from .data import DEFAULT, ROOT, catalog, replay
from .main import main
from .overview import collision_text, trail, viewport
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
                transform, _, _, _ = viewport(im.width(), im.height(), True)
                pixel = transform.map(pt)
                x, y = round(pixel.x()), round(pixel.y())
                self.assertTrue(any(im.pixelColor(x+i,y+j).name() == color
                                    for i in range(-10,11) for j in range(-10,11)))
        window.follow.click()
        window.full.click()
        self.assertFalse(window.follow.isChecked())
        window.buttons['reset'].click()
        self.assertEqual(window.player.index, 0)

    def test_outcome_only(self):
        self.assertEqual(collision_text(None), 'Chưa có kết quả va chạm')
        self.assertEqual(collision_text(True), 'Có va chạm')
        self.assertEqual(collision_text(False), 'Không va chạm')
        self.assertTrue(all(f.hit is None for f in self.frames[:-1]))
        self.assertIs(self.frames[-1].hit, False)
        self.assertLess(self.frames[342].distance, .05)
        self.assertEqual(self.frames[342].state, 'Tiếp cận')
        self.assertEqual(self.frames[355].state, 'Giữ sau T5')
        self.assertEqual(self.frames[-1].state, 'Đạt T5 · giữ 3 s')
        self.assertEqual(self.frames[-1].ns-self.frames[355].ns, 3_000_000_000)

    def test_keyboard_and_layout(self):
        w = Window(self.scenes, 'fk44', DEFAULT)
        self.addCleanup(w.close)
        w.show()
        self.app.processEvents()
        self.assertEqual(w.selector.count(), 48)
        self.assertTrue(w.full.isChecked())
        for width, height in [(1024, 600), (1366, 768), (1920, 1080)]:
            w.resize(width, height)
            self.app.processEvents()
            self.assertEqual((w.width(), w.height()), (width, height))
            self.assertGreater(w.canvas.height(), .75*height)
            widgets = w.findChildren(QWidget, options=Qt.FindDirectChildrenOnly)
            rects = [c.geometry() for c in widgets if c.isVisible()]
            for j, rect in enumerate(rects):
                self.assertTrue(w.rect().contains(rect))
                self.assertFalse(any(rect.intersects(r) for r in rects[:j]))
            transform, _, top, bottom = viewport(w.canvas.width(), w.canvas.height(), False)
            self.assertEqual(transform.m11(), transform.m22())
            for tilted in (False, True):
                xy = Camera(self.boxes, tilted)
                for l, r, b, t, h in self.boxes.values():
                    for x in (l, r):
                        for y in (b, t):
                            for z in (0, h):
                                pt = transform.map(xy(x, y, z))
                                self.assertTrue(top < pt.y() < bottom and 0 < pt.x() < width)

        for k, delay in enumerate((400, 200, 100, 50, 25)):
            w.speed.setCurrentIndex(k)
            self.assertEqual(w.player.delay, delay)
            self.assertEqual(w.player.current, self.frames[0])
        for state in ('Đang phát', 'Tạm dừng', 'Đang phát', 'Tạm dừng'):
            QTest.keyClick(w, Qt.Key_Space)
            self.assertEqual(w.player.state, state)
            self.assertEqual(w.save.isEnabled(), state == 'Tạm dừng')
        w.slider.setValue(341)
        QTest.keyClick(w.slider, Qt.Key_Right)
        QTest.keyClick(w, Qt.Key_F)
        self.assertTrue(w.follow.isChecked())
        QTest.keyClick(w, Qt.Key_M)
        self.assertTrue(w.full.isChecked())
        self.assertEqual(w.player.current, self.frames[342])
        observed = []

        def close_details():
            dialog = self.app.activeModalWidget()
            if dialog:
                observed.append(dialog.findChild(QPlainTextEdit).toPlainText())
                QTest.keyClick(dialog, Qt.Key_Escape)

        QTimer.singleShot(0, close_details)
        QTest.keyClick(w, Qt.Key_D)
        self.app.processEvents()
        self.assertEqual(len(observed[0].splitlines()), 82)
        QTest.keyClick(w, Qt.Key_R)
        self.assertEqual(w.player.index, 0)
        with patch.object(w, 'save_files') as save:
            for movie, action in enumerate(w.save.menu().actions()):
                action.trigger()
                save.assert_called_with(bool(movie))
            self.assertEqual(save.call_count, 2)

    def test_offline_only(self):
        with patch('sys.argv', ['demo', 'replay3d', '--live']), patch('demo.session.run') as run:
            with self.assertRaises(ValueError):
                main()
            run.assert_not_called()
        config = ET.fromstring('<gui>'+(ROOT/'demo/overview.config').read_text()+'</gui>')
        self.assertEqual([p.get('filename') for p in config.findall('plugin')],
                         ['MinimalScene', 'TransportSceneManager', 'InteractiveViewControl'])
        self.assertEqual(config.findtext('plugin/camera_pose'), '-6 0 16 0 1.212025657 0')
