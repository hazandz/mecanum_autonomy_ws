"""Toàn cảnh và chú thích từ các mẫu hiển thị."""
import math
from PyQt5.QtCore import Qt, QPointF, QRectF
from PyQt5.QtGui import QColor, QFont, QPainter, QPen, QPolygonF, QTransform

from .world import Camera, beams, solids
from .render import vehicle, TEAL, BLUE

PATH = '#008063'
START = '#5037ad'
GOAL = '#bd2349'
GOLD = '#c47a24'
INK = '#30363b'


def trail(frames, index):
    return [f.pose[:2] for f in frames[:index+1]]


def collision_text(hit):
    return {None: 'Chưa có kết quả va chạm', True: 'Có va chạm', False: 'Không va chạm'}[hit]


def timing(frames, index):
    f = frames[index]
    elapsed = (f.ns-frames[0].ns)/1e9
    duration = (frames[-1].ns-frames[0].ns)/1e9
    return f'{elapsed:.1f} / {duration:.1f} s     Cách đích {f.distance:.3f} m'


def viewport(width, height, exported):
    # Camera giữ hệ tọa độ của R4. Chỉ đổi tỷ lệ đồng nhất và vị trí trên cửa sổ.
    ui = min(width/900, height/500, 2 if exported else 1)
    top = 36*ui if exported else 0
    bottom = height-34*ui
    scale = min(width/712, (bottom-top)/626)
    transform = QTransform().translate(width/2, (top+bottom)/2).scale(scale, scale)
    return transform.translate(-373, -328), ui, top, bottom


def overview(p, width, height, scene, frames, index, follow, outline, tilted, exported, live=False):
    p.save()
    p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
    p.fillRect(QRectF(0, 0, width, height), QColor('#f9fafb'))
    transform, ui, top, bottom = viewport(width, height, exported)
    p.save()
    p.setClipRect(QRectF(0, top, width, bottom-top))
    p.setWorldTransform(transform, True)
    f = frames[index]
    boxes = solids(scene)
    xy = Camera(boxes, tilted, f.pose[:2] if follow else None)
    unit = xy.unit

    def pen(color, w=1):
        p.setPen(QPen(QColor(color), w, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(Qt.NoBrush)

    def label(x, y, value, size=16, color=INK, bold=False):
        font = QFont()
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
        edge = '#82430f' if obstacle else '#333c44'
        base, top = corners(b, 0), corners(b, b[4])
        if tilted:
            for i, color in enumerate(('#cc812e', '#9f5816') if obstacle
                                      else ('#88939b', '#697680')):
                polygon([base[i], base[i+1], top[i+1], top[i]], color, edge)
        polygon(top, '#efaa51' if obstacle else '#46525c', edge)

    polygon(corners((-4, 4, -4, 4, 0), 0), '#ffffff')
    for i in range(-8, 9):
        pen('#c3cad0' if i % 2 == 0 else '#e5e9ec', 1 if i % 2 == 0 else .7)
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
            polygon(fan, '#1c328ac8')
            fan = []
    for i, point in enumerate(hits):
        if point is not None:
            pen('#573976a8' if i % 5 == 0 else '#213976a8', .95 if i % 5 == 0 else .65)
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
    pen(GOAL, 2.5)
    p.drawPolygon(QPolygonF([xy(scene.goal[0]+.05*math.cos(i*math.pi/32),
                               scene.goal[1]+.05*math.sin(i*math.pi/32)) for i in range(64)]))

    # Nhãn có đường dẫn tới đúng tọa độ. Khi trùng xe, giữ CAD ở phía trước.
    outward = 1 if goal.x() >= start.x() else -1
    visible = transform.inverted()[0].mapRect(QRectF(0, top, width, bottom-top))
    for pt, text, color, sign in [(start, 'Xuất phát', START, -outward),
                                  (goal, 'Đích', GOAL, outward)]:
        if not visible.contains(pt):
            continue
        font = QFont()
        font.setPixelSize(16)
        font.setBold(True)
        p.setFont(font)
        w = p.fontMetrics().horizontalAdvance(text)+14
        dy = 126 if follow else 43
        if pt.y() > visible.bottom()-dy-20 or (not follow and pt.y() < 328):
            dy = -dy
        ex = min(visible.right()-w/2-5, max(visible.left()+w/2+5, pt.x()+sign*(w/2+16)))
        ey = pt.y()+dy
        box = QRectF(ex-w/2, ey-14, w, 28)
        for col, weight in [('white', 4), (color, 1.8)]:
            pen(col, weight)
            p.drawLine(pt, QPointF(ex, ey))
        p.fillRect(box, QColor('#f5ffffff'))
        pen(color)
        p.drawText(box, Qt.AlignCenter, text)

    center = xy(*f.xyz_q[:3])
    if outline:
        x, y, a = f.pose
        c, s = math.cos(a), math.sin(a)
        p.setPen(QPen(QColor(TEAL), 1.5, Qt.DashLine))
        p.setBrush(Qt.NoBrush)
        p.drawPolygon(QPolygonF([xy(x+c*u-s*v, y+s*u+c*v) for u, v in
                                 ((-.2, -.14), (.2, -.14), (.2, .14), (-.2, .14))]))
    if tilted:
        from .mesh import SIDE, model
        side = SIDE*unit
        p.drawImage(QRectF(center.x()-side/2, center.y()-side/2, side, side), model(f, xy))
    else:
        vehicle(p, center, unit, f.pose[2])
    pen('white', 2)
    p.setBrush(QColor(BLUE))
    p.drawEllipse(source, 2.8, 2.8)

    p.restore()

    # Chú giải và trạng thái nằm ngoài mặt sàn, dùng chung cho Qt và ảnh xuất.
    p.scale(ui, ui)
    right = width/ui
    y = bottom/ui
    p.fillRect(QRectF(0, y, right, 34), QColor('white'))
    if exported:
        p.fillRect(QRectF(0, 0, right, 36), QColor('white'))
        view = '3D dựng lại' if tilted else '2D'
        caption = 'DEMO_NEW' if live else 'Phát lại FINAL48'
        label(14, 23, f'{caption}   ·   PPO tailFK   ·   {scene.key}   ·   {view}', 15)
        clock = timing(frames, index)
        label(right-14-p.fontMetrics().horizontalAdvance(clock), 23, clock, 15)
    pen('#cdd1d5')
    for line in (top/ui, y, y+33):
        p.drawLine(QPointF(0, line), QPointF(right, line))
    x = 14
    for text, color in [('Đường đi', PATH), ('Vật cản', GOLD), (f'LiDAR {valid.sum()}/360', '#0965b1')]:
        if text == 'Vật cản' and not scene.box:
            continue
        pen(color, 4)
        p.drawLine(QPointF(x, y+17), QPointF(x+15, y+17))
        label(x+23, y+22, text, 14)
        x += p.fontMetrics().horizontalAdvance(text)+44
    length = .2 if follow else 1
    end = x + length*unit*transform.m11()/ui
    pen(INK, 1.6)
    p.drawLine(QPointF(x, y+17), QPointF(end, y+17))
    for tick in (x, end):
        p.drawLine(QPointF(tick, y+12), QPointF(tick, y+22))
    label(end+9, y+22, '0,2 m' if follow else '1 m', 14)
    state = f'{f.state}    ·    {collision_text(f.hit)}'
    label(right-14-p.fontMetrics().horizontalAdvance(state), y+22, state, 14)
    p.restore()
