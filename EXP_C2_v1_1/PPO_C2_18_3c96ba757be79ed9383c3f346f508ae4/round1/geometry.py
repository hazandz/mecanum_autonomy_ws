"""Hình học kín của EXP_C2. Đơn vị m, tham số đoạn từ 0 đến 1."""
from dataclasses import dataclass
from decimal import Decimal as D, localcontext
from math import isfinite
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
        # Giao hai dải. Hướng song song chỉ hợp lệ khi gốc nằm trong dải.
        near = np.full_like(angle, -np.inf)
        far = np.full_like(angle, np.inf)
        for (lo, hi), z, v in zip(self.axes, p, (np.cos(angle), np.sin(angle))):
            parallel = np.abs(v) < 8*np.finfo(float).eps
            den = np.where(parallel, 1., v)
            a, b = (lo-z)/den, (hi-z)/den
            near = np.maximum(near, np.where(parallel, -np.inf, np.minimum(a, b)))
            far = np.minimum(far, np.where(parallel, np.inf, np.maximum(a, b)))
            if not lo <= z <= hi:
                far[parallel] = -np.inf
        # Dùng dải vài ulp chỉ để chọn tia tính lại. Không nới hộp.
        ok = (near > 0) & (near <= far)
        ambiguous = (near > 0) & (np.abs(near-far) <= 32*np.spacing(np.maximum(1., np.abs(near))))
        for idx in np.flatnonzero(ambiguous):
            ok[idx] = self._corner(p, int(idx)-180, angle[idx])
        return np.where(ok, near, np.inf)

    def _corner(self, p, deg, theta):
        # Dùng tích chéo theo chiều tiến của từng trục. Ở hướng chéo
        # đúng 45° hai độ lớn bằng nhau, bất kể sai số sin/cos float64.
        import math
        with localcontext(prec=160):
            vx, vy = math.cos(theta), math.sin(theta)
            dx, dy = map(abs, xy((vx,vy)))
            yaw_deg = round(math.degrees(p[2]))
            if p[2] == math.radians(yaw_deg) and (yaw_deg+deg)%90 == 45:
                dx = dy = ONE
            spans = []
            for z, v, sides in zip(xy(p), (vx,vy), self.axes):
                lo, hi = xy(sides)
                spans.append((lo-z, hi-z) if v>0 else (z-hi, z-lo))
            (a,b),(c,d) = spans
            return a*dy <= d*dx and c*dx <= b*dy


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

