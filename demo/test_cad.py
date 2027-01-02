"""Đối chiếu trực tiếp phép chiếu với URDF đã ghim và bản ghi FINAL48."""
import math
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

import numpy as np
from PyQt5.QtCore import QPointF, Qt
from PyQt5.QtGui import QImage, QPainter
from PyQt5.QtWidgets import QApplication

from . import render, session
from .build_cad import visuals, SIDE
from .data import DEFAULT, LITE, ROOT, catalog, replay, verify
from .ui import Window


class Cad(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.scenes = catalog()

    def test_sources(self):
        verify(render.CAD, render.CAD_SHA)
        verify(LITE/'session/model.urdf',
               'acc37b1defde9f6583ef7ce91762b9356f1149fc4e93823b4a80f61814b1ca51')
        for line in (ROOT/'research/model.sha256').read_text().splitlines():
            digest, path = line.split()
            verify(ROOT/path, digest)
        self.assertEqual(render.CAD_SIDE, SIDE)
        self.assertEqual(render.sprite().pixelColor(0, 0).alpha(), 0)
        bounds = {}
        for name, pts, _ in visuals():
            bounds[name] = (pts.min((0, 1)), pts.max((0, 1)))
        self.assertEqual(len(bounds), 7)
        for wheel, sx, sy in [('LF', 1, 1), ('RF', 1, -1), ('LB', -1, 1), ('RB', -1, -1)]:
            low, high = bounds['Wheel_'+wheel+'_1']
            self.assertTrue(low[0]*sx > 0 and low[1]*sy > 0 and high[0]*sx > 0 and high[1]*sy > 0)
        self.assertLess(bounds['lidar_frame'][1][0], 0)
        self.assertGreater(bounds['IntelRealsense_D435_Multibody_1'][0][0], 0)
        lidar = ET.parse(LITE/'session/model.urdf').find("joint[@name='Lidar_Joint']/origin")
        self.assertEqual(float(lidar.get('xyz').split()[0]), -.031765)

    def test_pose(self):
        # 1 px/mm. Kiểm camera ở phía trước và toàn bóng xe với tâm lệch gốc ảnh.
        for angle in (0, 90, -90, 180):
            with self.subTest(angle=angle):
                im = QImage(600, 600, QImage.Format_RGBA8888)
                im.fill(Qt.transparent)
                p = QPainter(im)
                render.vehicle(p, QPointF(268, 327), 1000, math.radians(angle))
                p.end()
                a = np.frombuffer(im.constBits().asstring(im.sizeInBytes()), 'u1').reshape(600, 600, 4)
                a = np.rot90(a[107:547, 48:488], -angle//90)
                y, x = np.where(a[:, :, 3] > 127)
                np.testing.assert_allclose([x.min(), x.max(), y.min(), y.max()], [27, 409, 95, 344], atol=2)
                self.assertGreater(a[220, 275, 0], 195)
                self.assertLess(a[220, 125, 0], 60)
                self.assertEqual(a[220, 125, 3], 255)
                if angle == 0:
                    ref = a
                else:
                    self.assertLess(np.abs(ref.astype(int)-a).mean(), 1)

    def test_gui(self):
        window = Window(self.scenes, 'fk00', DEFAULT)
        self.addCleanup(window.close)
        window.show()
        window.full.click()
        window.follow.click()
        window.outline.click()
        self.assertEqual(window.canvas.content[4:], (False, True, True))
        window.slider.setValue(20)
        self.assertEqual(window.player.current, replay(self.scenes['fk00'])[20])
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)/'export'
            render.export(folder, *window.canvas.content)
            self.assertEqual(QImage(str(folder/'snapshot.png')).width(), 2240)
        window.full.click()
        self.assertFalse(window.follow.isChecked())

    def test_denied(self):
        with patch('demo.session.one') as launch:
            for target, mode, scene in [('LITE', 'manual', 'fk00'), ('BASIC', 'show', 'fk16'),
                                        ('BASIC', 'manual', 'fk00')]:
                with self.assertRaises((PermissionError, ValueError)):
                    session.run(target, self.scenes[scene], mode)
            launch.assert_not_called()
