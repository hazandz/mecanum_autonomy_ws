"""Q01–Q09 chỉ kiểm thư viện Q32 thuần. Không dùng đồng hồ hoặc dữ liệu ROS."""

from collections import Counter
from dataclasses import FrozenInstanceError, replace
from hashlib import sha256
import math
from pathlib import Path
import random
import struct
import sys

import pytest

from mecanum_nav_rl.safety import s2a_motion_limiter as q
from . import b23_q32_oracle as oracle


ZERO = (0, 0, 0)
LIMIT = (1_073_741_824, 858_993_459, 3_435_973_836)
MAX_NS = (1 << 63) - 1
DT = 20_000_000
SEED = 20261217
KEY = q.Segment("mecanum.local_training/v2", "S2A_Q32_NEAREST_INWARD_V1",
                "B2_LOCAL_TRAINING_S2A_G1_V1", "a"*64, 7, "session-A",
                "boot-A", "steady", "seg-A", 3)


def _axis(i, value, zero=0):
    return tuple(value if j == i else zero for j in range(3))


def _reject(reason, function, *args):
    with pytest.raises(q.Rejected) as exc:
        function(*args)
    assert exc.value.reason == reason


def _encoded(action, case):
    expected = oracle.encode(action)
    actual = q.encode_action(action)
    oracle.compare(actual, expected, case=case, inputs=action)
    return actual


def _check(c, d, n, case):
    expected = oracle.project(c, d, n)
    try:
        p = q.project_codes(c, d, n)
        payload = q.pack_codes(p.codes)
        actual = q.unpack_payload(payload)
    except q.Rejected as err:
        raise AssertionError(
            f"{case=} {c=} {d=} {n=} {expected=} actual=REJECTED "
            f"reason={err.reason} axis=vector neighbor=None"
        ) from err
    oracle.compare(actual, expected, case=case, inputs=(c, d, n), target=d)
    assert p.codes == actual and p.elapsed_ns == n
    for i, z in enumerate(actual):
        assert payload[i].as_integer_ratio()[0] * (1 << 32) == (
            z * payload[i].as_integer_ratio()[1])
        assert min(c[i], d[i]) <= z <= max(c[i], d[i])
        factor = (2, 2, 1)[i] * 10**9
        assert abs(z - c[i]) * factor <= n * 2**32
        if z != d[i]:
            near = z + (1 if d[i] > z else -1)
            assert abs(near - c[i]) * factor > n * 2**32
    return p


def test_q01_filter_and_source():
    package = Path(__file__).resolve().parents[1]
    assert Path(q.__file__).resolve() == (
        package / "mecanum_nav_rl/safety/s2a_motion_limiter.py")
    assert Path(oracle.__file__).resolve() == package / "test/b23_q32_oracle.py"
    for raw, error in (
        ((), "SHAPE"), ((0.0, 0.0), "SHAPE"), ((0.0,)*4, "SHAPE"),
        ([0.0]*3, "SHAPE"), ((True, 0.0, 0.0), "TYPE"),
        ((0.0, "0", 0.0), "TYPE"), ((0.0, 0.0, 0), "TYPE"),
        ((math.nan, False, 2.0), "TYPE"), ((2.0, math.inf, 0.0), "NONFINITE"),
    ):
        _reject(error, q.encode_action, raw)
        with pytest.raises(ValueError, match=error):
            oracle.encode(raw)
    for i in range(3):
        for bad in (math.nan, math.inf, -math.inf):
            _reject("NONFINITE", q.encode_action, _axis(i, bad, 0.0))
            _reject("NONFINITE", q.unpack_payload, _axis(i, bad, 0.0))
        for sign in (-1, 1):
            edge = float(sign)
            outside = math.nextafter(edge, sign * math.inf)
            _reject("RANGE", q.encode_action, _axis(i, outside, 0.0))
            for value in (edge, sign * 0.0, sign * math.ulp(0.0)):
                raw = _axis(i, value, 0.0)
                bits = struct.pack(">ddd", *raw)
                got = _encoded(raw, "Q01")
                assert got == _axis(i, sign * LIMIT[i] if value == edge else 0)
                assert struct.pack(">ddd", *raw) == bits
    _reject("RANGE", q.unpack_payload, (0.40, 0.0, 0.0))


