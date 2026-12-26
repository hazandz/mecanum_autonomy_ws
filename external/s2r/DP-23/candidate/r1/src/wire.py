"""Hồ sơ dây hẹp B2. Giữ số thực dưới dạng phần nguyên không dấu chứa toàn bộ bit."""
import math
import struct
from hashlib import sha256

LIMIT = 65536
MAX_NS = (1 << 63) - 1
FIELDS = ('angle_min', 'angle_max', 'angle_step', 'range_min', 'range_max')
FRAME = 'lidar_frame'
ROUTES = {'G': ('/b2/scan', 'gz.msgs.LaserScan', 'gz-msgs10.3.2'),
          'R': ('/scan', 'sensor_msgs/msg/LaserScan', 'sensor_msgs-5.3.8/XCDR1')}


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def ns(sec, nano):
    require(0 <= sec < 2**31 and 0 <= nano < 10**9, 'stamp/domain')
    return sec * 10**9 + nano


def value(bits, width):
    return struct.unpack('>d' if width == 64 else '>f', bits.to_bytes(width//8, 'big'))[0]


class Reader:
    def __init__(self, raw, endian='little'):
        self.raw, self.pos, self.endian = raw, 0, endian

    def take(self, n):
        require(0 <= n <= len(self.raw)-self.pos, 'truncated')
        self.pos += n
        return self.raw[self.pos-n:self.pos]

    def uint(self, n=4):
        return int.from_bytes(self.take(n), self.endian)

    def var(self):
        x = 0
        for shift in range(0, 64, 7):
            b = self.uint(1)
            x |= (b & 127) << shift
            if b < 128:
                require((not shift or b) and x < 2**64, 'varint')
                return x
        raise ValueError('varint')


# Kiểu con theo tệp .proto cục bộ. Không hợp nhất trường đơn bị lặp.
SCHEMA = {
    'scan': ['header','s','pose','d','d','d','d','d','u','d','d','d','u','*d','*d'],
    'header': ['time','*map'], 'time': ['i64','i32'], 'map': ['s','*s'],
    'pose': ['header','s','u','vec','quat'], 'vec': ['header','d','d','d'],
    'quat': ['header','d','d','d','d']
}


def protobuf(raw, kind='scan'):
    out, r = {}, Reader(raw)
    while r.pos < len(raw):
        k, wire = divmod(r.var(), 8)
        require(1 <= k <= len(SCHEMA[kind]), 'protobuf/field')
        typ = SCHEMA[kind][k-1]
        many = typ.startswith('*')
        require(many or k not in out, 'protobuf/duplicate')
        typ = typ.lstrip('*')
        if typ == 'd' and many and wire == 2:
            size = r.var()
            require(size % 8 == 0 and len(out.get(k, []))+size//8 <= 500, 'packed')
            chunk = r.take(size)
            out.setdefault(k, []).extend(x for x, in struct.iter_unpack('<Q', chunk))
            continue
        if typ == 'd':
            require(wire == 1, 'double')
            x = r.uint(8)
            if kind != 'scan':
                require(math.isfinite(value(x, 64)), 'pose')
        elif typ in ('u','i32','i64'):
            require(wire == 0, 'integer')
            x = r.var()
            require(x < {'u':2**32,'i32':2**31,'i64':2**63}[typ], 'domain')
        else:
            require(wire == 2, 'message')
            data = r.take(r.var())
            if typ == 's':
                require(len(data) <= 1024 and b'\0' not in data, 'string')
                x = data.decode('utf8')
            else:
                x = protobuf(data, typ)
        if many:
            group = out.setdefault(k, [])
            require(len(group) < (500 if typ == 'd' else 64), 'sequence')
            group.append(x)
        else:
            out[k] = x
    if kind == 'time':
        ns(out.get(1, 0), out.get(2, 0))
    if kind == 'header':
        for m in out.get(2, []):
            require(m.get(1) and m.get(2), 'header/data')
    return out


def gz(raw):
    p = protobuf(raw)
    require(1 in p and 1 in p[1], 'header/stamp')
    t = p[1][1]
    require(p.get(9) == 500 and p.get(13) == 1, 'count/layers')
    require(len(p.get(14, [])) == len(p.get(15, [])) == 500, 'ranges/intensities')
    require(all(k in p for k in range(4,9)), 'geometry')
    require(sum(m[1]=='frame_id' for m in p[1].get(2, []))<=1, 'duplicate frame')
    for m in p[1].get(2, []):
        if m[1] == 'frame_id':
            require(m[2] == [FRAME], 'header/frame')
    vertical = [p.get(k,0) for k in (10,11,12)]
    require(all(value(x,64) == 0 for x in vertical), 'vertical')
    return dict(stamp=ns(t.get(1,0),t.get(2,0)), frame=p.get(2), count=p[9],
                fields=dict(zip(FIELDS,[p[k] for k in range(4,9)])),
                ranges=p[14], intensities=p[15], extra=dict(header=p[1],
                world_pose=p.get(3), vertical=vertical, layers=p[13], present=sorted(p)))


def ros(raw):
    require(raw[:4] in (b'\0\1\0\0', b'\0\0\0\0'), 'encapsulation')
    r = Reader(raw[4:], 'little' if raw[1] else 'big')
    stamp = ns(r.uint(),r.uint())
    n = r.uint()
    require(n == len(FRAME)+1, 'frame length')
    frame = r.take(n)
    require(frame[-1] == 0, 'terminator')
    pad = r.take(-r.pos % 4)
    a,b,c,dt,total,lo,hi = [r.uint() for _ in range(7)]
    require(math.isfinite(value(dt,32)) and math.isfinite(value(total,32)),'timing')
    def array():
        require(r.uint() == 500, 'length')
        return [r.uint() for _ in range(500)]
    ranges, intensities = array(), array()
    require(r.pos == len(r.raw), 'trailing')
    return dict(stamp=stamp, frame=frame[:-1].decode('utf8'), count=len(ranges),
                fields=dict(zip(FIELDS,[a,b,c,lo,hi])), ranges=ranges, intensities=intensities,
                extra=dict(time_increment=dt,scan_time=total,endian=r.endian,padding=pad.hex()))


def decode(side, raw):
    require(side in ROUTES and type(raw) is bytes and 0 < len(raw) <= LIMIT, 'payload')
    scan = (gz if side == 'G' else ros)(raw)
    require(scan['frame'] == FRAME, 'frame')
    width = 64 if side == 'G' else 32
    require(all(math.isfinite(value(x,width)) for x in scan['fields'].values()), 'nonfinite')
    return dict(scan, source=side, width=width, sha256=sha256(raw).hexdigest())
