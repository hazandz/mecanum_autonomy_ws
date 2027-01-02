"""Biên đo và mạng riêng cho thử nghiệm PY2D. Không xuất sang runtime."""
from dataclasses import dataclass, asdict
import hashlib
import numpy as np
from training import Train, Dual, T, l, sensor, prev, reader, serial, limiter
from core import Env
from torch.distributions import Normal

SCHEMA = {81: 'PY2D-CONTROL81-v1', 153: 'PY2D-HIST153-v1'}
PERIOD = 100_000_000


def sha(data):
    return hashlib.sha256(data).hexdigest()


def valid(o, width):
    assert type(o) is np.ndarray and o.dtype == np.float32 and o.shape == (width,)
    assert np.isfinite(o).all() and (abs(o) <= 1).all()
    assert min(o[:73]) >= 0 and (o[81:] >= 0).all()


@dataclass(frozen=True)
class Receipt:
    episode: str
    generation: int
    epoch: int
    ns: int
    source: str
    frame: str
    raw: str
    sectors: str


class Pair:
    """Mỗi episode có một chuỗi riêng. Không đưa trạng thái mô phỏng vào phép đo."""
    def __init__(self, episode, epoch, width):
        self.identity = (episode, 1, epoch)
        self.width = width
        self.head = None
        self.proof = None

    def issue(self, o, scan, tick):
        valid(o, 81)
        assert type(scan) is sensor.Sample and scan.source == sensor.SRC
        assert all(type(n) is int for n in (scan.epoch, scan.tick, scan.ns, tick))
        assert scan.epoch == self.identity[2] and scan.tick == tick and tick % 10 == 0
        assert scan.ns == tick * 10_000_000 and type(scan.data) is tuple
        sectors = np.array(sensor.classify(scan.data, scan.ns), 'f')
        assert sectors.tobytes() == o[:72].tobytes()
        return Receipt(*self.identity, scan.ns, scan.source, 'lidar_frame',
                       sha(np.asarray(scan.data, '<f8').tobytes()), sha(sectors.tobytes()))

    def accept(self, o, scan, tick, receipt, reset=False):
        assert receipt == self.issue(o, scan, tick)
        if reset:
            assert self.head is None and self.proof is None and tick == 0
            old, data = receipt, o[:72].tobytes()
        else:
            assert self.head is not None and tick > 0
            old, data = self.head
            assert (old.episode, old.generation, old.epoch) == self.identity
            assert old.ns + PERIOD == receipt.ns and old.sectors == sha(data)
            assert self.proof['current'] == asdict(old) and self.pin == sha(serial(self.proof))
        x = np.r_[o, np.frombuffer(data, 'f')] if self.width == 153 else o.copy()
        valid(x, self.width)
        self.head = receipt, o[:72].tobytes()
        self.proof = dict(schema=SCHEMA[self.width], repeat=reset, previous=asdict(old),
                          current=asdict(receipt), observation=sha(x.tobytes()))
        self.pin = sha(serial(self.proof))
        x.setflags(write=False)
        return x

    def check(self, x):
        valid(x, self.width)
        assert self.pin == sha(serial(self.proof)) and sha(x.tobytes()) == self.proof['observation']
        assert self.head == (Receipt(**self.proof['current']), x[:72].tobytes())
        assert self.identity == (self.head[0].episode, self.head[0].generation, self.head[0].epoch)
        if self.width == 153:
            assert self.proof['previous']['sectors'] == sha(x[81:].tobytes())


class Measured:
    def __init__(self, stream, width, scope):
        super().__init__(stream)
        self.width, self.scope = width, scope
        if width == 153:
            self.observation_space = l.gym.spaces.Box(np.r_[self.observation_space.low, np.zeros(72)].astype('f'),
                                                      np.ones(153, 'f'))

    def record(self, o, scan, tick, reset=False):
        receipt = self.pair.issue(o, scan, tick)
        self.x = self.pair.accept(o, scan, tick, receipt, reset)
        self.receipts.append(self.pair.proof)
        return self.x

    def reset(self, **kw):
        o, info = super().reset(**kw)
        self.receipts = []
        self.pair = Pair(self.scope + '/' + self.session[1], self.session[0], self.width)
        return self.record(o, self.packets[0], self.state.tick, True), info

    def before(self, x):
        self._check()
        self.pair.check(x)
        assert self.pair.head[0] == self.pair.issue(x[:81], self.packets[0], self.state.tick)

    def step(self, a):
        old = self.pair.proof
        o, r, t, b, i = super().step(a)
        x = self.record(o, self.packets[0], self.state.tick)
        i.update(receipt=old, following=self.pair.proof)
        return x, r, t, b, i


class Learning(Measured, Train):
    pass


class Scoring(Measured, Env):
    pass


class Matched(Dual):
    def __init__(self, cfg):
        super().__init__(35)
        self.width = cfg['width']
        assert cfg['schema'] == SCHEMA[self.width]
        self.load_state_dict(reader.state)
        assert l.hashes(self) == prev['model']
        self.curve, self.explore = reader.curve, cfg['explore']
        self.requires_grad_(False)
        actor = [self.policy_net.requires_grad_()]
        critic = list(self.value_net.requires_grad_().parameters())
        if self.width == 153:
            self.history_policy_net = T.nn.Parameter(T.zeros(3, 72))
            self.history_value = T.nn.Parameter(T.zeros(1, 72))
            actor.append(self.history_policy_net)
            critic.append(self.history_value)
        self.optimizer = T.optim.Adam([
            dict(params=actor, lr=cfg['wall']),
            dict(params=[self.parent.policy_net.requires_grad_()], lr=cfg['radial']),
            dict(params=critic, lr=cfg['lr_value'])], eps=cfg['eps'])
        assert not self.optimizer.state

    def compute(self, x):
        assert x.ndim == 2 and x.shape[1] == self.width and x.dtype == T.float32
        dist, v = super().compute(x[:, :81].contiguous())
        if self.width == 81:
            return dist, v
        # Trọng số buộc đối dấu trên hai lần đo. Không phân loại vật thể.
        delta = x[:, 81:] - x[:, :72]
        mu = dist.mean + delta @ self.history_policy_net.T
        return Normal(mu, dist.stddev), v + delta @ self.history_value.T

    def infer(self, o):
        valid(o, self.width)
        return super().infer(o)
