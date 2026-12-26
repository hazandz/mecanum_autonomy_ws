from pathlib import Path
d=Path(__file__).parent
dest=d/'round1'
dest.mkdir()
for p in (d/'before').iterdir():
    s=p.read_text()
    if p.name=='geometry.py':
        s=s.replace('from math import isfinite','from functools import lru_cache\nfrom math import degrees, isfinite, radians')
        s=s[:s.index('        # Giao hai dải')] + '''        # Hướng lấy từ chỉ số lưới và yaw ban đầu. Mảng angle đã bị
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


''' + s[s.index('def segment'):]
    if p.name=='metrics.py':
        s=s.replace('crossing = boundary = advanced','crossing = advanced').replace('        crossed = continuous = False\n','')
        s=s[:s.index('                yc =')] + '''            if crossing:
                returned |= x<=rear
                # Chỉ tick đầu toàn thân đã qua mới là mốc tính cả hai đại lượng.
                if advanced is None and progress(crossing,x,y,d):
                    advanced = t
''' + s[s.index('                if advanced is not None'):]
        s=s[:s.index('        if crossed !=')] + s[s.index('        clean ='):]
    if p.name=='oracle.py':
        s=s[:s.index('def laser')] + (d/'reference.py').read_text() + '\n\n' + s[s.index('def boxdist'):]
    with (dest/p.name).open('x') as f:f.write(s)
with (dest/'test_extra.py').open('xb') as f:f.write((d/'extra.py').read_bytes())
