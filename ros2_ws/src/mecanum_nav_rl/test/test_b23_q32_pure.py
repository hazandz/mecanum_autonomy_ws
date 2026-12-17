"""Q01–Q09 chỉ kiểm thư viện Q32 thuần. Không dùng đồng hồ hoặc dữ liệu ROS."""

from collections import Counter
from contextvars import ContextVar
from copy import deepcopy
from dataclasses import FrozenInstanceError, replace
from hashlib import sha256
import math
from pathlib import Path
import random
import struct
import sys
from unittest.mock import Mock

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


AXES = ("x", "y", "yaw")
_STATS = ContextVar("q32_test_counts")


def _emit(capsys, record, *, primary=None, write=print):
    """Lỗi ghi độc lập phải làm trượt. Nếu đã có lỗi thì giữ lỗi đầu."""
    try:
        with capsys.disabled():
            write(record, flush=True)
    except Exception as failure:
        if primary is None:
            raise AssertionError("INCOMPLETE", dict(record, status="INCOMPLETE")) from failure
        primary.q32_output_error = type(failure).__name__
        if hasattr(primary, "add_note"):
            primary.add_note(f"INCOMPLETE: {primary.q32_output_error} {record!r}")


@pytest.fixture(autouse=True)
def _report(request, capsys):
    """Pytest ghi lỗi teardown riêng với lỗi trong thân test."""
    stats = Counter()
    token = _STATS.set(stats)
    primary = None
    try:
        yield
    except BaseException as exc:
        primary = exc
        raise
    finally:
        _STATS.reset(token)
        if stats:
            _emit(capsys, dict(test=request.node.name, counts=dict(stats)),
                  primary=primary)


def _reject(reason, function, *args):
    with pytest.raises(q.Rejected) as exc:
        function(*args)
    assert exc.value.reason == reason
    _STATS.get()["rejected_" + reason] += 1


def _missing(ctx):
    """Phân biệt trường không áp dụng với giá trị chưa lấy được."""
    reasons = {"seed": "không dùng bộ sinh", "index": "ca đơn",
               "action": "chiếu mã", "c": "mã hóa action", "d": "mã hóa action",
               "n": "mã hóa action", "neighbor": "không có mã kề áp dụng"}
    if ctx.get("action") is not None:
        reasons.update(codes="mã hóa trực tiếp", payload_bits="không qua payload")
    stage = ctx.get("stage", "generate")
    return {k: reasons.get(k, f"chưa có khi dừng tại {stage}")
            for k, value in ctx.items() if value is None}


class _Failure(AssertionError):
    def __init__(self, context, reason, axis="vector", **details):
        near = None
        z, d = context.get("actual"), context.get("d")
        if axis in AXES and d is not None and type(z) is tuple and len(z) == 3:
            i = AXES.index(axis)
            if type(z[i]) is int and z[i] != d[i]:
                near = z[i] + (1 if d[i] > z[i] else -1)
        self.info = dict(context, reason=reason, axis=axis, neighbor=near, **details)
        self.info["missing"] = _missing(self.info)
        super().__init__(self.info)


def _postcheck(ctx, p, payload):
    """Kiểm theo thứ tự cố định để chỉ ra lỗi đầu tiên sau so mã."""
    c, d, n, actual = ctx["c"], ctx["d"], ctx["n"], ctx["actual"]
    if type(p.codes) is not tuple or len(p.codes) != 3:
        raise _Failure(ctx, "ROUND_TRIP")
    for axis, before, after in zip(AXES, p.codes, actual):
        if type(before) is not int or before != after:
            raise _Failure(ctx, "ROUND_TRIP", axis, want=before, got=after)
    if type(p.elapsed_ns) is not int or p.elapsed_ns != n:
        raise _Failure(ctx, "ELAPSED_NS", want=n, got=p.elapsed_ns)
    if type(p.budget) is not tuple or len(p.budget) != 3:
        raise _Failure(ctx, "BUDGET_SHAPE", got=p.budget)
    scaled = n * 2**32
    # Theo ACR §19, A = 1/h. Kiểm hai biên của phép lấy phần nguyên.
    factors = (2 * 10**9, 2 * 10**9, 10**9)
    for axis, m, factor in zip(AXES, p.budget, factors):
        if type(m) is not int or m < 0 or not m * factor <= scaled < (m + 1) * factor:
            raise _Failure(ctx, "BUDGET", axis, got=m, want=scaled // factor,
                           factor=factor, scaled=scaled)
    for axis, value, z in zip(AXES, payload, actual):
        want = struct.pack(">d", z / 2**32)
        if type(value) is not float or struct.pack(">d", value) != want:
            raise _Failure(ctx, "PAYLOAD_BITS", axis, want=want.hex(), got=value)
    for i, z in enumerate(actual):
        if not min(c[i], d[i]) <= z <= max(c[i], d[i]):
            raise _Failure(ctx, "INTERVAL", AXES[i], got=z, endpoints=(c[i], d[i]))
    for i, z in enumerate(actual):
        used = abs(z - c[i]) * factors[i]
        if used > scaled:
            raise _Failure(ctx, "ACCELERATION", AXES[i], used=used, limit=scaled)
    for i, z in enumerate(actual):
        if z != d[i]:
            near = z + (1 if d[i] > z else -1)
            needed = abs(near - c[i]) * factors[i]
            if needed <= scaled:
                raise _Failure(ctx, "NEIGHBOR", AXES[i], needed=needed, limit=scaled)


