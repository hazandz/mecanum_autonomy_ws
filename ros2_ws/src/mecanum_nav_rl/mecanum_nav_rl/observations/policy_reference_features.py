"""OBS-001 · Mã hóa điểm đã được xác minh, không chọn đường hoặc đọc TF."""

from dataclasses import dataclass
from math import atan2, cos, hypot, isfinite, sin
import re

import numpy as np

from .v3_snapshot_types import ActiveLifecycleConfigContext, LIFECYCLE_BARRIER_CONTRACT_ID


@dataclass(frozen=True, slots=True)
class PathIdentity:
    goal_id: str
    sequence: int
    map_id: str
    map_hash: str


@dataclass(frozen=True, slots=True)
class ReferenceBinding:
    """Cấu hình bất biến do bên gọi đối chiếu với model trước khi sử dụng."""

    lifecycle: ActiveLifecycleConfigContext
    source: str
    schema_hash: str
    scale_m: float
    scenario_id: str | None
    path: PathIdentity | None

    def __post_init__(self):
        if (type(self.lifecycle) is not ActiveLifecycleConfigContext
                or self.lifecycle.contract_id != LIFECYCLE_BARRIER_CONTRACT_ID):
            raise ValueError("Sai vòng đời")
        if type(self.schema_hash) is not str or not re.fullmatch("[0-9a-f]{64}", self.schema_hash):
            raise ValueError("Sai mã băm schema")
        if type(self.scale_m) is not float or not isfinite(self.scale_m) or self.scale_m <= 0:
            raise ValueError("Thang khoảng cách phải dương và hữu hạn")
        if type(self.source) is not str:
            raise ValueError("Thiếu nguồn")
        if self.source == "LOCAL_TASK_GOAL":
            if self.path is not None or type(self.scenario_id) is not str or not self.scenario_id.strip():
                raise ValueError("Thiếu hoặc sai định danh kịch bản")
        elif self.source == "ComputePathToPose":
            p = self.path
            if (type(p) is not PathIdentity or self.scenario_id is not None
                    or type(p.sequence) is not int or not 0 <= p.sequence < 2**64
                    or any(type(s) is not str or not s.strip() for s in (p.goal_id, p.map_id))
                    or type(p.map_hash) is not str or not re.fullmatch("[0-9a-f]{64}", p.map_hash)):
                raise ValueError("Thiếu hoặc sai định danh đường")
        else:
            raise ValueError("Nguồn không được cấp cho policy")


@dataclass(frozen=True, slots=True)
class ReferencePoint:
    """Điểm theo mét, đã qua chọn mục tiêu và biến đổi vào khung thân xe."""

    binding: ReferenceBinding
    frame: str
    unit: str
    x: float
    y: float
    stamp_ns: int
    received_steady_ns: int
    expiry_steady_ns: int
    source_verified: bool


def encode_reference(point: ReferencePoint, *, expected: ReferenceBinding,
                     odom_stamp_ns: int, ros_now_ns: int, steady_now_ns: int,
                     max_skew_ns: int, max_age_ns: int) -> tuple[np.float32, ...]:
    """Trả ba phần tử 72–74 hoặc từ chối cả điểm. Không sửa dữ liệu cũ."""
    if (type(point) is not ReferencePoint or type(expected) is not ReferenceBinding
            or type(point.binding) is not ReferenceBinding or point.binding != expected
            or point.source_verified is not True
            or type(point.frame) is not str or point.frame != "base_link"
            or type(point.unit) is not str or point.unit != "m"):
        raise ValueError("Sai nguồn, phiên, khung, thang hoặc đơn vị")
    clocks = (point.stamp_ns, odom_stamp_ns, ros_now_ns, max_skew_ns, max_age_ns,
              point.received_steady_ns, point.expiry_steady_ns, steady_now_ns)
    if any(type(t) is not int or t < 0 for t in clocks):
        raise ValueError("Mốc thời gian không hợp lệ")
    if (not point.received_steady_ns <= steady_now_ns < point.expiry_steady_ns
            or abs(point.stamp_ns - odom_stamp_ns) > max_skew_ns
            or not 0 <= ros_now_ns - point.stamp_ns <= max_age_ns
            or not 0 <= ros_now_ns - odom_stamp_ns <= max_age_ns):
        raise ValueError("Điểm hoặc odometry quá hạn, ở tương lai hoặc lệch thời gian")
    if any(type(v) is not float or not isfinite(v) for v in (point.x, point.y)):
        raise ValueError("Tọa độ không hợp lệ")
    distance = hypot(point.x, point.y)
    if not isfinite(distance):
        raise ValueError("Khoảng cách vượt miền hữu hạn")
    angle = 0.0 if distance == 0.0 else atan2(point.y, point.x)
    value = 1.0 if distance >= expected.scale_m else distance / expected.scale_m
    return np.float32(value), np.float32(sin(angle)), np.float32(cos(angle))


def verify_reference_features(features: tuple[np.float32, ...], point: ReferencePoint,
                              *, expected: ReferenceBinding, **clocks) -> None:
    """Đối soát ngoại tuyến với điểm gốc theo mét, trước khi ghép 81D."""
    if (type(features) is not tuple or len(features) != 3
            or any(type(x) is not np.float32 for x in features)):
        raise ValueError("Sai kiểu bộ ba tham chiếu")
    encoded = encode_reference(point, expected=expected, **clocks)
    if np.asarray(features).tobytes() != np.asarray(encoded).tobytes():
        raise ValueError("Bộ ba không khớp điểm và thang đã chốt")
