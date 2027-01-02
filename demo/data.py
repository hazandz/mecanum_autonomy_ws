"""Bản ghi FINAL48 chỉ đọc. Không nhập engine, actor, ROS hoặc Gazebo."""
import csv
from dataclasses import dataclass
import hashlib
import json
import math
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]
LITE = ROOT / 'research/gazebo_lite'
PPO = ROOT / 'research/ppo2d'
FINAL = 'b2edc5a85bd275c9063baeecced31425'
DEFAULT = Path.home() / 'codex-artifacts/B23/LITE-3D-EVAL' / FINAL
FROZEN = 'bbef5f0ef0a2fdded3d91cee9047cf380de17546a25696f1839c4c95929fae9a'
INDEX = 'c29486ea631b46f94183cc5b0ddaf501c11dc5bbc032c48dad3b677a076eee04'
PERIOD = 100_000_000


def require(ok, message):
    if not ok:
        raise ValueError(message)


def verify(path, expected):
    with path.open('rb') as f:
        require(hashlib.file_digest(f, 'sha256').hexdigest() == expected,
                f'Sai SHA256 {path.name}')


@dataclass(frozen=True)
class Scene:
    key: str
    kind: str
    epoch: int
    start: tuple
    goal: tuple
    box: tuple
    bias: tuple
    seed: int
    world: str
    ticks: int
    trajectory: str
    samples: str


def catalog():
    folder = ROOT / 'demo'
    verify(folder / 'frozen.sha256', FROZEN)
    verify(folder / 'traces.csv', INDEX)
    for line in (folder / 'frozen.sha256').read_text().splitlines():
        digest, name = line.split('  ')
        verify(ROOT / name, digest)
    rows = csv.DictReader((folder / 'traces.csv').read_text().splitlines())
    cases = json.loads((LITE / 'cases.json').read_bytes())
    blind = json.loads((PPO / 'blind.json').read_bytes())
    result = {}
    for i, (row, item, ref) in enumerate(zip(rows, cases, blind, strict=True)):
        key = item['id']
        _, epoch, start, goal, box = item['case']
        require(key == row['id'] == f'fk{i:02}' and epoch == 501+i
                and row['kind'] == ref['kind'] and not ref['motion']
                and [start, goal, [box] if box else [], item['bias'], item['seed']]
                == [ref[k] for k in ('start', 'goal', 'blocks', 'bias', 'seed')],
                'Lệch định danh cảnh')
        result[key] = Scene(key, row['kind'], epoch, tuple(start), tuple(goal),
                            tuple(box), tuple(item['bias']), item['seed'], item['world'],
                            int(row['ticks']), row['trajectory'], row['samples'])
    require(len(result) == 48, 'Thiếu cảnh')
    return result


@dataclass(frozen=True)
class Frame:
    epoch: int
    ns: int
    pose: tuple
    distance: float
    measured: tuple | None
    issued: tuple | None
    issued_ns: int | None
    rays: tuple
    state: str
    reward: float | None = None
    xyz_q: tuple = ()  # world, thứ tự x y z qx qy qz qw
    observation: tuple = ()
    hit: bool | None = None
    no_return: int = 0


def lines(path, digest):
    # Kiểm trước giải nén, dùng cùng descriptor. Đóng cả khi đọc bị ngắt.
    with path.open('rb') as src:
        require(hashlib.file_digest(src, 'sha256').hexdigest() == digest,
                f'Sai SHA256 {path.name}')
        src.seek(0)
        with subprocess.Popen(['zstd', '-qdc'], stdin=src, stdout=subprocess.PIPE,
                              text=True, encoding='utf8') as proc:
            try:
                yield from proc.stdout
                require(proc.wait() == 0, 'Luồng zstd lỗi')
            finally:
                proc.stdout.close()


def triple(values):
    require(len(values) == 3 and all(map(math.isfinite, values)), 'Vector không hợp lệ')
    return tuple(values)


def scan(row):
    require(row['frame'] == 'lidar_frame' and len(row['r']) == 360 and
            (row['amin'], row['amax'], row['inc'], row['rmin'], row['rmax']) ==
            (-3.1415927410125732, 3.1241393089294434, 0.01745329238474369,
             0.10000000149011612, 8.0), 'Lưới Direct360')
    return tuple(v if type(v) in (float, int) and row['rmin'] <= v <= 8
                 else None for v in row['r'])