def _compare(ctx, inputs, counts, compare):
    """Điểm so chung cho action và phép chiếu, kể cả dữ liệu cố ý sai."""
    ctx["stage"] = "compare"
    counts["comparison_attempted"] += 1
    try:
        compare(ctx["actual"], ctx["expected"], case=ctx["case"],
                inputs=inputs, target=ctx["d"])
    except AssertionError as exc:
        reason = str(exc).partition(" ")[0]
        if reason not in ("SHAPE", "CODE_MISMATCH"):
            raise
        axis = next((a for a in AXES if f"axis='{a}'" in str(exc)), "vector")
        counts["mismatched"] += 1
        raise _Failure(ctx, reason, axis, exception=type(exc).__name__) from exc
    counts["matched"] += 1


def _evaluate(inputs, case, *, encode, source, reference, compare=oracle.compare,
              counts=None, seed=None, index=None, progress=None):
    if counts is None:
        counts = _STATS.get()
    c, d, n = (None, None, None) if encode else inputs
    ctx = dict(case=case, seed=seed, index=index, c=c, d=d, n=n,
               action=inputs if encode else None, expected=None, codes=None,
               actual=None, payload_bits=None, stage="oracle")
    if progress is not None:
        progress["current"] = ctx
    try:
        if encode:
            ctx["action_bits"] = struct.pack(">ddd", *inputs).hex()
        args = (inputs,) if encode else inputs
        expected = ctx["expected"] = reference(*args)
        if (type(expected) is not tuple or len(expected) != 3
                or any(type(z) is not int for z in expected)):
            raise ValueError("ORACLE_SHAPE")
        counts["valid"] += 1
        if encode:
            ctx["stage"] = "encode"
            result = ctx["actual"] = source(*args)
        else:
            ctx["stage"] = "project"
            result = source(*args)
            ctx["codes"] = result.codes
            ctx["stage"] = "pack"
            payload = q.pack_codes(result.codes)
            ctx["payload_bits"] = struct.pack(">ddd", *payload).hex()
            ctx["stage"] = "unpack"
            ctx["actual"] = q.unpack_payload(payload)
        _compare(ctx, inputs, counts, compare)
        if not encode:
            ctx["stage"] = "postcheck"
            _postcheck(ctx, result, payload)
    except _Failure:
        if ctx["stage"] == "postcheck":
            counts["postcheck_failed"] += 1
        raise
    except Exception as exc:
        key = {"oracle": "oracle_error", "compare": "comparison_error",
               "postcheck": "postcheck_failed"}.get(ctx["stage"])
        if key is None:
            key = "rejected" if isinstance(exc, q.Rejected) else "precheck_error"
        counts[key] += 1
        reason = exc.reason if isinstance(exc, q.Rejected) else str(exc)
        raise _Failure(ctx, reason, exception=type(exc).__name__) from exc
    counts["passed"] += 1
    return result


def _encoded(action, case, *, source=q.encode_action, **options):
    return _evaluate(action, case, encode=True, source=source,
                     reference=oracle.encode, **options)


def _check(c, d, n, case, *, source=q.project_codes, reference=oracle.project, **options):
    return _evaluate((c, d, n), case, encode=False, source=source,
                     reference=reference, **options)


