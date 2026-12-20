"""OBS-002 · Phân loại tia và sàng lọc bản quét thuần theo profile đã xác minh."""

from bisect import bisect_right
from dataclasses import dataclass
from enum import Enum
from fractions import Fraction
import math


class AngleRule(Enum):
    # Lưới đều một vòng, hoặc một vòng có lặp lại tia đầu ở cuối.
    FULL_TURN = "full_turn_v1"
    # Góc đo binary64, không làm tròn sang lưới danh định.
    MEASURED = "measured_binary64_v1"


class Ray(Enum):
    VALID = "valid"
    INVALID = "invalid"
    NEAR = "invalid_near_field"
    NO_RETURN = "no_return"


@dataclass(frozen=True, slots=True)
class Geometry:
    count: int
    minimum: float
    maximum: float
    first: float
    last: float
    increment: float


@dataclass(frozen=True, slots=True)
class HealthLimits:
    invalid: float
    no_return: float
    sector_invalid: float
    sector_no_return: float

    def __post_init__(self):
        for value in (self.invalid, self.no_return, self.sector_invalid, self.sector_no_return):
            if type(value) is not float or not 0 <= value <= 1:
                raise ValueError("Tỷ lệ ngoài miền [0,1]")


@dataclass(frozen=True, slots=True)
class ScanProfile:
    source: str
    geometry: Geometry
    inclusive: bool
    angle_tolerance: float
    max_age_ns: int
    limits: HealthLimits | None
    allow_above_max: bool
    generation: int
    angle_rule: AngleRule


@dataclass(frozen=True, slots=True)
class Scan:
    source: str
    frame: str
    stamp_ns: int
    geometry: Geometry
    ranges: tuple[float, ...]
    generation: int
    source_verified: bool
    blind_sectors: frozenset[int]


@dataclass(frozen=True, slots=True)
class Ratios:
    invalid: float
    no_return: float


@dataclass(frozen=True, slots=True)
class ScanResult:
    classes: tuple[Ray, ...]
    total: Ratios
    by_sector: tuple[Ratios | None, ...]
    reasons: tuple[str, ...]
    sectors: tuple[float, ...] | None


def _finite(x):
    return type(x) is float and math.isfinite(x)


def classify_ray(r: float, minimum: float, maximum: float) -> tuple[Ray, float]:
    """Giá trị thứ hai chỉ dùng cho phép mã hóa theo §20 khi scan được nhận."""
    if not (_finite(minimum) and _finite(maximum) and 0 <= minimum < maximum):
        raise ValueError("Giới hạn đo không hợp lệ")
    if type(r) is not float:
        raise ValueError("Tia phải là số thực")
    if math.isnan(r) or r <= 0:
        return Ray.INVALID, maximum
    if r < minimum:
        return Ray.NEAR, minimum
    if r > maximum:
        return Ray.NO_RETURN, maximum
    return Ray.VALID, r