class Stream:
    """Ghép sự kiện gốc theo stamp, giữ tối đa cửa sổ hiện tại của runner."""
    def __init__(self, scene):
        self.scene = scene
        self.origin = self.latest = self.t5 = None
        self.events = {}

    def add(self, r):
        k, t = r['kind'], r['ns']
        if k not in ('reset', 'gt', 'scan', 'cmd', 'fk', 'obs', 'T5', 'outcome'):
            return
        require(r.get('epoch', self.scene.epoch) == self.scene.epoch, 'Sai epoch')
        if k == 'reset':
            require(self.origin is None and r['n'] == 21, 'Reset')
            self.origin = t
        if k == 'T5':
            self.t5 = t
        if k == 'cmd' and r['phase'] == 'shutdown':
            return
        if k == 'cmd':
            require(r['ok'] is True and r['phase'] in ('initial', 'Q23'), 'Lệnh lỗi')
        if k in ('cmd', 'scan', 'gt', 'fk'):
            self.events[k, t] = r
            if len(self.events) > 100:
                self.events = {a: v for a, v in self.events.items() if a[1] >= t-2*PERIOD}
            return
        if k not in ('obs', 'outcome'):
            return
        require(self.origin is not None and t == (self.origin if self.latest is None
                                                  else self.latest + PERIOD), 'Mất nhịp')
        self.latest = t
        gt = self.events['gt', t]
        require((gt['frame'], gt['child']) == ('world', 'base_link'), 'Sai frame')
        p = triple((gt['x'], gt['y'], gt['yaw']))
        if k == 'obs':
            stamp = r['issued']
            require(stamp == max(self.origin, t-20_000_000) and len(r['z']) == 81
                    and all(math.isfinite(v) and abs(v) <= 1 for v in r['z']),
                    'Mốc lệnh hoặc 81D')
            cmd = triple(self.events['cmd', stamp]['u'])
            require(all(abs(c/u-z) < 1e-6 for c, u, z in
                        zip(cmd, (.25, .20, .80), r['z'][78:], strict=True)), 'Sai lệnh trước')
            measured = triple(r['v'])
            state = 'Giữ sau T5' if self.t5 else 'Tiếp cận'
        else:
            require(r['success'] == self.t5 and r['reason'] == 'goal'
                    and not r['hit'] and t-self.t5 == 3_000_000_000, 'Sai kết quả')
            measured = triple(self.events['fk', t]['v'])
            stamp = cmd = None  # Không có obs tại outcome, không lấy zero đóng phiên.
            state = 'Đạt T5 · giữ 3 s'
        q = gt['pose']['orientation']
        transform = (*p[:2], gt['z'], *(q[c] for c in 'xyzw'))
        require(all(map(math.isfinite, transform)) and
                abs(math.hypot(*transform[3:])-1) < 1e-8, 'Sai pose 3D')
        return Frame(self.scene.epoch, t, p, math.dist(p[:2], self.scene.goal),
                     measured, cmd, stamp, scan(self.events['scan', t]), state,
                     xyz_q=transform, observation=tuple(r.get('z', ())),
                     hit=r.get('hit') if k == 'outcome' else None,
                     no_return=sum(v in ('inf', '+inf', math.inf) for v in self.events['scan', t]['r']))


PREFIXES = tuple('{"kind": "'+k+'"' for k in
                 ('gt', 'fk', 'obs', 'scan', 'cmd', 'reset', 'outcome', 'T5'))


def relevant(line):
    return line.startswith(PREFIXES)


def replay(scene, root=DEFAULT):
    path = root / scene.key
    stream = Stream(scene)
    frames = []
    for line in lines(path / 'samples.jsonl.zst', scene.samples):
        if not relevant(line):
            continue
        row = json.loads(line)
        frame = stream.add(row)
        if frame:
            frames.append(frame)
            require(len(frames) <= 1231, 'Vượt thời hạn phiên')
    require(len(frames)*10 == scene.ticks+10
            and frames[-1].state.startswith('Đạt'), 'Thiếu dữ liệu')
    rows = lines(path / 'trajectory.csv.zst', scene.trajectory)
    for i, r in zip(range(1, scene.ticks+1), csv.DictReader(rows), strict=True):
        require(int(r['ns']) == stream.origin+i*10_000_000, 'Sai mốc trajectory')
        if i % 10 == 0:
            f = frames[i//10]
            recorded = tuple(float(r[k]) for k in ('x', 'y', 'yaw', 'd'))
            require(math.dist((*f.pose, f.distance), recorded) < 1e-10, 'Sai quỹ đạo')
    return tuple(frames)