def test_q01_filter_and_source(capsys):
    with capsys.disabled():
        print("Q01", sys.executable, sys.version, pytest.__version__, q.__file__, oracle.__file__)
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
    assert _STATS.get()["passed"] == 36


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
                _STATS.get()["round_trip"] += 1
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


def _flipped_codes():
    raw = bytearray(struct.pack(">ddd", *q.pack_codes((1, -2, 3))))
    raw[0] ^= 0x80
    return q.unpack_payload(struct.unpack(">ddd", raw))


def test_q03_valid_bit_change():
    assert _flipped_codes() == (-1, -2, 3)
    _STATS.get()["valid_bit_change"] += 1


def _checked_proposal(previous, at, target, case, *, index=None,
                      propose=q.propose_sample, counts=None):
    """Kiểm chính Projection trả về. Không tính lại bằng project_codes."""
    start, elapsed = previous.codes, at - previous.decision_ns
    sequence = previous.sequence + 1
    proposal = propose(previous, KEY, at, target)
    assert type(proposal) is q.Proposal and proposal.identity == KEY
    assert type(proposal.sequence) is int and proposal.sequence == sequence
    assert type(proposal.decision_ns) is int and proposal.decision_ns == at
    projection = proposal.projection
    assert type(projection) is q.Projection
    checked = _check(start, target, elapsed, case, index=index, counts=counts,
                     source=lambda c, d, n: projection)
    assert checked is projection
    return proposal


@pytest.mark.parametrize("fault,reason", [
    ("budget", "BUDGET"), ("time", "ELAPSED_NS"), ("both", "ELAPSED_NS"),
])
@pytest.mark.parametrize("n", [1, 2])
def test_q04_proposal_metadata(n, fault, reason):
    if n == 1:
        previous, at = q.Sample(KEY, 1, MAX_NS - 1, ZERO), MAX_NS
        expected = q.Projection((2, 2, 4), (2, 2, 4), 1)
    else:
        previous, at = _restore_fixture()[0], DT + 2
        expected = q.Projection((5, 2, 11), (4, 4, 8), 2)
    control = _checked_proposal(previous, at, LIMIT, "Q04-proposal-control")
    assert control.projection == expected

    def faulty(sample, identity, timestamp, target):
        original = q.propose_sample(sample, identity, timestamp, target)
        p = original.projection
        if fault in ("budget", "both"):
            p = replace(p, budget=ZERO)
        if fault in ("time", "both"):
            p = replace(p, elapsed_ns=0)
        return replace(original, projection=p)

    counts = Counter()
    source = Mock(wraps=faulty)
    with pytest.raises(_Failure) as err:
        _checked_proposal(previous, at, LIMIT, "Q04-proposal-fault",
                          propose=source, counts=counts)
    source.assert_called_once_with(previous, KEY, at, LIMIT)
    info = err.value.info
    assert (info["stage"], info["reason"], info["n"]) == ("postcheck", reason, n)
    assert info["actual"] == info["expected"] == expected.codes
    axis, want = ("x", expected.budget[0]) if fault == "budget" else ("vector", n)
    assert (info["axis"], info["want"], info["got"]) == (axis, want, 0)
    assert counts == Counter(valid=1, comparison_attempted=1, matched=1, postcheck_failed=1)
    _STATS.get()["caught_" + fault] += 1


def test_q04_ns_and_width():
    for bad in (-1, 0, MAX_NS + 1):
        _reject("TIME", q.project_codes, ZERO, LIMIT, bad)
    for bad in (True, 1.0):
        _reject("TYPE", q.project_codes, ZERO, LIMIT, bad)
    assert _check(ZERO, LIMIT, 1, "Q04").budget == (2, 2, 4)
    assert _check(ZERO, LIMIT, DT, "Q04").budget == (42_949_672, 42_949_672, 85_899_345)
    assert _check(ZERO, LIMIT, MAX_NS, "Q04").budget == (
        19_807_040_628_566_084_396, 19_807_040_628_566_084_396, 39_614_081_257_132_168_792)
    for n in (2, 23_259_951, 2**31 - 1, 2**31):
        _check(ZERO, LIMIT, n, "Q04")
    for center in (DT, 1_000_000_000, 800_000_000, 1_600_000_000):
        for n in (center - 1, center, center + 1):
            _check(tuple(-k for k in LIMIT), LIMIT, n, "Q04")
    prev = q.Sample(KEY, 1, MAX_NS - 1, ZERO)
    proposal = _checked_proposal(prev, MAX_NS, LIMIT, "Q04")
    assert proposal.projection == q.Projection((2, 2, 4), (2, 2, 4), 1)
    for t in (-1, MAX_NS - 2, MAX_NS - 1, MAX_NS + 1):
        _reject_state("TIME", q.propose_sample, prev, KEY, t, LIMIT)
    _reject_state("TYPE", q.propose_sample, prev, KEY, True, LIMIT)
    _reject_state("TIME", q.propose_sample, replace(prev, decision_ns=-1), KEY, 2, LIMIT)


