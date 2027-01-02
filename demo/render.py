"""Vẽ một ảnh từ snapshot bất biến, dùng chung cho Qt, PNG và video phát lại."""
from PyQt5.QtCore import Qt, QPointF, QRectF
from PyQt5.QtGui import QColor, QFont, QImage, QPainter, QPen, QPolygonF
import csv
import json
import math
from dataclasses import asdict
from .data import ROOT, FINAL, FROZEN, INDEX, require

INK = '#142f46'
MUTED = '#49637b'
TEAL = '#007866'
BLUE = '#2058c9'
ORANGE = '#b44c14'
LINE = '#d8e3ed'
REPLAY = 'REPLAY_ORIGINAL'
LIVE = 'SIM DEMO_NEW'
NAMES = {'open': 'Trống', 'static': 'Tĩnh', 'wide': 'Vòng tránh'}


def title(s):
    return f'{s.key}   {NAMES[s.kind]} · {s.kind}'


def draw(p, width, height, s, frames, index, mode=REPLAY, full=False):
    p.save()
    p.setRenderHint(QPainter.Antialiasing)
    p.fillRect(0, 0, width, height, QColor('#edf2f7'))
    scale = min(width/1120, height/656)
    p.translate((width-scale*1120)/2, (height-scale*656)/2)
    p.scale(scale, scale)
    f = frames[index]

    def pen(color, weight=1, dash=False):
        p.setPen(QPen(QColor(color), weight, Qt.DashLine if dash else Qt.SolidLine,
                      Qt.RoundCap, Qt.RoundJoin))

    def box(x, y, w, h, fill, radius=12):
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(fill))
        p.drawRoundedRect(QRectF(x, y, w, h), radius, radius)
        p.setBrush(Qt.NoBrush)

    def label(x, y, value, size=15, color=INK, bold=False, right=False):
        font = QFont('DejaVu Sans')
        font.setPixelSize(size)
        font.setBold(bold)
        p.setFont(font)
        pen(color)
        p.drawText(QPointF(x-(p.fontMetrics().horizontalAdvance(value) if right else 0), y), value)

    def line(x, y, u, v):
        p.drawLine(QPointF(x, y), QPointF(u, v))

    box(10, 8, 636, 640, 'white')
    box(658, 8, 452, 640, 'white')
    label(30, 40, title(s), 20, INK, True)
    label(626, 39, 'world   /   mét', 14, MUTED, right=True)
    view = QRectF(30, 56, 596, 526)
    p.fillRect(view, QColor('#f4f8fc'))
    p.save()
    p.setClipRect(view)
    points = [s.start[:2], s.goal]
    if s.box:
        l, r, b, t = s.box
        points.extend([(l, b), (r, t)])
    points.extend(a.pose[:2] for a in frames)
    xs, ys = zip(*points)
    cx, cy = (max(xs)+min(xs))/2, (max(ys)+min(ys))/2
    unit = min(596/(max(xs)-min(xs)+1.65), 526/(max(ys)-min(ys)+1.65))
    if full:
        cx, cy, unit = 0, 0, 61

    def xy(x, y):
        return QPointF(328+(x-cx)*unit, 319-(y-cy)*unit)

    def rect(l, r, b, t):
        return QRectF(xy(l, t), xy(r, b))

    pen(LINE)
    for i in range(-8, 9):
        p.drawLine(xy(i/2, -4), xy(i/2, 4))
        p.drawLine(xy(-4, i/2), xy(4, i/2))
    pen(INK, 3)
    p.drawRect(rect(-4, 4, -4, 4))
    if s.box:
        p.fillRect(rect(*s.box), QColor('#52677e'))
        p.drawRect(rect(*s.box))
    x, y, yaw = f.pose
    center = xy(x, y)
    origin = xy(x-.031765*math.cos(yaw), y-.031765*math.sin(yaw))
    pen('#352064bf', 1)
    for i, ray in enumerate(f.rays):
        if ray is not None:
            a = yaw+math.radians(i-180)
            p.drawLine(origin, origin + QPointF(unit*ray*math.cos(a), -unit*ray*math.sin(a)))
    pen(TEAL, 4)
    trail = QPolygonF([xy(*a.pose[:2]) for a in frames[:index+1]])
    p.drawPolyline(trail)
    p.drawEllipse(trail[0], 5, 5)
    pen(BLUE, 1.6, True)
    p.drawEllipse(center, .35*unit, .35*unit)
    p.save()
    p.translate(center)
    p.rotate(-math.degrees(yaw))
    pen(INK, 2)
    p.setBrush(QColor('#d2e2ff'))
    p.drawRoundedRect(QRectF(-.20*unit, -.14*unit, .40*unit, .28*unit), 3, 3)
    pen(BLUE, 3)
    line(-.10*unit, 0, .16*unit, 0)
    for sign in (-1, 1):
        line(.09*unit, sign*.06*unit, .16*unit, 0)
    p.restore()
    goal = xy(*s.goal)
    pen(ORANGE, 2)
    p.drawEllipse(goal, .05*unit, .05*unit)
    for sign in (-1, 1):
        p.drawLine(goal+QPointF(-6, sign*6), goal+QPointF(6, -sign*6))
    length = .5 if unit > 100 else 1
    pen(INK, 2)
    line(50, 558, 50+unit*length, 558)
    label(50, 548, f'{length:g} m', 14, INK, True)
    p.restore()
    label(30, 607, '●  Quỹ đạo', 14, TEAL, True)
    label(162, 607, '×  Đích  5 cm', 14, ORANGE, True)
    label(323, 607, 'Thân  40 × 28 cm', 14, INK, True)
    label(625, 607, f'LiDAR  {sum(v is not None for v in f.rays)}/360', 14, BLUE, True, True)
    label(30, 631, 'Vòng nét đứt  0,35 m  ·  tham chiếu clearance 2D, không bảo đảm an toàn', 14, MUTED)

    label(680, 40, mode, 18, TEAL, True)
    label(1088, 39, 'FINAL48  /  LITE' if mode == REPLAY else mode.split()[-1], 14, MUTED, right=True)
    label(680, 70, f'Seed {s.seed}    ·    epoch {f.epoch}    ·    bước {index}', 15, MUTED)
    box(678, 86, 412, 100, '#edf4fb')
    label(695, 113, 'Thời gian SIM', 15, MUTED)
    label(901, 113, 'Cách đích', 15, MUTED)
    label(695, 158, f'{f.ns/1e9:.2f} s', 30, INK, True)
    label(901, 158, f'{f.distance:.3f} m', 30, INK, True)
    label(680, 216, f.state, 18, TEAL, True)
    label(1088, 216, f'Yaw  {math.degrees(yaw):.1f}°', 15, MUTED, right=True)
    label(680, 250, 'base_link', 14, MUTED)
    for i, name in enumerate(('vx  m/s', 'vy  m/s', 'wz  rad/s')):
        label(880+104*i, 250, name, 14, MUTED, right=True)
    for j, (name, values, color) in enumerate([('FK đo', f.measured, BLUE),
                                               ('Lệnh trước', f.issued, ORANGE)]):
        label(680, 278+j*28, name, 15, color, True)
        for i in range(3):
            label(880+104*i, 278+j*28, '—' if values is None else f'{values[i]:+.5f}',
                  16, color, right=True)
    receipt = 'không có obs' if f.issued_ns is None else f'{f.issued_ns/1e9:.3f} s'
    label(680, 334, 'Lệnh đã phát tại mốc SIM  ·  '+receipt, 14, MUTED)

    history = frames[:index+1]
    start, span = frames[0].ns, max(1, frames[-1].ns-frames[0].ns)
    for j, axis in enumerate(('vx', 'vy', 'wz')):
        y0 = 387+65*j
        limit = max(.001, max((abs(v[j]) for a in frames
                               for v in (a.measured, a.issued) if v), default=0))
        label(680, y0-4, axis, 15, INK, True)
        label(680, y0+15, f'±{limit:.3f}', 12, MUTED)
        pen(LINE)
        line(745, y0, 1088, y0)
        for attr, color in [('measured', BLUE), ('issued', ORANGE)]:
            pen(color, 1.9, attr == 'issued')
            curve = QPolygonF()
            for a in history:
                values = getattr(a, attr)
                if values is None:
                    p.drawPolyline(curve)
                    curve.clear()
                else:
                    ns = a.ns if attr == 'measured' else a.issued_ns
                    curve.append(QPointF(745+343*(ns-start)/span, y0-25*values[j]/limit))
            p.drawPolyline(curve)
    label(745, 565, f'{start/1e9:.2f} s', 13, MUTED)
    label(1088, 565, f'{frames[-1].ns/1e9:.2f} s', 13, MUTED, right=True)
    label(680, 600, 'tailFK   /   CP1792   /   lineage 396272', 16, INK, True)
    label(680, 627, 'SHA256 đã đối chiếu   ·   2204f7b7…   /   83da6c47…', 14, MUTED)
    p.restore()