def _validate(scan, profile, now_ns):
    if type(profile) is not ScanProfile or type(scan) is not Scan:
        raise ValueError("Thiếu scan hoặc profile")
    if (type(profile.source) is not str or not profile.source.strip()
            or type(scan.source) is not str or scan.source != profile.source
            or scan.source_verified is not True or type(scan.frame) is not str
            or scan.frame != "lidar_frame" or type(scan.ranges) is not tuple
            or type(profile.generation) is not int or profile.generation < 0
            or type(scan.generation) is not int or profile.generation != scan.generation):
        raise ValueError("Sai nguồn, khung hoặc kiểu dữ liệu")
    if (type(scan.blind_sectors) is not frozenset
            or any(type(i) is not int or not 0 <= i < 72 for i in scan.blind_sectors)):
        raise ValueError("Thiếu thông tin vùng mù hoặc chỉ số sai")
    if (any(type(t) is not int or t < 0 for t in (now_ns, scan.stamp_ns, profile.max_age_ns))
            or not 0 <= now_ns - scan.stamp_ns <= profile.max_age_ns):
        raise ValueError("Sai thời điểm hoặc quá hạn")
    if (type(profile.inclusive) is not bool or type(profile.allow_above_max) is not bool
            or not _finite(profile.angle_tolerance) or profile.angle_tolerance < 0
            or (profile.limits is not None and type(profile.limits) is not HealthLimits)):
        raise ValueError("Profile không hợp lệ")
    if type(profile.angle_rule) is not AngleRule:
        raise ValueError("Thiếu quy tắc góc")
    g, pin = scan.geometry, profile.geometry
    tol = profile.angle_tolerance
    for geom in (g, pin):
        if (type(geom) is not Geometry or type(geom.count) is not int
                or geom.count < 2 or geom.count != len(scan.ranges)
                or not all(_finite(v) for v in (geom.minimum, geom.maximum, geom.first,
                                                 geom.last, geom.increment))
                or not 0 <= geom.minimum < geom.maximum or geom.increment == 0
                or tol >= abs(geom.increment) / 2):
            raise ValueError("Hình học không hợp lệ")
        span = (geom.count - int(profile.inclusive)) * geom.increment
        if (not math.isfinite(span) or abs(span) > math.tau + tol
                or not abs(geom.last - geom.first - span) <= tol):
            raise ValueError("Số tia, góc cuối và bước góc không khớp")
    if (g.minimum != pin.minimum or g.maximum != pin.maximum
            or abs(g.first - pin.first) > tol or abs(g.last - pin.last) > tol
            or abs(g.increment - pin.increment) > tol):
        raise ValueError("Không khớp hình học đã chốt")
    if not -math.pi <= g.first <= math.pi or not -math.pi <= pin.first <= math.pi:
        raise ValueError("Góc đầu ngoài miền profile")
    periods = (g.count, g.count - 1) if profile.inclusive else (g.count,)
    nominal = any(abs(g.increment) == math.tau / m for m in periods)
    if profile.angle_rule is AngleRule.FULL_TURN:
        if g.first != pin.first or g.increment != pin.increment or not nominal:
            raise ValueError("Sai lưới góc danh định")
    elif nominal or any(abs(pin.increment) == math.tau / m for m in periods):
        raise ValueError("Lưới đủ vòng phải dùng quy tắc danh định")
    if profile.source == "B2_GENERIC_2D_V1":
        # B2 chỉ hỗ trợ lưới đủ vòng. Tâm lệch nửa bước hoặc bắt đầu tại −π.
        if (profile.angle_rule is not AngleRule.FULL_TURN
                or g.first not in (-math.pi, -math.pi + g.increment / 2)
                or (g.first != -math.pi and g.increment != math.tau / g.count)):
            raise ValueError("Sai trường nhìn B2")
        if ((g.count, g.minimum, g.maximum) != (500, 0.10, 8.0)
                or g.increment < 0 or profile.allow_above_max):
            raise ValueError("Sai cấu hình B2")


# Nửa khoảng [trái, phải), góc +π cùng sector với −π.
_EDGES = tuple(math.radians(deg) for deg in range(-175, 180, 5))


def _sector(angle):
    a = math.remainder(angle, math.tau)
    return bisect_right(_EDGES, -math.pi if a == math.pi else a)


def _phase_tick(angle, ticks):
    """Tìm khoảng [trái, phải) chứa góc gốc, tính từ −π theo đơn vị 1/ticks vòng."""
    # So trực tiếp với biên biểu diễn bằng binary64, kể cả hai float kề.
    # Không cộng π vào góc đo vì có thể làm mất phần lệch rất nhỏ gần 0.
    lo, hi = 0, ticks + 1
    while hi - lo > 1:
        mid = (lo + hi) // 2
        boundary = math.radians((360 * mid - 180 * ticks) / ticks)
        if angle < boundary:
            hi = mid
        else:
            lo = mid
    return lo