@pytest.mark.parametrize("axis", range(3))
@pytest.mark.parametrize("n", (1, MAX_NS))
def test_q04_budget_diagnostic(axis, n):
    p = _check(ZERO, LIMIT, n, "Q04-control")
    values = list(p.budget)
    values[axis] = MAX_NS if n == MAX_NS else values[axis] + 1
    counts = Counter()
    with pytest.raises(_Failure) as err:
        _check(ZERO, LIMIT, n, "Q04-fault", counts=counts,
               source=_alter(budget=tuple(values)))
    info = err.value.info
    assert (info["stage"], info["reason"], info["axis"]) == ("postcheck", "BUDGET", AXES[axis])
    assert info["expected"] == info["actual"] == p.codes
    assert (info["want"], info["got"]) == (p.budget[axis], values[axis])
    assert counts == Counter(valid=1, comparison_attempted=1, matched=1, postcheck_failed=1)
    _STATS.get()["caught_budget"] += 1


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
        proposal = _checked_proposal(sample, idx * DT, target, "Q06", index=idx-1)
        assert proposal.sequence == idx and proposal.decision_ns == idx * DT
        assert proposal.projection == _check(sample.codes, target, DT, "Q06-direct", index=idx-1)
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


def _fixture_digest(sequence):
    # Mốc tin cậy tính từ dữ liệu cố định độc lập với hàm sample_digest.
    raw = (b'["mecanum.local_training/v2","S2A_Q32_NEAREST_INWARD_V1",'
           b'"B2_LOCAL_TRAINING_S2A_G1_V1","' + b'a'*64 +
           b'",7,"session-A","boot-A","steady","seg-A",3,9,20000000,1,-2,3]')
    assert sequence in (8, 9)
    if sequence == 8:
        raw = raw.replace(b',3,9,20000000,', b',3,8,20000000,')
    return sha256(raw).hexdigest()


def _restore_fixture():
    digest = _fixture_digest(9)
    evidence = q.RestoreEvidence(
        KEY, 9, DT, (1, -2, 3), digest, DT + 1,
        pending=False, closed=False, revoked=False, reset=False, restarted=False)
    return q.Sample(KEY, 9, DT, (1, -2, 3)), digest, evidence


def _reject_state(reason, function, *args):
    """Mỗi ca dùng bản riêng, kể cả Segment lồng trong sample và evidence."""
    isolated = deepcopy(args)
    before = deepcopy(isolated)
    with pytest.raises(q.Rejected) as exc:
        function(*isolated)
    # So cả biểu diễn để không cho True/1 và False/0 bằng nhau.
    if isolated != before or repr(isolated) != repr(before):
        raise AssertionError("INPUT_CHANGED", function.__name__, before, isolated)
    assert exc.value.reason == reason
    _STATS.get()["rejected_" + reason] += 1


def _restored(sample, digest, evidence):
    inputs = deepcopy((sample, digest, evidence))
    restored = q.validate_restore(*inputs)
    assert inputs == (sample, digest, evidence) and restored == sample
    assert repr(inputs) == repr((sample, digest, evidence)) and repr(restored) == repr(sample)
    return restored


@pytest.mark.parametrize("field", ["sample", "evidence", "identity"])
def test_q07_rejection_isolation(field):
    sample, digest, evidence = _restore_fixture()

    def mutate(record, checksum, proof):
        # Chỉ làm hỏng bản sao của ca âm, không thay đổi M hoặc O.
        if field == "sample":
            object.__setattr__(record, "sequence", 8)
        elif field == "evidence":
            object.__setattr__(proof, "pending", 0)
        else:
            object.__setattr__(proof.identity, "generation", 4)
        raise q.Rejected("INTEGRITY")

    with pytest.raises(AssertionError, match="INPUT_CHANGED"):
        _reject_state("INTEGRITY", mutate, sample, digest, evidence)
    assert sample.sequence == 9 and evidence.pending is False
    assert sample.identity.generation == evidence.identity.generation == KEY.generation == 3
    assert (sample, digest, evidence) == _restore_fixture()
    _STATS.get()["caught_change_" + field] += 1


