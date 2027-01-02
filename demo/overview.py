"""Toàn cảnh và chú thích chỉ dùng cho phiên phát lại ngoại tuyến."""
import math
from PyQt5.QtCore import Qt, QPointF, QRectF
from PyQt5.QtGui import QColor, QFont, QPainter, QPen, QPolygonF

from .world import Camera, beams, solids
from .render import vehicle, INK, MUTED, TEAL, BLUE

PATH = '#008063'
START = '#5037ad'
GOAL = '#bd2349'
GOLD = '#c46519'


def trail(frames, index):
    return [f.pose[:2] for f in frames[:index+1]]


def overview(p, width, height, scene, frames, index, follow, outline, tilted):
    p.save()
    p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
    p.fillRect(0, 0, width, height, QColor('#eef3f8'))
    scale = min(width/1120, height/656)
    p.translate((width-scale*1120)/2, (height-scale*656)/2)
    p.scale(scale, scale)
    f = frames[index]
    boxes = solids(scene)
    xy = Camera(boxes, tilted, f.pose[:2] if follow else None)
    unit = xy.unit

    def pen(color, w=1):
        p.setPen(QPen(QColor(color), w, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(Qt.NoBrush)

    def rect(x, y, w, h, color, radius=10):
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(color))
        p.drawRoundedRect(QRectF(x, y, w, h), radius, radius)

    def label(x, y, value, size=16, color=INK, bold=False):
        font = QFont('DejaVu Sans')
        font.setPixelSize(size)
        font.setBold(bold)
        p.setFont(font)
        pen(color)
        p.drawText(QPointF(x, y), value)

    def polygon(points, color, edge=None):
        if edge:
            pen(edge, .85)
        else:
            p.setPen(Qt.NoPen)
        p.setBrush(QColor(color))
        p.drawPolygon(QPolygonF(points))

    def corners(bounds, z):
        l, r, d, t, _ = bounds
        return [xy(x, y, z) for x, y in ((l, d), (r, d), (r, t), (l, t))]

    def block(name):
        b = boxes[name]
        obstacle = name == 'obstacle'
        edge = '#913d0d' if obstacle else '#253c52'
        base, top = corners(b, 0), corners(b, b[4])
        if tilted:
            for i, color in enumerate(('#d97724', '#a94c10') if obstacle
                                      else ('#698399', '#47627a')):
                polygon([base[i], base[i+1], top[i+1], top[i]], color, edge)
        polygon(top, '#ffb248' if obstacle else '#314c64', edge)

    rect(8, 8, 730, 640, '#fcfdff', 18)
    p.save()
    p.setClipRect(QRectF(12, 12, 722, 632))
    polygon(corners((-4, 4, -4, 4, 0), 0), '#f5f9fc')
    for i in range(-8, 9):
        pen('#c9d7e2' if i % 2 == 0 else '#e1eaf1', 1 if i % 2 == 0 else .7)
        p.drawLine(xy(i/2, -4), xy(i/2, 4))
        p.drawLine(xy(-4, i/2), xy(4, i/2))
    block('X-1')
    block('Y1')

    origin, ends, valid, fill = beams(f, boxes)
    source = xy(*origin)
    hits = [xy(*point) if ok else None for point, ok in zip(ends, valid)]
    # Vẽ mỗi dải liên tục bằng một đường bao. Không tạo hàng trăm
    # cạnh trùng tại tâm khi Qt khử răng cưa trên ảnh lớn.
    fan = []
    for i, join in enumerate(fill):
        if join:
            if not fan:
                fan = [source, hits[i]]
            fan.append(hits[(i+1) % 360])
        if fan and (not join or i == 359):
            polygon(fan, '#272491ef')
            fan = []
    for i, point in enumerate(hits):
        if point is not None:
            pen('#582277d2' if i % 5 == 0 else '#212277d2', .95 if i % 5 == 0 else .65)
            p.drawLine(source, point)

    # Mặt gần trong suốt để không che điểm đo trên mặt trong của tường.
    p.setOpacity(.80 if tilted else 1.)
    block('Y-1')
    block('X1')
    p.setOpacity(1.)
    pen('#0965b1', 2.1)
    p.drawPoints(QPolygonF([pt for pt in hits if pt is not None]))
    if scene.box:
        block('obstacle')
    history = QPolygonF([xy(*v) for v in trail(frames, index)])
    for color, thick in [('white', 8), (PATH, 4.8)]:
        pen(color, thick)
        p.drawPolyline(history)

    start, goal = xy(*scene.start[:2]), xy(*scene.goal)
    pen('white', 3)
    p.setBrush(QColor(START))
    p.drawEllipse(start, 7, 7)
    pen(GOAL, 2)
    p.drawPolygon(QPolygonF([xy(scene.goal[0]+.05*math.cos(i*math.pi/32),
                               scene.goal[1]+.05*math.sin(i*math.pi/32)) for i in range(64)]))

    if tilted:
        from .mesh import SIDE, model
        im = model(f, xy)

    def robot(center, ratio):
        if tilted:
            side = SIDE*ratio
            p.drawImage(QRectF(center.x()-side/2, center.y()-side/2, side, side), im)
        else:
            vehicle(p, center, ratio, f.pose[2])

    center = xy(*f.xyz_q[:3])
    if outline:
        x, y, a = f.pose
        c, s = math.cos(a), math.sin(a)
        p.setPen(QPen(QColor(TEAL), 1.5, Qt.DashLine))
        p.setBrush(Qt.NoBrush)
        p.drawPolygon(QPolygonF([xy(x+c*u-s*v, y+s*u+c*v) for u, v in
                                 ((-.2, -.14), (.2, -.14), (.2, .14), (-.2, .14))]))
    robot(center, unit)
    pen('white', 2)
    p.setBrush(QColor(BLUE))
    p.drawEllipse(source, 2.8, 2.8)

    # Chú thích lệch sang hai bên để vẫn thấy CAD khi xe ở đầu hoặc cuối.
    outward = 1 if goal.x() >= start.x() else -1
    for pt, text, color, sign, w in [(start, 'Xuất phát', START, -outward, 102),
                                      (goal, 'Đích', GOAL, outward, 62)]:
        if not QRectF(15, 15, 716, 626).contains(pt):
            continue
        if follow:
            dy = 122 if pt.y() < 470 else -122
        else:
            dy = 38 if pt.y() >= 328 else -38
        ex = min(728-w/2, max(20+w/2, pt.x()+sign*(w/2+18)))
        ey = pt.y()+dy
        for col, weight in [('white', 4), (color, 2)]:
            pen(col, weight)
            p.drawLine(pt, QPointF(ex, ey))
        rect(ex-w/2, ey-14, w, 28, color, 7)
        label(ex-w/2+9, ey+5, text, 15, 'white', True)
        pen(color, 2)
        p.setBrush(QColor('white'))
        p.drawEllipse(pt, 3, 3)
    p.restore()
    length = .2 if follow else 1
    p.save()
    if not tilted and not follow:
        p.translate(10, 647)
        p.rotate(-90)
        p.translate(-16, -590)
    rect(18, 590, 119, 49, '#f5ffffff')
    pen(INK, 2)
    p.drawLine(QPointF(30, 627), QPointF(30+unit*length, 627))
    for dx in (0, unit*length):
        p.drawLine(QPointF(30+dx, 622), QPointF(30+dx, 631))
    label(30, 615, f'{length:g} m', 15, INK, True)

    p.restore()
    rect(750, 8, 362, 640, 'white', 18)
    rect(750, 8, 362, 108, INK, 16)
    label(772, 36, 'GAZEBO FINAL48 REPLAY' if tilted else 'FINAL48   /   PHÁT LẠI', 16, '#8fdfec', True)
    label(772, 70, 'Dựng lại 3D' if tilted else 'Bản đồ 2D', 26, 'white', True)
    label(1009, 70, scene.key, 22, '#ffcf7b', True)
    label(772, 98, ('Bám xe' if follow else 'Toàn cảnh')+'   ·   8 × 8 m   ·   lưới 0,5 m', 15, 'white')
    elapsed, duration = (f.ns-frames[0].ns)/1e9, (frames[-1].ns-frames[0].ns)/1e9
    label(773, 147, 'Cách đích', 16, MUTED)
    label(944, 147, 'Đã phát', 16, MUTED)
    label(771, 182, f'{f.distance:.3f} m', 26, INK, True)
    label(942, 181, f'{elapsed:.1f} s', 24, INK, True)
    rect(773, 196, 314, 7, '#dce6ee', 3)
    if elapsed:
        rect(773, 196, 314*elapsed/duration, 7, TEAL, 3)
    status = {'Đạt T5 · giữ 3 s': 'Đã đến đích · giữ 3 s', 'Giữ sau T5': 'Đang giữ tại đích'}
    label(773, 232, status.get(f.state, f.state), 18, TEAL, True)
    label(1009, 232, f'{duration:.1f} s', 15, MUTED)
    label(773, 258, 'Không va chạm' if f.hit is False else 'Va chạm · chờ kết quả cuối', 15, MUTED)
    rect(768, 276, 325, 131, '#edf4fa', 12)
    robot(QPointF(848, 345), 310)
    label(931, 316, 'Robot CAD', 18, INK, True)
    label(931, 342, 'Phóng to', 16, MUTED)
    label(931, 367, 'Cùng hướng xe', 15, MUTED)
    label(773, 440, 'Đường đã đi', 17, PATH, True)
    label(952, 440, 'Đích · r = 5 cm', 16, GOAL, True)
    label(773, 473, f'LiDAR   {valid.sum()}/360 tia hiển thị', 17, BLUE, True)
    missing = f.rays.count(None)
    note = ('Vùng trắng · không có tia quan sát' if not missing else
            f'Không hồi đáp {f.no_return}   ·   lỗi / thiếu {missing-f.no_return}')
    label(773, 497, note, 15, MUTED)
    if scene.box:
        l, r, d, t, h = boxes['obstacle']
        label(773, 532, 'Vật cản', 17, GOLD, True)
        label(773, 556, f'{r-l:.3f} × {t-d:.3f} m   ·   cao {h:g} m', 16)
    else:
        label(773, 538, 'Không có vật cản bên trong', 16, INK, True)
    label(773, 588, 'Biên va chạm 40 × 28 cm' if outline else 'Tường bao cao 1 m', 15, MUTED)
    label(773, 623, f'SIM  {f.ns/1e9:.1f} s   /   mẫu {index+1} trên {len(frames)}', 16, INK, True)
    p.restore()
