"""Phép chiếu của bản ghi FINAL48. Không gọi máy mô phỏng."""
import math
from functools import lru_cache
import xml.etree.ElementTree as ET

import numpy as np
from PyQt5.QtCore import QPointF

from .data import LITE, require


@lru_cache(maxsize=48)
def solids(scene):
    # catalog đã kiểm SHA. SDF 1.9 của panel dùng tiền tố gz chưa khai báo.
    raw = (LITE/'worlds'/scene.world).read_text()
    root = ET.fromstring(raw.replace('<sdf ', '<sdf xmlns:gz="urn:gz" ', 1))
    result = {}
    for model in root.findall('world/model'):
        name = model.get('name')
        if name == 'ground_plane':
            continue
        x, y, z, *angles = map(float, model.findtext('pose').split())
        dims = model.findtext('link/visual/geometry/box/size')
        require(dims == model.findtext('link/collision/geometry/box/size')
                and not any(angles), 'Hộp SDF không đồng nhất')
        a, b, h = map(float, dims.split())
        require(z == h/2 and model.findtext('static') == 'true', 'Sai đáy hộp')
        result[name] = (x-a/2, x+a/2, y-b/2, y+b/2, h)
    require(set(result) == {'X-1', 'X1', 'Y-1', 'Y1'} |
            ({'obstacle'} if scene.box else set()), 'Sai danh sách vật thể')
    if scene.box:
        require(math.dist(result['obstacle'][:4], scene.box) < 1e-10, 'Sai hộp')
    return result


class Camera:
    """Chiếu trực giao theo mét. +Z gần mắt, trục dọc Qt hướng xuống."""
    def __init__(self, boxes, tilted, target=None):
        a, b = (.21, .385) if tilted else (0., 0.)
        c, s, u, v = math.cos(a), math.sin(a), math.cos(b), math.sin(b)
        self.axes = np.array([[c, s, 0], [-s*u, c*u, v], [s*v, -c*v, u]])
        pts = np.array([(x, y, z) for l, r, d, t, h in boxes.values()
                        for x in (l, r) for y in (d, t) for z in (0, h)]) @ self.axes.T
        lo, hi = pts.min(0), pts.max(0)
        self.unit = min(680/(hi[0]-lo[0]), 598/(hi[1]-lo[1]))
        self.center = (hi+lo)/2
        if target is not None:
            self.unit = 485
            self.center = self.axes @ (*target, 0.)

    def __call__(self, x, y, z=0.):
        a, b = self.axes[:2]
        return QPointF(373+self.unit*(a[0]*x+a[1]*y-self.center[0]),
                       328-self.unit*(b[0]*x+b[1]*y+b[2]*z-self.center[1]))


# Direct.cc dùng góc double trước khi ghi bản tin float32.
ANGLES = np.deg2rad(np.arange(-180, 180))
DIRECTIONS = np.column_stack((np.cos(ANGLES), np.sin(ANGLES), np.zeros(360)))


def rotation(frame):
    from scipy.spatial.transform import Rotation
    return Rotation.from_quat(frame.xyz_q[3:]).as_matrix()


def beams(frame, boxes):
    """Không kéo dài phép đo. Loại tia xuyên khối, ngắt dải tại cạnh khuất."""
    rot = rotation(frame)
    origin = frame.xyz_q[:3] + rot @ [-.031765, 0., .14]
    directions = DIRECTIONS @ rot.T
    values = np.asarray(frame.rays, dtype=float)
    good = np.isfinite(values) & (values >= .1) & (values <= 8)
    points = origin + directions * np.where(good, values, 0.)[:, None]
    # Mỗi tam giác phủ phải nằm cùng nửa không gian ngoài mỗi hộp.
    # Dung sai 2 µm cho làm tròn range float32 và mặt lưới Gazebo.
    fill = np.ones(360, dtype=bool)
    for l, r, d, t, h in boxes.values():
        outside = np.zeros(360, dtype=bool)
        adjacent = np.zeros(360, dtype=bool)
        for j, low, high in ((0, l, r), (1, d, t), (2, 0, h)):
            if low < origin[j] < high:
                continue
            side = (points[:, j] <= low+2e-6 if origin[j] <= low
                    else points[:, j] >= high-2e-6)
            outside |= side
            adjacent |= side & np.roll(side, -1)
        # Tia xiên có thể vòng qua một góc rồi chạm tường khác.
        if not outside.all():
            with np.errstate(divide='ignore', invalid='ignore'):
                a = (np.array([l, d, 0])-origin)/directions
                b = (np.array([r, t, h])-origin)/directions
            near = np.minimum(a, b).max(axis=1)
            far = np.maximum(a, b).min(axis=1)
            good &= outside | ~((far >= near) & (near >= 0) & (near < values-2e-6))
        if not adjacent.all():
            # Kiểm thêm hai trục pháp tuyến của cặp tia. Toàn hộp phải
            # nằm ngoài góc quét hẹp nếu thiếu mặt chung ở phép kiểm trên.
            corners = np.array([[l,d], [r,d], [l,t], [r,t]]) - origin[:2]
            normals = np.column_stack((-directions[:, 1], directions[:, 0]))
            side = normals @ corners.T
            adjacent |= (side.max(1) < 0) | np.roll(side.min(1) > 0, -1)
        fill &= adjacent
    distances = np.where(good, values, 0.)
    fill &= good & np.roll(good, -1) & (np.abs(distances-np.roll(distances, -1)) < .18)
    return origin, points, good, fill