def test_q07_restore():
    sample, digest, evidence = _restore_fixture()
    assert q.sample_digest(sample) == digest
    restored = _restored(sample, digest, evidence)
    assert restored == sample
    with pytest.raises(FrozenInstanceError):
        restored.sequence = 11
    proposal = _checked_proposal(restored, DT + 2, LIMIT, "Q07-restored")
    direct = _checked_proposal(sample, DT + 2, LIMIT, "Q07-direct")
    assert proposal == direct
    assert proposal.projection == q.Projection((5, 2, 11), (4, 4, 8), 2)
    assert proposal.projection.codes == oracle.project((1, -2, 3), LIMIT, 2) == (5, 2, 11)
    _STATS.get()["restore_continuation"] += 1
    for now in (DT, MAX_NS):
        assert _restored(sample, digest, replace(evidence, now_ns=now)) == sample
        _STATS.get()["restore_time"] += 1
    wrong = "0" * 64
    assert wrong != digest
    _reject_state("INTEGRITY", q.validate_restore, sample, wrong,
                  replace(evidence, expected_digest=wrong))
    flipped = replace(sample, codes=_flipped_codes())
    assert flipped.codes == (-1, -2, 3)
    _reject_state("INTEGRITY", q.validate_restore, flipped, digest,
                  replace(evidence, last_codes=flipped.codes))
    _reject_state("RECORD", q.propose_sample, proposal, KEY, DT+3, ZERO)
    _reject_state("ANCHOR", q.propose_sample, replace(sample, sequence=0), KEY, DT+3, ZERO)
    _reject_state("COUNTER", q.propose_sample, replace(sample, sequence=2**64-1), KEY, DT+3, ZERO)
    _reject_state("EVIDENCE", q.validate_restore, sample, digest, None)
    for field, value in (
        ("schema", "v1"), ("numeric_id", "other"), ("profile", "other"),
        ("config_hash", "b"*64), ("instance", 8), ("session", "session-B"),
        ("boot", "boot-B"), ("clock", "other"), ("segment", "seg-B"),
        ("generation", 4),
    ):
        key = replace(KEY, **{field: value})
        _reject_state("IDENTITY", q.validate_restore, sample, digest, replace(evidence, identity=key))
        _reject_state("IDENTITY", q.propose_sample, sample, key, DT+3, ZERO)
    for field in ("pending", "closed", "revoked", "reset", "restarted"):
        _reject_state("INACTIVE", q.validate_restore, sample, digest, replace(evidence, **{field: True}))
    for field, value, reason in (
        ("watermark", None, "TYPE"), ("watermark", True, "TYPE"),
        ("watermark", 10, "WATERMARK"), ("last_ns", DT-1, "TIME"),
        ("now_ns", -1, "TIME"), ("now_ns", MAX_NS+1, "TIME"), ("now_ns", True, "TYPE"),
        ("now_ns", DT-1, "TIME"), ("last_codes", (2, -2, 3), "INTEGRITY"),
        ("expected_digest", "0"*64, "INTEGRITY"), ("pending", 0, "INACTIVE"),
    ):
        _reject_state(reason, q.validate_restore, sample, digest, replace(evidence, **{field: value}))
    _reject_state("INTEGRITY", q.validate_restore, sample, "0"*64, evidence)
    # Một mã mới vẫn hợp lệ trên lưới nhưng không phải mã đã chốt.
    changed = replace(sample, codes=(0, -2, 3))
    _reject_state("INTEGRITY", q.validate_restore, changed, digest, evidence)
    _reject_state("INTEGRITY", q.validate_restore, changed, digest,
                  replace(evidence, last_codes=changed.codes))
    _reject_state("TYPE", q.validate_restore, replace(sample, sequence=True), digest, evidence)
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


_TOTALS = ("generated", "duplicates", "valid", "oracle_error", "rejected",
           "precheck_error", "comparison_attempted", "matched", "mismatched",
           "comparison_error", "postcheck_failed", "passed")


