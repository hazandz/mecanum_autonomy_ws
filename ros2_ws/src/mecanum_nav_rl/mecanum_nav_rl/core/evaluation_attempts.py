"""EVAL-001 · Đối soát lượt thử đã ghi nhận. Không đọc dữ liệu hoặc cấp quyền chạy."""

from collections import defaultdict
from dataclasses import dataclass
from enum import Enum
from hashlib import sha256
import json
from math import isfinite, log, sqrt
import re
from statistics import fmean, stdev


class Controller(Enum):
    DWB = "NAV2_BASELINE"
    HYBRID = "HYBRID_AI_LOCAL"


class Outcome(Enum):
    COLLISION = "collision_contact"
    GOAL = "goal_reached"
    CONTROLLER_FAILURE = "controller_failure"
    OUT = "out_of_bounds"
    STUCK = "stuck"
    TIMEOUT = "timeout"
    INFRA = "infrastructure_failure"


def _id(value):
    return type(value) is str and bool(value.strip())


def _hash(value):
    return type(value) is str and re.fullmatch("[0-9a-f]{64}", value) is not None


def _uint(value):
    return type(value) is int and value >= 0


@dataclass(frozen=True, slots=True)
class Pins:
    acceptance: str
    scorer: str
    manifest: str
    dwb_config: str
    hybrid_config: str
    models_and_normalizers: str
    pairing: str

    def __post_init__(self):
        if not all(_hash(v) for v in (self.acceptance, self.scorer, self.manifest,
                                      self.dwb_config, self.hybrid_config,
                                      self.models_and_normalizers, self.pairing)):
            raise ValueError("Thiếu hoặc sai mã băm")
        if self.dwb_config == self.hybrid_config:
            raise ValueError("Hai mode phải có cấu hình riêng")


def check_preregistration(*, approved: Pins, observed: Pins, signature_verified: bool,
                          approved_ns: int, first_access_ns: int, resolved: bool,
                          dwb_final: bool, hybrid_final: bool, normalizer_frozen: bool,
                          development_families: frozenset[str],
                          evaluation_families: frozenset[str], planned: dict) -> None:
    """Kiểm cả nội dung kế hoạch. Xác thực chữ ký thật thuộc bên ngoài."""
    if type(approved) is not Pins or type(observed) is not Pins or approved != observed:
        raise ValueError("Hồ sơ không khớp")
    if not (_uint(approved_ns) and _uint(first_access_ns) and approved_ns < first_access_ns):
        raise ValueError("Phê duyệt không có trước lần truy cập đầu")
    if not all(flag is True for flag in (signature_verified, resolved, dwb_final,
                                         hybrid_final, normalizer_frozen)):
        raise ValueError("Chưa đủ điều kiện đối chiếu")
    if pairing_digest(planned, development_families, evaluation_families) != approved.pairing:
        raise ValueError("Sai mã băm kế hoạch ghép cặp")

    # Cấu trúc khối chỉ phụ thuộc kế hoạch đã ghim, phải kiểm trước khi đọc lượt.
    blocks = defaultdict(set)
    for cell in planned:
        blocks[cell.training_seed].add(_block_key(cell))
    dimensions = next(iter(blocks.values()))
    if len(blocks) < 3 or any(block != dimensions for block in blocks.values()):
        raise ValueError("Cần tối thiểu ba khối seed cân bằng")


def _block_key(cell):
    return cell.family, cell.scenario, cell.evaluation_seed, cell.replicate


def pairing_digest(planned, development_families, evaluation_families):
    """Dạng chuẩn v1 cho hàm thuần. Không tự cấp quyền phê duyệt kế hoạch."""
    if (type(planned) is not dict or not planned
            or any(type(cell) is not Cell or not _hash(h) for cell, h in planned.items())):
        raise ValueError("Thiếu kế hoạch ghép cặp")
    for group in (development_families, evaluation_families):
        if type(group) is not frozenset or not group or not all(map(_id, group)):
            raise ValueError("Thiếu họ kịch bản")
    if not development_families.isdisjoint(evaluation_families):
        raise ValueError("Rò họ kịch bản")
    if {c.family for c in planned} != evaluation_families:
        raise ValueError("Sai danh sách họ đánh giá")
    rows = sorted((c.training_seed, c.family, c.scenario, c.evaluation_seed, c.replicate, h)
                  for c, h in planned.items())
    body = ["pairing-v1", sorted(development_families), sorted(evaluation_families), rows]
    return sha256(json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode("utf-8")).hexdigest()


