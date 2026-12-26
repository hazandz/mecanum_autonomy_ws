"""Đối chiếu bit độc lập với phép ép kiểu ở bộ sinh C++."""
from collections import Counter
import math
from wire import value, require, FIELDS


def rne(u):
    sign = (u >> 63) << 31
    e, m = divmod(u & ((1<<63)-1), 1<<52)
    if e == 2047:
        # Chính sách so payload của lệnh x86 ở bản cài, quiet NaN.
        return sign | 0x7f800000 | ((0x400000 | (m >> 29)) if m else 0)
    if not e:
        return sign
    power = e - 1023
    if power > 127:
        return sign | 0x7f800000
    shift = 29 + max(0,-126-power)
    q, rem = divmod((1<<52) + m, 1<<shift)
    half = 1<<(shift-1)
    q += int(rem > half or (rem == half and q & 1))
    return sign | ((max(0,power+126)<<23) + q)


def quality(x,lo,hi):
    if math.isnan(x) or x <= 0:
        return 'invalid'
    if x < lo:
        return 'invalid_near'
    return 'no_return' if x > hi else 'valid'


def delta(g,r):
    expected = rne(g)
    x,y = value(g,64),value(expected,32)
    def order(z):
        return 0xffffffff-z if z>>31 else z+0x80000000
    ulp = None if math.isnan(y) or math.isnan(value(r,32)) else abs(order(expected)-order(r))
    q = (y-x).hex() if math.isfinite(x) and math.isfinite(y) else None
    return [g,r,expected,ulp,q]


def geometry(scan):
    a,b,s,lo,hi = (value(scan['fields'][k],scan['width']) for k in FIELDS)
    last = a + 499*s
    require(all(math.isfinite(x) for x in (last,last-b,499*s-math.tau)), "geometry/overflow")
    # Chỉ nhận diện các giả thuyết của fixture bằng bit, không đặt dung sai vận hành.
    def eq(x,y):
        if scan['width']==64:
            return x==y
        import struct
        return x==value(rne(int.from_bytes(struct.pack('>d',y),'big')),32)
    intervals = next((n for n in (499,500) if eq(abs(s),math.tau/n)),None)
    phase = ('edge' if eq(a,-math.pi) else
             'half' if intervals and eq(a,-math.pi+math.pi/intervals) else 'other')
    return dict(intervals=intervals,phase=phase,first=a,last=last,end_error=last-b,
                turn_error=499*s-math.tau,direction='CCW' if s>0 else 'CW' if s<0 else 'zero',
                repeated_endpoint=intervals==499,
                fixture_hypothesis=bool(intervals and s>0 and phase in ('edge','half') and
                             eq(b,math.pi) and eq(lo,.1) and hi==8 and
                             (phase!='half' or intervals==500)))


def compare(g,r,*,anchor=False):
    require((g['source'],r['source'])==('G','R') and g['stamp']==r['stamp'], 'pair')
    geom = [geometry(x) for x in (g,r)]
    errors, metadata = [], {}
    for k in FIELDS:
        row = metadata[k] = delta(g['fields'][k],r['fields'][k])
        if row[1]!=row[2]:
            errors.append(k)
    for k in ('time_increment','scan_time'):
        if r['extra'][k]!=0:
            errors.append(k)
    counts = [Counter(),Counter()]
    rows, changed = [], []
    for i in range(0 if anchor else 500):
        a,b = [delta(g[k][i],r[k][i]) for k in ('ranges','intensities')]
        classes = []
        for j,z in enumerate((g,r)):
            w = z['width']
            q = quality(value(a[j],w),*(value(z['fields'][k],w) for k in FIELDS[3:]))
            counts[j][q] += 1
            classes.append(q)
        if classes[0]!=classes[1]:
            changed.append(i)
        for k,row in zip(('ranges','intensities'),(a,b)):
            if row[1]!=row[2]:
                errors.append([k,i])
        rows.append([i,a,b,classes])
    return dict(stamp=g['stamp'], G=g['sha256'], R=r['sha256'], geometry=geom, profile=all(x['fixture_hypothesis'] for x in geom),
                preserved=not errors, mapping_errors=errors,metadata=metadata,
                quality=counts, quality_changed=changed, rays=rows)