def _balanced(t):
    return (t["generated"] == t["valid"] + t["oracle_error"]
            and t["valid"] == t["rejected"] + t["precheck_error"] + t["comparison_attempted"]
            and t["comparison_attempted"] == t["matched"] + t["mismatched"] + t["comparison_error"]
            and t["matched"] == t["passed"] + t["postcheck_failed"]
            and t["unique"] == t["generated"] - t["duplicates"])


def _series(vectors, counts, case, *, seed=None, inject=None, progress=None):
    seen = set()
    if progress is None:
        progress = {}
    counts.update(dict.fromkeys(_TOTALS, 0))
    try:
        for i, vector in enumerate(vectors):
            progress["current"] = dict(index=i, stage="input")
            counts["generated"] += 1
            if vector in seen:
                counts["duplicates"] += 1
            seen.add(vector)
            options = inject.get(i, {}) if inject else {}
            _check(*vector, case, counts=counts, seed=seed, index=i,
                   progress=progress, **options)
            progress["current"] = dict(index=i+1, stage="generate")
    finally:
        counts["unique"] = len(seen)


def _run_vectors(vectors, capsys, *, total=4096, inject=None, write=print, case="Q08"):
    counts = Counter()
    progress = {"current": dict(index=0, stage="generate")}
    primary = None
    try:
        _series(vectors, counts, case, seed=SEED, inject=inject, progress=progress)
        assert _balanced(counts)
        assert all(counts[k] == 0 for k in ("oracle_error", "rejected", "precheck_error",
                                            "mismatched", "comparison_error", "postcheck_failed"))
        assert counts["generated"] == counts["valid"] == total
        assert counts["comparison_attempted"] == counts["matched"] == counts["passed"] == total
    except BaseException as exc:
        # Bao gồm KeyboardInterrupt. Không biến ngắt thành lỗi thuật toán.
        primary = exc
        raise
    finally:
        record = dict(case=case, python=sys.version, seed=SEED, counts=dict(counts),
                      balanced=_balanced(counts), status="complete" if primary is None else "INCOMPLETE")
        if primary is not None:
            current = progress["current"]
            record["progress"] = dict(current, missing=_missing(current))
            primary.q32_partial = record
        _emit(capsys, record, primary=primary, write=write)


def test_q08_deterministic_vectors(capsys):
    _run_vectors(_vectors(), capsys)


@pytest.mark.parametrize("fault", ["log", "mismatch", "interrupt", "interrupt_log"])
def test_q08_evidence_failure(capsys, fault):
    # Dữ liệu và lỗi dựng riêng. Không gửi tín hiệu và không đóng stdout.
    pipe = BrokenPipeError("Q08")
    writer = Mock(side_effect=None if fault == "interrupt" else pipe)
    vectors = [(ZERO, LIMIT, 2), _VECTOR]
    case = "Q08-report-unit"
    if fault == "log":
        with pytest.raises(AssertionError, match="INCOMPLETE") as err:
            _run_vectors(vectors, capsys, total=2, write=writer, case=case)
        assert err.value.__cause__ is pipe and err.value.args[1]["status"] == "INCOMPLETE"
    else:
        interrupt = KeyboardInterrupt("Q08")
        mismatch = fault == "mismatch"
        source = _alter(codes=(2, -2, 3)) if mismatch else Mock(side_effect=interrupt)
        with pytest.raises(_Failure if mismatch else KeyboardInterrupt) as err:
            _run_vectors(vectors, capsys, total=2, inject={1: dict(source=source)},
                         write=writer, case=case)
        primary = err.value
        partial = primary.q32_partial
        assert partial["case"] == case and partial["status"] == "INCOMPLETE"
        assert partial["progress"]["index"] == 1 and partial["counts"]["passed"] == 1
        assert partial["counts"]["generated"] == 2
        if mismatch:
            assert (primary.info["reason"], primary.info["axis"]) == ("CODE_MISMATCH", "yaw")
            assert partial["progress"]["stage"] == "compare"
            assert type(primary.__cause__) is AssertionError
        else:
            assert primary is interrupt and not partial["balanced"]
            assert partial["progress"]["stage"] == "project"
            assert "actual" in partial["progress"]["missing"]
        if fault != "interrupt":
            assert primary.q32_output_error == "BrokenPipeError"
        assert writer.call_args.args[0] is partial
    writer.assert_called_once()
    _STATS.get()["caught_" + fault] += 1


