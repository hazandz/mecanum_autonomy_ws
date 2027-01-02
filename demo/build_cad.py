"""Tạo PNG từ các visual thật tại góc khớp 0, chỉ chạy ngoại tuyến."""
import argparse
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import xml.etree.ElementTree as ET

import numpy as np
from PIL import Image
from scipy.ndimage import gaussian_filter
from scipy.spatial.transform import Rotation

from .data import FROZEN, ROOT, LITE, require, verify

HERE = ROOT/'demo'
SIDE = 0.44
SIZE = 1536


def transform(node):
    origin = node.find('origin')
    def parse(k):
        return np.fromstring(origin.get(k), sep=' ')

    return Rotation.from_euler('xyz', parse('rpy')).as_matrix(), parse('xyz')


def visuals():
    lock = HERE/'frozen.sha256'
    verify(lock, FROZEN)
    pins = {ROOT/name: value for value, name in map(str.split, lock.read_text().splitlines())}
    model = LITE/'session/model.urdf'
    verify(model, pins[model])
    xml = ET.parse(model)
    joints = {j.find('child').get('link'): j for j in xml.findall('joint')}
    colors = {m.get('name'): float(m.find('color').get('rgba').split()[0])
              for m in xml.findall('material')}
    for link in xml.findall('link'):
        name = link.get('name')
        visual, = link.findall('visual')
        mesh = visual.find('geometry/mesh')
        path = ROOT/'ros2_ws/src'/mesh.get('filename').removeprefix('package://')
        verify(path, pins[path])
        data = np.fromfile(path, dtype='3<f4,(3,3)<f4,<u2', offset=84)
        points = data['f1'].astype(float)*np.fromstring(mesh.get('scale'), sep=' ')
        rot, xyz = transform(visual)
        points = points @ rot.T + xyz
        if name != 'base_link':
            joint = joints[name]
            require(joint.find('parent').get('link') == 'base_link', 'Sai cây khớp')
            rot, xyz = transform(joint)
            points = points @ rot.T + xyz
        yield name, points, colors[visual.find('material').get('name')]


def triangles():
    # Ánh sáng xiên và phản xạ mềm để phân biệt các con lăn màu đen.
    for name, pts, grey in visuals():
        print(name, len(pts), pts.min((0, 1)), pts.max((0, 1)))
        normals = np.cross(pts[:, 1]-pts[:, 0], pts[:, 2]-pts[:, 0])
        normals /= np.maximum(np.linalg.norm(normals, axis=1, keepdims=True), 1e-15)
        light = np.maximum(0, normals @ [-.48, .54, .69])
        shine = np.maximum(0, normals @ [-.26, .30, .918])**24
        value = grey*(.50+.94*light)+.20*shine
        yield np.column_stack((value, pts.reshape(-1, 9))).astype('<f4').tobytes()


def build(dest):
    n = SIZE*2
    with TemporaryDirectory() as tmp:
        exe = Path(tmp)/'cad_depth'
        subprocess.run(['g++', '-std=c++17', '-O2', HERE/'cad_depth.cc', '-o', exe], check=True)
        raw = subprocess.check_output([exe, str(n), str(SIDE)], input=b''.join(triangles()))
    z, color = np.frombuffer(raw, '<f4').reshape(n, n, 2).transpose(2, 0, 1)
    # Tương phản theo độ sâu cho mép và hốc. Kênh alpha chỉ lấy từ bề mặt.
    visible = z > -1
    depth = np.where(visible, z, -.08)
    edge = depth-gaussian_filter(depth, 3)
    grey = color + np.clip(24*edge, -.09, .16)
    rgba = np.empty((n, n, 4), 'u1')
    for i, tint in enumerate((.95, 1., 1.06)):
        rgba[:, :, i] = np.clip(grey*255*tint, 0, 255)
    rgba[:, :, 3] = visible*255
    with dest.open('xb') as f:
        Image.fromarray(rgba).resize((SIZE, SIZE), Image.Resampling.LANCZOS).save(f, 'PNG')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    build(parser.parse_args().output)
