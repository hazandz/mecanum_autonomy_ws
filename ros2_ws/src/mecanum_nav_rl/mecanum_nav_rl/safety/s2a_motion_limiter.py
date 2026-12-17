"""Q32 thuần theo ACR §19, thứ tự x/y/yaw trong base_link, đơn vị SI.

Kiểm từng đối số theo thứ tự khai báo. Với bộ ba, kiểm hình dạng, kiểu
toàn bộ, tính hữu hạn rồi miền. Không cấp quyền, đọc đồng hồ hoặc phát lệnh.
"""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import math
import re
import struct


NUMERIC_ID = "S2A_Q32_NEAREST_INWARD_V1"
PROFILE = "B2_LOCAL_TRAINING_S2A_G1_V1"
SCHEMA = "mecanum.local_training/v2"
_SCALE = 1 << 32
_MAX_NS = (1 << 63) - 1
_MAX_SEQ = (1 << 64) - 1
_SPEEDS = ((1, 4), (1, 5), (4, 5))
_LIMITS = tuple(p * _SCALE // r for p, r in _SPEEDS)
Codes = tuple[int, int, int]
Vector = tuple[float, float, float]


class Rejected(ValueError):
    """Mã lỗi ổn định nằm trong thuộc tính reason."""

    def __init__(self, reason: str):
        self.reason = reason
        super().__init__(reason)


def _triple(values: tuple, kind: type) -> None:
    if type(values) is not tuple or len(values) != 3:
        raise Rejected("SHAPE")
    if any(type(value) is not kind for value in values):
        raise Rejected("TYPE")
    if kind is float and not all(map(math.isfinite, values)):
        raise Rejected("NONFINITE")


def _check_codes(codes: Codes) -> None:
    _triple(codes, int)
    if any(abs(c) > limit for c, limit in zip(codes, _LIMITS)):
        raise Rejected("RANGE")
    x, y, _ = codes
    if 400 * (x*x + y*y) > 41 * _SCALE**2:
        raise Rejected("PLANAR")


def _encode(value: float, scale: tuple[int, int]) -> int:
    p, r = value.as_integer_ratio()
    numerator, denominator = scale
    divisor = r * denominator
    whole, rest = divmod(abs(p) * numerator * _SCALE, divisor)
    if 2 * rest > divisor:
        whole += 1
    magnitude = min(whole, numerator * _SCALE // denominator)
    return -magnitude if p < 0 else magnitude


def encode_action(action: Vector) -> Codes:
    """Chuyển đúng giá trị nhị phân V3, hòa thì chọn phía gần zero."""
    _triple(action, float)
    if any(abs(value) > 1 for value in action):
        raise Rejected("RANGE")
    codes = tuple(_encode(v, ratio) for v, ratio in zip(action, _SPEEDS))
    _check_codes(codes)
    return codes


def pack_codes(codes: Codes) -> Vector:
    """Mỗi mã chứa tối đa 32 bit trị tuyệt đối nên binary64 lưu chính xác."""
    _check_codes(codes)
    return tuple(math.ldexp(c, -32) for c in codes)


def unpack_payload(payload: Vector) -> Codes:
    """Kiểm miền bằng phân số trước khi kiểm lưới và biểu diễn zero."""
    _triple(payload, float)
    ratios = tuple(value.as_integer_ratio() for value in payload)
    for (p, r), (a, b) in zip(ratios, _SPEEDS):
        if abs(p) * b > a * r:
            raise Rejected("RANGE")
    if any((p * _SCALE) % r for p, r in ratios):
        raise Rejected("GRID")
    codes = tuple(p * _SCALE // r for p, r in ratios)
    if struct.pack(">ddd", *pack_codes(codes)) != struct.pack(">ddd", *payload):
        raise Rejected("ZERO_SIGN")
    return codes


def _ns(value: int, *, positive: bool = False) -> None:
    if type(value) is not int:
        raise Rejected("TYPE")
    if value < int(positive) or value > _MAX_NS:
        raise Rejected("TIME")


@dataclass(frozen=True, slots=True)
class Projection:
    codes: Codes
    budget: Codes
    elapsed_ns: int


def project_codes(current: Codes, target: Codes, n: int) -> Projection:
    """Chiếu từng trục theo thời gian thực giữa hai quyết định trong cùng đoạn."""
    _check_codes(current)
    _check_codes(target)
    _ns(n, positive=True)
    # Rút gọn 10^9 = 2^9 * 1 953 125. Python int không tràn ở n lớn.
    linear = (n << 22) // 1_953_125
    budget = (linear, linear, (n << 23) // 1_953_125)
    output = []
    for c, d, m in zip(current, target, budget):
        step = min(abs(d - c), m)
        output.append(c + step if d >= c else c - step)
    codes = unpack_payload(pack_codes(tuple(output)))
    for c, z, den_a in zip(current, codes, (2, 2, 1)):
        if abs(z - c) * 1_000_000_000 * den_a > n * _SCALE:
            raise Rejected("ACCELERATION")
    return Projection(codes, budget, n)


@dataclass(frozen=True, slots=True)
class Segment:
    schema: str
    numeric_id: str
    profile: str
    config_hash: str
    instance: int
    session: str
    boot: str
    clock: str
    segment: str
    generation: int


@dataclass(frozen=True, slots=True)
class Sample:
    """Mẫu đã chốt do bên gọi cung cấp. Mẫu 0 là anchor zero có sẵn."""
    identity: Segment
    sequence: int
    decision_ns: int
    codes: Codes


@dataclass(frozen=True, slots=True)
class Proposal:
    """Đề xuất chưa chốt. Bên gọi không thể dùng trực tiếp thay Sample."""
    identity: Segment
    sequence: int
    decision_ns: int
    projection: Projection


@dataclass(frozen=True, slots=True)
class RestoreEvidence:
    """Mốc độc lập của bên gọi, không suy ra từ bản ghi cần khôi phục."""
    identity: Segment
    watermark: int
    last_ns: int
    last_codes: Codes
    expected_digest: str
    now_ns: int
    pending: bool
    closed: bool
    revoked: bool
    reset: bool
    restarted: bool


def _counter(value: int, minimum: int = 0) -> None:
    if type(value) is not int:
        raise Rejected("TYPE")
    if not minimum <= value <= _MAX_SEQ:
        raise Rejected("COUNTER")


def _identity(key: Segment) -> None:
    if type(key) is not Segment:
        raise Rejected("IDENTITY")
    fields = (key.schema, key.numeric_id, key.profile, key.config_hash,
              key.session, key.boot, key.clock, key.segment)
    if any(type(s) is not str or not s.strip() for s in fields):
        raise Rejected("IDENTITY")
    if (key.schema, key.numeric_id, key.profile) != (SCHEMA, NUMERIC_ID, PROFILE):
        raise Rejected("IDENTITY")
    if not re.fullmatch("[0-9a-f]{64}", key.config_hash):
        raise Rejected("IDENTITY")
    _counter(key.instance, minimum=1)
    _counter(key.generation)


def _sample(sample: Sample) -> None:
    if type(sample) is not Sample:
        raise Rejected("RECORD")
    _identity(sample.identity)
    _counter(sample.sequence)
    _ns(sample.decision_ns)
    _check_codes(sample.codes)
    if sample.sequence == 0 and sample.codes != (0, 0, 0):
        raise Rejected("ANCHOR")


def propose_sample(previous: Sample, identity: Segment, decision_ns: int,
                   target: Codes) -> Proposal:
    """Mốc quyết định đi cùng đề xuất, không có giờ trả về của publish."""
    _sample(previous)
    _identity(identity)
    if identity != previous.identity:
        raise Rejected("IDENTITY")
    _ns(decision_ns)
    if decision_ns <= previous.decision_ns:
        raise Rejected("TIME")
    _counter(previous.sequence + 1)
    projected = project_codes(previous.codes, target, decision_ns - previous.decision_ns)
    return Proposal(identity, previous.sequence + 1, decision_ns, projected)


def sample_digest(sample: Sample) -> str:
    """SHA-256 của mảng JSON ASCII gọn theo thứ tự dưới đây, chỉ dùng offline."""
    _sample(sample)
    k = sample.identity
    record = (k.schema, k.numeric_id, k.profile, k.config_hash, k.instance,
              k.session, k.boot, k.clock, k.segment, k.generation,
              sample.sequence, sample.decision_ns, *sample.codes)
    wire = json.dumps(record, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(wire.encode("ascii")).hexdigest()


def validate_restore(sample: Sample, digest: str, evidence: RestoreEvidence) -> Sample:
    """Bác mọi thiếu hụt, kể cả checksum đúng của bản cũ hoặc đoạn đã đóng."""
    _sample(sample)
    if type(evidence) is not RestoreEvidence:
        raise Rejected("EVIDENCE")
    _identity(evidence.identity)
    if sample.identity != evidence.identity:
        raise Rejected("IDENTITY")
    if any(flag is not False for flag in (evidence.pending, evidence.closed,
                                         evidence.revoked, evidence.reset,
                                         evidence.restarted)):
        raise Rejected("INACTIVE")
    _counter(evidence.watermark)
    if evidence.watermark != sample.sequence:
        raise Rejected("WATERMARK")
    _ns(evidence.last_ns)
    _ns(evidence.now_ns)
    if sample.decision_ns != evidence.last_ns or evidence.now_ns < evidence.last_ns:
        raise Rejected("TIME")
    _check_codes(evidence.last_codes)
    if (sample.codes != evidence.last_codes or type(digest) is not str
            or type(evidence.expected_digest) is not str
            or digest != evidence.expected_digest or digest != sample_digest(sample)):
        raise Rejected("INTEGRITY")
    return sample