def test_q08_fixed_edges():
    negative = tuple(-x for x in LIMIT)
    inner = (1000, -2000, 3000)
    pairs = ((LIMIT, negative), (negative, LIMIT), (inner, tuple(-x for x in inner)))
    for i, (c, d) in enumerate(pairs):
        for n in (1, 128):
            p = _check(c, d, n, "Q08-fixed", index=2*i + int(n == 128))
            if n == 1 and i < 2:
                nominal = (1_073_741_822, 858_993_457, 3_435_973_832)
                assert p.codes == tuple((1 - 2*i) * k for k in nominal)
    assert _STATS.get()["passed"] == 6


_DESIRED = (100, -70, 300)
_VECTOR = (ZERO, _DESIRED, 1)
_GOOD = (2, -2, 4)


def _alter(**changes):
    # Chỉ thay dữ liệu đầu ra của phép chiếu, giữ nguyên đường truyền.
    def project(c, d, n):
        return replace(q.project_codes(c, d, n), **changes)
    return project


@pytest.mark.parametrize("index,options,stage,reason,axis,key", [
    (0, dict(source=_alter(codes=(3, -2, 4))), "compare", "CODE_MISMATCH", "x", "mismatched"),
    (3, dict(source=_alter(codes=(2, -2, 3))), "compare", "CODE_MISMATCH", "yaw", "mismatched"),
    (3, dict(reference=Mock(side_effect=ValueError("INPUT"))), "oracle", "INPUT",
     "vector", "oracle_error"),
    (3, dict(reference=Mock(return_value=(2, -2))), "oracle", "ORACLE_SHAPE",
     "vector", "oracle_error"),
    (3, dict(source=Mock(side_effect=q.Rejected("RANGE"))), "project", "RANGE",
     "vector", "rejected"),
    (3, dict(source=Mock(side_effect=RuntimeError("SOURCE"))), "project", "SOURCE",
     "vector", "precheck_error"),
    (3, dict(compare=Mock(side_effect=RuntimeError("COMPARE"))), "compare", "COMPARE",
     "vector", "comparison_error"),
    (3, dict(source=_alter(elapsed_ns=2)), "postcheck", "ELAPSED_NS",
     "vector", "postcheck_failed"),
])
def test_q08_first_failure(index, options, stage, reason, axis, key):
    counts = Counter()
    vectors = [(ZERO, _DESIRED, n) for n in (2, 3, 4)]
    vectors = vectors[:index] + [_VECTOR, (ZERO, LIMIT, 5)]
    with pytest.raises(_Failure) as err:
        _series(vectors, counts, "Q08-fault", seed=SEED, inject={index: options})
    info = err.value.info
    assert (info["seed"], info["index"], info["case"]) == (SEED, index, "Q08-fault")
    assert (info["c"], info["d"], info["n"]) == _VECTOR
    assert (info["stage"], info["reason"], info["axis"]) == (stage, reason, axis)
    if stage == "oracle":
        assert info["expected"] == ((2, -2) if reason == "ORACLE_SHAPE" else None)
        assert "actual" in info["missing"] and "codes" in info["missing"]
    else:
        assert info["expected"] == _GOOD
    if key == "mismatched":
        assert info["actual"] == ((3, -2, 4) if index == 0 else (2, -2, 3))
        assert info["neighbor"] == 4
    elif key == "postcheck_failed":
        assert (info["want"], info["got"], info["actual"]) == (1, 2, _GOOD)
    else:
        assert info["actual"] == (_GOOD if stage == "compare" else None)
    expected = Counter(generated=index+1, unique=index+1, valid=index+(stage != "oracle"),
                       comparison_attempted=index+(stage in ("compare", "postcheck")),
                       matched=index+(stage == "postcheck"), passed=index)
    expected[key] += 1
    assert counts == expected and _balanced(counts)
    _STATS.get()["caught_" + key] += 1


def test_q08_duplicate_is_checked():
    counts = _STATS.get()
    _series([_VECTOR, (ZERO, LIMIT, 2), (LIMIT, ZERO, 1), _VECTOR], counts, "Q08-repeat")
    assert _balanced(counts)
    assert counts["passed"] == counts["generated"] == 4
    assert counts["duplicates"] == 1 and counts["unique"] == 3