@dataclass(frozen=True, slots=True)
class Cell:
    """Khối seed của Hybrid cũng định danh lần chạy DWB ghép cặp độc lập."""

    training_seed: int
    family: str
    scenario: str
    evaluation_seed: int
    replicate: int

    def __post_init__(self):
        if (not _id(self.family) or not _id(self.scenario)
                or not all(map(_uint, (self.training_seed, self.evaluation_seed, self.replicate)))):
            raise ValueError("Ô đánh giá không hợp lệ")


@dataclass(frozen=True, slots=True)
class Attempt:
    """Một episode thật sự bắt đầu. Chấm lại cùng log giữ nguyên ID."""

    attempt_id: str
    cell: Cell
    controller: Controller
    conditions_hash: str
    config_hash: str
    started_ns: int
    events: frozenset[Outcome]
    result_verified: bool
    infrastructure_error: bool
    collision: bool | None
    intervention: bool | None
    shortest_m: float
    path_m: float | None
    # Băm log gốc, hoặc biên nhận khởi động riêng nếu hạ tầng mất log.
    # Không băm lại nhãn chấm điểm, ID tự gán hay vị trí trong bảng.
    evidence_hash: str
    parent_id: str | None = None

    def __post_init__(self):
        if (not _hash(self.evidence_hash) or not _id(self.attempt_id) or type(self.cell) is not Cell
                or type(self.controller) is not Controller or not _uint(self.started_ns)
                or not _hash(self.conditions_hash) or not _hash(self.config_hash)
                or (self.parent_id is not None and not _id(self.parent_id))):
            raise ValueError("Sai định danh hoặc cấu hình lượt")
        if (type(self.result_verified) is not bool or type(self.infrastructure_error) is not bool
                or any(v is not None and type(v) is not bool for v in (self.collision, self.intervention))
                or type(self.events) is not frozenset
                or any(type(v) is not Outcome or v is Outcome.INFRA for v in self.events)):
            raise ValueError("Cờ sự kiện không hợp lệ")
        if (self.result_verified and {Outcome.GOAL, Outcome.CONTROLLER_FAILURE} <= self.events
                and Outcome.COLLISION not in self.events):
            raise ValueError("Cần phân định đạt đích và thất bại controller")
        if self.result_verified and not self.events:
            raise ValueError("Thiếu kết quả cuối")
        if not self.result_verified and not self.infrastructure_error:
            raise ValueError("Lượt chưa phân loại")
        if ((Outcome.COLLISION in self.events) != (self.collision is True)
                or (self.result_verified and self.collision is None)):
            raise ValueError("Sự kiện va chạm không nhất quán")
        if type(self.shortest_m) is not float or not isfinite(self.shortest_m) or self.shortest_m <= 0:
            raise ValueError("Đường chuẩn không hợp lệ")
        if self.path_m is not None and (type(self.path_m) is not float
                                        or not isfinite(self.path_m) or self.path_m < 0):
            raise ValueError("Quãng đường không hợp lệ")
        if self.outcome is Outcome.GOAL and (self.path_m is None or self.path_m == 0):
            raise ValueError("Thiếu quãng đường của lượt thành công")

    @property
    def outcome(self):
        # GOAL chỉ do bộ xác minh MissionGoal đã xét đủ thời gian dừng cấp.
        if not self.result_verified:
            return Outcome.INFRA
        return next(event for event in Outcome if event in self.events)


@dataclass(frozen=True, slots=True)
class Summary:
    attempted: int
    valid: int
    successes: int
    infrastructure_failures: int
    policy_success: float | None
    end_to_end_success: float | None
    infrastructure_rate: float | None
    spl: float | None
    timeout_rate: float | None
    stuck_rate: float | None
    out_of_bounds_rate: float | None
    collision_bounds: tuple[float, float] | None
    intervention_bounds: tuple[float, float] | None
    auxiliary_errors: int


def _index(attempts):
    records = {}
    sources = set()
    for row in attempts:
        if type(row) is not Attempt or row.attempt_id in records:
            raise ValueError("Sai kiểu hoặc trùng ID lượt")
        if row.evidence_hash in sources:
            raise ValueError("Dùng lại bằng chứng gốc cho nhiều lượt")
        sources.add(row.evidence_hash)
        records[row.attempt_id] = row
    originals = set()
    for row in records.values():
        if row.parent_id is None:
            key = row.cell, row.controller
            if key in originals:
                raise ValueError("Nhiều lượt gốc cho cùng một vế")
            originals.add(key)
        else:
            parent = records.get(row.parent_id)
            if (parent is None or parent.started_ns >= row.started_ns
                    or parent.cell != row.cell or parent.controller != row.controller
                    or parent.config_hash != row.config_hash or parent.conditions_hash != row.conditions_hash
                    or parent.shortest_m != row.shortest_m):
                raise ValueError("Sai liên kết chạy lại")
    return tuple(records.values())