def image(scene, frames, index, mode=REPLAY, full=False):
    out = QImage(1120, 656, QImage.Format_RGB32)
    p = QPainter(out)
    try:
        draw(p, out.width(), out.height(), scene, frames, index, mode, full)
    finally:
        p.end()
    return out


def video(folder, scene, frames, full):
    import cv2
    import numpy as np
    path = folder/'replay.mp4'
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*'mp4v'), 10, (1120, 656))
    try:
        require(writer.isOpened(), 'Không có encoder mp4v')
        for i in range(len(frames)):
            im = image(scene, frames, i, REPLAY, full)
            buf = im.constBits().asstring(im.sizeInBytes())
            writer.write(cv2.cvtColor(np.frombuffer(buf, 'u1').reshape(656, 1120, 4),
                                      cv2.COLOR_BGRA2BGR))
    finally:
        writer.release()
    check = cv2.VideoCapture(str(path))
    try:
        require(check.isOpened() and check.get(cv2.CAP_PROP_FRAME_COUNT) == len(frames)
                and check.read()[0], 'Không đọc lại được video')
    finally:
        check.release()


def export(folder, scene, frames, index, mode=REPLAY, full=False, movie=False):
    require(not movie or mode == REPLAY, 'Chỉ video phát lại')
    folder.mkdir(parents=True, exist_ok=False)
    identity = asdict(scene)
    if mode != REPLAY:
        identity['epoch'] = frames[0].epoch
        identity.pop('world')
        for key in ('ticks', 'trajectory', 'samples'):
            identity.pop(key)
    meta = dict(mode=mode, scene=identity, frame=index, ns=frames[index].ns,
                source=FINAL if mode == REPLAY else ('BASIC' if mode.endswith('2D') else 'Gazebo LITE'), frozen=FROZEN,
                traces=INDEX if mode == REPLAY else None,
                model='tailFK', pins=(ROOT/'research/model.sha256').read_text().splitlines(),
                pose='world', twist='base_link', period_ns=100000000,
                missing='ô trống', view='8 m' if full else 'cận cảnh')
    (folder/'source.json').write_text(json.dumps(meta, ensure_ascii=False, indent=2)+'\n')
    with (folder/'data.csv').open('x', newline='') as file:
        w = csv.writer(file)
        w.writerow('mode case epoch sim_ns x_m y_m yaw_rad d_m fk_vx fk_vy fk_wz issued_ns cmd_vx cmd_vy cmd_wz state reward'.split())
        for a in frames:
            w.writerow([mode, scene.key, a.epoch, a.ns, *a.pose, a.distance,
                        *(a.measured or ('',)*3), a.issued_ns, *(a.issued or ('',)*3),
                        a.state, a.reward])
    for name, i in [('snapshot', index), ('plots', len(frames)-1)]:
        require(image(scene, frames, i, mode, full).save(str(folder/(name+'.png'))), 'Lỗi PNG')
    if movie:
        video(folder, scene, frames, full)