def _scan_sectors(g, profile):
    if profile.angle_rule is AngleRule.MEASURED:
        last_index = g.count - 1
        other_starts, ends = (), (g.last,)
        if not profile.inclusive:
            # Biên mở không phải tâm tia. Tính tâm cuối với một lần làm tròn.
            # Cũng kiểm phép nhân rồi cộng từ CẢ HAI tâm, vì tích có thể
            # mất một bit. Đảo cặp tâm chính xác chỉ hoán đổi hai tập mốc.
            end = float(Fraction(g.first) + last_index * Fraction(g.increment))
            span = last_index * g.increment
            other_starts = (end - span,)
            ends = (end, g.first + span)
        for i in range(g.count):
            sector = _sector(g.first + i * g.increment)
            # Không dùng dung sai để dịch tia qua biên.
            if (any(_sector(start + i * g.increment) != sector for start in other_starts)
                    or any(_sector(end - (last_index - i) * g.increment) != sector
                           for end in ends)):
                raise ValueError("Hai đầu scan đo không thống nhất sector")
            yield sector
        return

    # Lưới chung nhỏ nhất để cả bước tia và bề rộng vùng là số nguyên.
    # Phần lẻ sau khi lấy sàn pha gốc không thể vượt biên ở bước tiếp theo.
    n = g.count if abs(g.increment) == math.tau / g.count else g.count - 1
    ticks = math.lcm(n, 72)
    step = (1 if g.increment > 0 else -1) * (ticks // n)
    width = ticks // 72

    # Với hai tâm tia trong miền chuẩn, kiểm cả hai chiều theo cùng profile.
    # Dung sai hình học không được dùng để chọn tùy ý hai pha khác nhau.
    # Biên mở không phải tâm tia. Không dùng nó để định vị tia cuối.
    pin = profile.geometry
    origin = _phase_tick(pin.first, ticks)
    if profile.inclusive and -math.pi <= pin.last <= math.pi:
        end = _phase_tick(pin.last, ticks)
        if end - origin != (g.count - 1) * step:
            raise ValueError("Hai đầu lưới danh định không thống nhất pha góc")
    for i in range(g.count):
        yield ((origin + i * step) % ticks) // width


def _ratios(classes):
    n = len(classes)
    return Ratios((classes.count(Ray.INVALID) + classes.count(Ray.NEAR)) / n,
                  classes.count(Ray.NO_RETURN) / n)


def classify_scan(scan: Scan, profile: ScanProfile, *, now_ns: int) -> ScanResult:
    """Trả chẩn đoán, chỉ kèm 72 số khi đủ điều kiện. Không cấp quyền chuyển động."""
    _validate(scan, profile, now_ns)
    g = scan.geometry
    classes = []
    bins = [[] for _ in range(72)]
    minima = [g.maximum] * 72
    above_max = False
    for sector, value in zip(_scan_sectors(g, profile), scan.ranges, strict=True):
        kind, distance = classify_ray(value, g.minimum, g.maximum)
        bins[sector].append(kind)
        minima[sector] = min(minima[sector], distance)
        classes.append(kind)
        above_max |= math.isfinite(value) and value > g.maximum

    total = _ratios(classes)
    regions = tuple(_ratios(b) if b else None for b in bins)
    reasons = []
    limits = profile.limits
    if limits is None:
        reasons.append("missing_limits")
    else:
        if total.invalid > limits.invalid or total.no_return > limits.no_return:
            reasons.append("global_limit")
        if any(r.invalid > limits.sector_invalid or r.no_return > limits.sector_no_return
               for r in regions if r is not None):
            reasons.append("sector_limit")
    if any(r is None for r in regions):
        reasons.append("missing_sector")
    if scan.blind_sectors:
        reasons.append("blind_sector")
    if total.no_return == 1:
        reasons.append("all_no_return")
    if total.invalid > 0:
        reasons.append("invalid_ray")
    if above_max and not profile.allow_above_max:
        reasons.append("above_max")
    sectors = None if reasons else tuple(v / g.maximum for v in minima)
    return ScanResult(tuple(classes), total, regions, tuple(reasons), sectors)