def summarize(attempts, *, controller: Controller, include_retries: bool) -> Summary:
    if type(controller) is not Controller or type(include_retries) is not bool:
        raise ValueError("Phải chọn controller và phạm vi lượt")
    rows = [r for r in _index(attempts) if r.controller is controller
            and (include_retries or r.parent_id is None)]
    if len({row.config_hash for row in rows}) > 1:
        raise ValueError("Không tổng hợp chung nhiều cấu hình của một controller")
    a = len(rows)
    outcomes = [r.outcome for r in rows]
    i = outcomes.count(Outcome.INFRA)
    v = a - i
    s = outcomes.count(Outcome.GOAL)

    def bounds(values):
        yes = values.count(True)
        return (yes/a, (yes + values.count(None))/a) if a else None

    def rate(event):
        return outcomes.count(event)/v if v else None

    efficiency = sum(r.shortest_m / max(r.shortest_m, r.path_m)
                     for r in rows if r.outcome is Outcome.GOAL)
    return Summary(a, v, s, i, s/v if v else None, s/a if a else None, i/a if a else None,
                   efficiency/v if v else None, rate(Outcome.TIMEOUT), rate(Outcome.STUCK),
                   rate(Outcome.OUT), bounds([r.collision for r in rows]),
                   bounds([r.intervention for r in rows]),
                   sum(r.infrastructure_error and r.result_verified for r in rows))


@dataclass(frozen=True, slots=True)
class Comparison:
    by_seed: tuple[tuple[int, float], ...]
    delta: float
    sample_std: float
    interval95: tuple[float, float]


def paired_comparison(attempts, *, planned: dict[Cell, str], pins: Pins,
                      registration: dict) -> Comparison:
    """Xác minh kế hoạch trước khi duyệt lượt. Chỉ ước lượng trên cặp gốc."""
    if type(planned) is not dict or type(registration) is not dict or type(pins) is not Pins:
        raise ValueError("Thiếu kế hoạch hoặc hồ sơ")
    # Dùng cùng một bản chụp khi kiểm mã băm và khi đối soát, kể cả với iterator.
    planned = planned.copy()
    registration = registration.copy()
    if type(registration.get("approved")) is not Pins or registration["approved"] != pins:
        raise ValueError("Không khớp hồ sơ đã duyệt")
    try:
        check_preregistration(planned=planned, **registration)
    except TypeError as exc:
        raise ValueError("Trường đăng ký thiếu hoặc không hợp lệ") from exc
    pairs = defaultdict(dict)
    for row in _index(attempts):
        config = pins.dwb_config if row.controller is Controller.DWB else pins.hybrid_config
        if planned.get(row.cell) != row.conditions_hash or row.config_hash != config:
            raise ValueError("Lượt không khớp kế hoạch hoặc cấu hình")
        if row.parent_id is None:
            pairs[row.cell][row.controller] = row
    if pairs.keys() != planned.keys():
        raise ValueError("Thiếu ô đã đăng ký")

    blocks = defaultdict(dict)
    for cell, pair in pairs.items():
        if len(pair) != 2:
            raise ValueError("Thiếu một vế của cặp")
        h, d = pair[Controller.HYBRID], pair[Controller.DWB]
        if h.shortest_m != d.shortest_m:
            raise ValueError("Hai đường chuẩn khác nhau")
        key = _block_key(cell)
        blocks[cell.training_seed][key] = int(h.outcome is Outcome.GOAL) - int(d.outcome is Outcome.GOAL)

    estimates = []
    for seed, block in sorted(blocks.items()):
        families = defaultdict(list)
        for key, delta in block.items():
            families[key[0]].append(delta)
        estimates.append((seed, fmean(fmean(values) for values in families.values())))
    values = [d for _, d in estimates]
    mean = fmean(values)
    radius = sqrt(2 * log(40) / len(values))
    return Comparison(tuple(estimates), mean, stdev(values),
                      (max(-1., mean-radius), min(1., mean+radius)))
