"""Chỉ nạp STL khi xem cảnh 3D. Không ghi mã máy vào cây nguồn."""
import ctypes as ct
from functools import lru_cache
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

import numpy as np
from PyQt5.QtGui import QImage

from .build_cad import triangles
from .world import rotation


@lru_cache(maxsize=1)
def renderer():
    with TemporaryDirectory() as tmp:
        lib = Path(tmp)/'mesh.so'
        subprocess.run(['g++', '-std=c++17', '-O3', '-shared', '-fPIC',
                        Path(__file__).with_suffix('.cc'), '-o', lib], check=True)
        raster = ct.CDLL(str(lib)).raster
        raster.argtypes = [ct.c_void_p, ct.c_int, ct.c_void_p, ct.c_int,
                           ct.c_float, ct.c_void_p]
        raster.restype = None
    return raster, np.frombuffer(b''.join(triangles()), '<f4').reshape(-1, 10)


SIDE = .64


def model(frame, camera):
    raster, mesh = renderer()
    axes = np.ascontiguousarray(camera.axes @ rotation(frame), dtype='f')
    n = 768
    pixels = np.zeros((n, n), dtype='u4')
    raster(mesh.ctypes.data, len(mesh), axes.ctypes.data, n, n/SIDE, pixels.ctypes.data)
    return QImage(pixels.data, n, n, QImage.Format_ARGB32_Premultiplied).copy()