@pytest.mark.parametrize("reason,x,near", [
    ("ROUND_TRIP", 2, 3), ("PAYLOAD_BITS", 2, 3), ("INTERVAL", -1, 0),
    ("ACCELERATION", 3, 4), ("NEIGHBOR", 1, 2),
])
def test_q08_postcheck_diagnostics(reason, x, near):
    # Các vi phạm này thường bị chặn sớm hơn. Chỉ kiểm riêng hậu điều kiện.
    actual = (x, -2, 4)
    codes = (1, -2, 4) if reason == "ROUND_TRIP" else actual
    payload = q.pack_codes((0, -2, 4) if reason == "PAYLOAD_BITS" else actual)
    ctx = dict(stage="postcheck", case="Q08-unit", seed=SEED, index=0,
               c=ZERO, d=_DESIRED, n=1, codes=codes, expected=_GOOD, actual=actual,
               payload_bits=struct.pack(">ddd", *payload).hex())
    with pytest.raises(_Failure) as err:
        _postcheck(ctx, q.Projection(codes, (2, 2, 4), 1), payload)
    info = err.value.info
    assert ctx.items() <= info.items()
    if reason in ("ROUND_TRIP", "PAYLOAD_BITS"):
        assert info["want"] != info["got"]
    assert (info["reason"], info["axis"], info["neighbor"]) == (reason, "x", near)
    if reason == "ACCELERATION":
        assert info["used"] > info["limit"]
    if reason == "NEIGHBOR":
        assert info["needed"] <= info["limit"]
    _STATS.get()[reason] += 1


def test_q08_shape_diagnostic():
    counts = _STATS.get()
    with pytest.raises(_Failure) as err:
        _encoded((0.0,)*3, "Q08-shape", source=lambda action: (0, 0))
    info = err.value.info
    assert (info["stage"], info["reason"], info["axis"]) == ("compare", "SHAPE", "vector")
    assert info["expected"] == ZERO and info["actual"] == (0, 0)
    assert counts["mismatched"] == counts["comparison_attempted"] == 1
    counts["caught_shape"] += 1


@pytest.mark.parametrize("name,wrong,near", [
    ("over", (3, -2, 4), 4), ("short", (1, -2, 4), 2),
    ("swap", (-2, 2, 4), -1), ("tie", (1, 0, 0), None),
])
def test_q09_oracle_sensitivity(name, wrong, near):
    case = "Q09-" + name
    if name == "tie":
        inputs = (2.0**-31, 0.0, 0.0)
        check, args, good, target = _encoded, (inputs,), ZERO, None
        source = Mock(return_value=wrong)
        assert _encoded(inputs, case) == good
    else:
        inputs = args = _VECTOR
        check, good, target = _check, _GOOD, _DESIRED
        source = Mock(wraps=_alter(codes=wrong))
        assert _check(*args, case).codes == good

    # Ghi cả hai đối số thực sự đến bộ so. Chỉ O được quyền kết luận sai mã.
    spy = Mock(wraps=oracle.compare)
    negative = Counter()
    with pytest.raises(_Failure) as err:
        check(*args, case, source=source, compare=spy, counts=negative)
    source.assert_called_once_with(*args)
    spy.assert_called_once_with(wrong, good, case=case, inputs=inputs, target=target)
    cause = err.value.__cause__
    assert type(cause) is AssertionError and str(cause).startswith("CODE_MISMATCH ")
    info = err.value.info
    assert (info["stage"], info["reason"], info["axis"]) == ("compare", "CODE_MISMATCH", "x")
    assert (info["actual"], info["expected"], info["neighbor"]) == (wrong, good, near)
    assert negative == Counter(valid=1, comparison_attempted=1, mismatched=1)
    assert _STATS.get()["passed"] == 1
    _STATS.get()["caught_" + name] += 1


def test_q09_stale_restore():
    sample, digest, evidence = _restore_fixture()
    assert _restored(sample, digest, evidence) == sample
    _STATS.get()["restore_control"] += 1
    old = replace(sample, sequence=8, decision_ns=DT-1)
    _reject_state("WATERMARK", q.validate_restore, old, q.sample_digest(old), evidence)
    # Cô lập watermark. Thời điểm, mã và cả hai digest đều khớp bản số 8.
    stale = replace(sample, sequence=8)
    old_digest = _fixture_digest(8)
    assert q.sample_digest(stale) == old_digest != digest
    _reject_state("WATERMARK", q.validate_restore, stale, old_digest,
                  replace(evidence, expected_digest=old_digest))
    assert sample == _restore_fixture()[0]
