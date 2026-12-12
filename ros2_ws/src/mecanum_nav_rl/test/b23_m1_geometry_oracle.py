"""Điều kiện hình học cần cho callback alignment trong scheduler M1 ảo.

Không dự báo bind, timeout hay commit. Model chỉ có hiệu lực với physics 10 ms,
scan 100 ms, Final và native theo các trục của fixture; trường hợp còn lại UNKNOWN.
"""
import itertools


def classify(phase_ms, native_ticks, safety_offset_ms, final_offset_ms):
    """Dự báo trước callback: NO_GEOMETRY hoặc UNKNOWN, không gọi production."""
    if (phase_ms not in range(0, 100, 10) or native_ticks not in (0, 1, 2)
            or safety_offset_ms not in (-10, 0, 10) or final_offset_ms not in (-10, 0, 10)):
        return 'UNKNOWN'
    period = 100
    physics = 10
    window_low, window_high = 65, 75
    final_delay = 10 + final_offset_ms
    native_delay = native_ticks * physics
    # Khi có bất kỳ chuyển giao trễ nào, scheduler xử lý ít nhất một physics
    # trước yield; zero-delay đi direct trong cùng physics.
    advance = 0 if final_delay == 0 and native_delay == 0 else physics
    for tick in range(period // physics):
        stamp = (phase_ms + tick * physics) % period
        if window_low <= stamp <= window_high and window_low <= stamp + advance <= window_high:
            return 'UNKNOWN'
    return 'NO_GEOMETRY'


def classify_outcome(phase_ms, native_ticks, safety_offset_ms, final_offset_ms):
    """Dự báo outcome cần thiết theo nhánh R01a early bind; không dự báo lỗi đầu."""
    if classify(phase_ms, native_ticks, safety_offset_ms, final_offset_ms) == 'NO_GEOMETRY':
        return 'NO_BIND_NO_B1'
    return 'UNKNOWN'


def test_geometry_oracle_exhaustive_grid():
    grid = list(itertools.product(range(0, 100, 10), range(3), (-10, 0, 10), (-10, 0, 10)))
    results = [classify(*axes) for axes in grid]
    assert len(results) == 270
    assert results.count('NO_GEOMETRY') == 240
    assert results.count('UNKNOWN') == 30
    outcomes = [classify_outcome(*axes) for axes in grid]
    assert outcomes.count('NO_BIND_NO_B1') == 240 and outcomes.count('UNKNOWN') == 30
    assert classify(5, 0, 0, -10) == 'UNKNOWN'
