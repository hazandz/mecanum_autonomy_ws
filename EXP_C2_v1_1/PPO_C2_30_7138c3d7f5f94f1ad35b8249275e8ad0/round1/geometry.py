"""Hình học kín của EXP_C2. Đơn vị m, tham số đoạn từ 0 đến 1."""
from dataclasses import dataclass
from decimal import Decimal as D, localcontext
from functools import lru_cache
from math import degrees, isfinite, radians
import numpy as np

R = D(".23")
B = D("3.77")
ZERO = D(0)
ONE = D(1)


def xy(p):
    return tuple(D(str(x)) for x in p[:2])


@dataclass(frozen=True)
class Box:
    xmin: float
    xmax: float
    ymin: float
    ymax: float

    def __post_init__(self):
        for lo, hi in self.axes:
            if not all(type(z) in (int, float) and isfinite(z) for z in (lo, hi)):
                raise ValueError("tọa độ hộp")
            if not -4 <= lo < hi <= 4:
                raise ValueError("biên hộp")

    @property
    def axes(self):
        return ((self.xmin, self.xmax), (self.ymin, self.ymax))

    def returns(self, p, angle):
        # Hướng lấy từ chỉ số lưới và yaw ban đầu. Mảng angle đã bị
        # làm tròn khi cộng nên không thể dùng để quyết định trúng/hụt.
        assert angle.shape == (360,)
        out = np.full(360, np.inf)
        with localcontext(prec=400):
            axes = []
            for (lo, hi), z in zip(self.axes, p):
                origin = D.from_float(float(z))
                axes.append((D.from_float(float(lo))-origin, D.from_float(float(hi))-origin))
            for i, direction in enumerate(_directions(float(p[2]))):
                # Giao hai dải kín. So phân số bằng nhân chéo trước khi
                # chia để không làm tròn độ dài tại hai đầu khoảng giao.
                a, b = ZERO, ONE
                c, d = ONE, ZERO
                for (lo, hi), v in zip(axes, direction):
                    if not v:
                        if not lo <= 0 <= hi:
                            break
                        continue
                    if v < 0:
                        lo, hi, v = -hi, -lo, -v
                    if lo*b > a*v:
                        a, b = lo, v
                    if hi*d < c*v:
                        c, d = hi, v
                    if a*d > c*b:
                        break
                else:
                    if a > 0:
                        out[i] = float(a/b)
        return out


@lru_cache(maxsize=1)
def _pi():
    # Trung bình cộng và trung bình nhân Gauss–Legendre.
    a, b, t, weight = ONE, ONE/D(2).sqrt(), D('.25'), ONE
    for _ in range(10):
        mid = (a+b)/2
        t -= weight*(mid-a)**2
        a, b, weight = mid, (a*b).sqrt(), weight*2
    return (a+b)**2/(4*t)


def _series(x):
    """cos, sin trên khoảng đã rút gọn, không cộng góc bằng float."""
    u, v, step = ONE, x, -x*x
    c, s = u, v
    n = 2
    while True:
        u = u*step/(n*(n-1))
        v = v*step/(n*(n+1))
        if c+u == c and s+v == s:
            return c, s
        c, s, n = c+u, s+v, n+2


@lru_cache(maxsize=360)
def _grid(k):
    q, r = divmod(k, 90)
    if r == 45:
        c = s = ONE/D(2).sqrt()
    else:
        c, s = _series(_pi()*r/180)
    return ((c,s),(-s,c),(-c,-s),(s,-c))[q]


@lru_cache(maxsize=8)
def _directions(yaw):
    n = round(degrees(yaw))
    if yaw == radians(n):
        return tuple(_grid((n+k)%360) for k in range(-180,180))
    # Giữ cả độ lệch nhỏ hơn một ulp của góc tia, kể cả ở ±45°.
    angle = D.from_float(yaw) % (2*_pi())
    a, b = _series(angle)
    return tuple((a*c-b*s, b*c+a*s) for c,s in
                 (_grid(k%360) for k in range(-180,180)))


def segment(start, end, box=None):
    """Trả về lần chạm đầu (None nếu không chạm), min hở trên cả đoạn dự định."""
    with localcontext(prec=160):
        p, q = xy(start), xy(end)
        delta = tuple(y-x for x, y in zip(p, q))
        first = []
        gap = B-max(map(abs, p+q))
        for x, y, v in zip(p, q, delta):
            if abs(x) >= B:
                first.append(ZERO)
            elif abs(y) >= B:
                first.append((B.copy_sign(y)-x)/v)
        if box is None:
            return min(first, default=None), gap

        # Chia ở các mặt hộp. Trên mỗi khoảng, vector tới điểm gần nhất
        # là hàm bậc nhất, gồm 0, 1 hoặc 2 thành phần khác 0.
        axes = [xy(pair) for pair in box.axes]
        cuts = {ZERO, ONE}
        for x, v, sides in zip(p, delta, axes):
            if v:
                cuts.update(t for edge in sides if 0 < (t := (edge-x)/v) < 1)
        cuts = sorted(cuts)
        for left, right in zip(cuts, cuts[1:]):
            u, w = [], []
            for x, v, (lo, hi) in zip(p, delta, axes):
                z = x+v*(left+right)/2
                if lo <= z <= hi:
                    u.append(ZERO)
                    w.append(ZERO)
                else:
                    u.append(x-(lo if z < lo else hi))
                    w.append(v)
            a = w[0]**2+w[1]**2
            b = u[0]*w[0]+u[1]*w[1]
            def squared(t):
                return (u[0]+t*w[0])**2+(u[1]+t*w[1])**2
            closest = min(right, max(left, -b/a)) if a else left
            gap = min(gap, squared(closest).sqrt()-R)
            if squared(left) <= R*R:
                first.append(left)
            elif a and b+a*left < 0:
                disc = a*R*R-(u[0]*w[1]-u[1]*w[0])**2
                if disc >= 0:
                    root = (-b-disc.sqrt())/a
                    if left <= root <= right:
                        first.append(root)
                    elif squared(right) <= R*R:
                        first.append(right)
        return min(first, default=None), gap


def validate(p, goal, box):
    if len(p) != 3 or len(goal) != 2 or not all(map(isfinite, (*p, *goal))):
        raise ValueError("pose hoặc đích")
    if box is not None and not isinstance(box, Box):
        raise ValueError("cần đúng một hộp")
    for pos in (p, goal):
        if segment(pos, pos, box)[0] is not None:
            raise ValueError("thân đĩa không hợp lệ")
    if box is None or segment(p, goal, box)[0] is None:
        return
    # Chứng chỉ đủ cho bộ cảnh, không đưa đường này vào step hay obs.
    for i, (lo, hi) in enumerate(box.axes):
        for edge, sign in ((lo, -1), (hi, 1)):
            if 4-sign*edge <= .46:
                continue
            a, b = list(p[:2]), list(goal)
            a[i] = b[i] = (edge+sign*4)/2
            if all(segment(x, y, box)[0] is None for x, y in ((p,a),(a,b),(b,goal))):
                return
    raise ValueError("không xác nhận được lối vòng")