def test_q02_inward_ties():
    for i, half in enumerate((2.0**-31, 5.0 * 2**-33, 5.0 * 2**-35)):
        for sign in (-1, 1):
            for odd in (1, 3):
                tie = sign * odd * half
                for value, magnitude in (
                    (math.nextafter(tie, 0.0), odd // 2),
                    (tie, odd // 2),
                    (math.nextafter(tie, sign * math.inf), odd // 2 + 1),
                ):
                    codes = _encoded(_axis(i, value, 0.0), "Q02")
                    assert codes == _axis(i, sign * magnitude)


def test_q03_binary64_transport():
    assert q.pack_codes(LIMIT) == tuple(v / 2**32 for v in LIMIT)
    assert q.unpack_payload(q.pack_codes(LIMIT)) == LIMIT
    assert q.pack_codes(ZERO) == (0.0,)*3
    for i, bound in enumerate(LIMIT):
        for sign in (-1, 1):
            for k in (0, 1, bound - 1, bound):
                codes = _axis(i, sign * k)
                payload = q.pack_codes(codes)
                expected = _axis(i, (sign * k) / 2**32, 0.0)
                assert struct.pack(">ddd", *payload) == struct.pack(">ddd", *expected)
                assert q.unpack_payload(payload) == codes
            _reject("RANGE", q.pack_codes, _axis(i, sign * (bound + 1)))
            _reject("GRID", q.unpack_payload, _axis(i, sign * 2.0**-33, 0.0))
            adjacent = math.nextafter(sign * 2.0**-32, 0.0)
            _reject("GRID", q.unpack_payload, _axis(i, adjacent, 0.0))
        _reject("ZERO_SIGN", q.unpack_payload, _axis(i, -0.0, 0.0))
    _reject("TYPE", q.pack_codes, (False, 0, 0))
    _reject("TYPE", q.unpack_payload, (True, 0.0, 0.0))
    _reject("SHAPE", q.pack_codes, (1, 2))
    _reject("RANGE", q.unpack_payload, (0.0, 0.20, 0.0))
    # Đổi một bit thấp ở phần định trị của một vận tốc khác zero.
    raw = bytearray(struct.pack(">ddd", *q.pack_codes((2, 0, 0))))
    raw[7] ^= 1
    _reject("GRID", q.unpack_payload, struct.unpack(">ddd", raw))


def test_q04_ns_and_width():
    for bad in (-1, 0, MAX_NS + 1):
        _reject("TIME", q.project_codes, ZERO, LIMIT, bad)
    for bad in (True, 1.0):
        _reject("TYPE", q.project_codes, ZERO, LIMIT, bad)
    assert _check(ZERO, LIMIT, 1, "Q04").budget == (2, 2, 4)
    assert _check(ZERO, LIMIT, DT, "Q04").budget == (42_949_672, 42_949_672, 85_899_345)
    for n in (2, 23_259_951, 2**31 - 1, 2**31, MAX_NS):
        _check(ZERO, LIMIT, n, "Q04")
    for center in (DT, 1_000_000_000, 800_000_000, 1_600_000_000):
        for n in (center - 1, center, center + 1):
            _check(tuple(-k for k in LIMIT), LIMIT, n, "Q04")
    prev = q.Sample(KEY, 1, MAX_NS - 1, ZERO)
    assert q.propose_sample(prev, KEY, MAX_NS, LIMIT).projection.codes == (2, 2, 4)
    for t in (-1, MAX_NS - 2, MAX_NS - 1, MAX_NS + 1):
        _reject("TIME", q.propose_sample, prev, KEY, t, LIMIT)
    _reject("TYPE", q.propose_sample, prev, KEY, True, LIMIT)
    _reject("TIME", q.propose_sample, replace(prev, decision_ns=-1), KEY, 2, LIMIT)


def test_q05_projection():
    for i, m in enumerate((42_949_672, 42_949_672, 85_899_345)):
        for sign in (-1, 1):
            for distance in (m-1, m, m+1):
                _check(ZERO, _axis(i, sign*distance), DT, "Q05")
            edge = _axis(i, sign*LIMIT[i])
            _check(edge, edge, DT, "Q05")
            _check(edge, _axis(i, sign*(LIMIT[i]-1)), 1, "Q05")
            _reject("RANGE", q.project_codes, _axis(i, sign*(LIMIT[i]+1)), ZERO, 1)
            _reject("RANGE", q.project_codes, ZERO, _axis(i, sign*(LIMIT[i]+1)), 1)
    mixed = (LIMIT[0], -LIMIT[1], LIMIT[2])
    _check(mixed, tuple(-x for x in mixed), DT, "Q05")
    _check(mixed, tuple(-x for x in mixed), MAX_NS, "Q05")


def test_q06_decision_series():
    target = _encoded((0.4, 0.0, 0.0), "Q06")
    assert target == (429_496_730, 0, 0)
    sample = q.Sample(KEY, 0, 0, ZERO)
    for idx in range(1, 12):
        proposal = q.propose_sample(sample, KEY, idx * DT, target)
        assert proposal.sequence == idx
        assert proposal.decision_ns == idx * DT
        assert proposal.projection == _check(sample.codes, target, DT, idx)
        if idx == 10:
            assert proposal.projection.codes == (429_496_720, 0, 0)
        # Mẫu kế được dựng tường minh, không có thao tác phát hay cấp quyền.
        sample = q.Sample(KEY, idx, idx * DT, proposal.projection.codes)
    assert sample.codes == target
    c = sample.codes
    for d in (ZERO, (-target[0], 0, 0), target, ZERO):
        for n in (1, DT-1, 23_259_951, DT+1, 500_000_000):
            z = _check(c, d, n, "Q06").codes
            if d == ZERO:
                assert all(x*y >= 0 for x, y in zip(c, z))
            c = z
        assert c == d
    # Không mang phần dư sang lần sau.
    split = _check(_check(ZERO, LIMIT, 1, "Q06").codes, LIMIT, 6, "Q06")
    assert split.codes != _check(ZERO, LIMIT, 7, "Q06").codes


def _restore_fixture():
    # Mốc tin cậy tính từ dữ liệu cố định độc lập với hàm sample_digest.
    raw = (b'["mecanum.local_training/v2","S2A_Q32_NEAREST_INWARD_V1",'
           b'"B2_LOCAL_TRAINING_S2A_G1_V1","' + b'a'*64 +
           b'",7,"session-A","boot-A","steady","seg-A",3,9,20000000,1,-2,3]')
    digest = sha256(raw).hexdigest()
    evidence = q.RestoreEvidence(
        KEY, 9, DT, (1, -2, 3), digest, DT + 1,
        pending=False, closed=False, revoked=False, reset=False, restarted=False)
    return q.Sample(KEY, 9, DT, (1, -2, 3)), digest, evidence


def test_q07_restore():
    sample, digest, evidence = _restore_fixture()
    assert q.sample_digest(sample) == digest
    restored = q.validate_restore(sample, digest, evidence)
    assert restored == sample
    with pytest.raises(FrozenInstanceError):
        restored.sequence = 11
    proposal = q.propose_sample(restored, KEY, DT + 2, LIMIT)
    assert proposal == q.propose_sample(sample, KEY, DT + 2, LIMIT)
    assert proposal.projection.codes == oracle.project((1, -2, 3), LIMIT, 2)
    _reject("RECORD", q.propose_sample, proposal, KEY, DT+3, ZERO)
    _reject("ANCHOR", q.propose_sample, replace(sample, sequence=0), KEY, DT+3, ZERO)
    _reject("COUNTER", q.propose_sample, replace(sample, sequence=2**64-1), KEY, DT+3, ZERO)
    _reject("EVIDENCE", q.validate_restore, sample, digest, None)
    for field, value in (
        ("schema", "v1"), ("numeric_id", "other"), ("profile", "other"),
        ("config_hash", "b"*64), ("instance", 8), ("session", "session-B"),
        ("boot", "boot-B"), ("clock", "other"), ("segment", "seg-B"),
        ("generation", 4),
    ):
        key = replace(KEY, **{field: value})
        _reject("IDENTITY", q.validate_restore, sample, digest, replace(evidence, identity=key))
        _reject("IDENTITY", q.propose_sample, sample, key, DT+3, ZERO)
    for field in ("pending", "closed", "revoked", "reset", "restarted"):
        _reject("INACTIVE", q.validate_restore, sample, digest, replace(evidence, **{field: True}))
    for field, value, reason in (
        ("watermark", None, "TYPE"), ("watermark", True, "TYPE"),
        ("watermark", 10, "WATERMARK"), ("last_ns", DT-1, "TIME"),
        ("now_ns", DT-1, "TIME"), ("last_codes", (2, -2, 3), "INTEGRITY"),
        ("expected_digest", "0"*64, "INTEGRITY"), ("pending", 0, "INACTIVE"),
    ):
        _reject(reason, q.validate_restore, sample, digest, replace(evidence, **{field: value}))
    _reject("INTEGRITY", q.validate_restore, sample, "0"*64, evidence)
    # Một mã mới vẫn hợp lệ trên lưới nhưng không phải mã đã chốt.
    changed = replace(sample, codes=(0, -2, 3))
    _reject("INTEGRITY", q.validate_restore, changed, digest, evidence)
    _reject("INTEGRITY", q.validate_restore, changed, digest,
            replace(evidence, last_codes=changed.codes))
    _reject("TYPE", q.validate_restore, replace(sample, sequence=True), digest, evidence)
    assert sample == _restore_fixture()[0]


def _vectors():
    """Seed cố định. Cứ bốn ca đổi miền thời gian, xen biên và miền trong."""
    rng = random.Random(SEED)
    for i in range(4096):
        c, d = [], []
        for bound in LIMIT:
            edge = rng.choice((-1, 1)) * (bound - rng.randrange(5))
            inner = rng.randint(-bound + 5, bound - 5)
            start, goal = ((edge, inner) if i % 2 else (inner, edge))
            if i % 8 == 2:
                start, goal = edge, -edge
            elif i % 8 == 3:
                start = rng.randint(-bound + 5, bound - 5)
            c.append(start)
            d.append(goal)
        n = (rng.randint(1, 128), rng.randint(1, 2*DT),
             rng.randint(2*DT, 1_600_000_000), rng.randint(1_600_000_001, MAX_NS))[i % 4]
        yield tuple(c), tuple(d), n


def test_q08_deterministic_vectors(capsys):
    counts = Counter(generated=0, valid=0, rejected=0, duplicates=0, compared=0)
    seen = set()
    try:
        for i, vector in enumerate(_vectors()):
            counts["generated"] += 1
            if vector in seen:
                counts["duplicates"] += 1
            seen.add(vector)
            c, d, n = vector
            counts["valid"] += 1
            try:
                _check(c, d, n, ("Q08", SEED, i))
            except AssertionError as exc:
                if isinstance(exc.__cause__, q.Rejected):
                    counts["rejected"] += 1
                raise
            counts["compared"] += 1
    finally:
        with capsys.disabled():
            print("Q08", sys.version, "seed", SEED, dict(counts))
    assert counts["generated"] == counts["valid"] == counts["compared"] == 4096
    assert counts["rejected"] == 0


def test_q09_oracle_sensitivity():
    desired = (100, -70, 300)
    good = oracle.project(ZERO, desired, 1)
    assert good == (2, -2, 4)
    for wrong in ((3, -2, 4), (1, -2, 4), (-2, 2, 4)):
        with pytest.raises(AssertionError, match="CODE_MISMATCH"):
            oracle.compare(wrong, good, case="Q09", inputs=(ZERO, desired, 1), target=desired)
    tie = (2.0**-31, 0.0, 0.0)
    with pytest.raises(AssertionError, match="CODE_MISMATCH"):
        oracle.compare((1, 0, 0), oracle.encode(tie), case="Q09", inputs=tie)
    sample, _, evidence = _restore_fixture()
    old = replace(sample, sequence=8, decision_ns=DT-1)
    _reject("WATERMARK", q.validate_restore, old, q.sample_digest(old), evidence)
