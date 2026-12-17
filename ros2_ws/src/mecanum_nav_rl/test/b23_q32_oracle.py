"""Đáp án độc lập theo ACR §19, dùng m/s, rad/s và thời gian ns.

Tìm các mã trong đoạn hữu tỉ bằng tìm kiếm nhị phân. Không dùng ngân sách
nguyên rút gọn, mã giới hạn hay hàm tính từ thư viện cần kiểm chứng.
"""

from fractions import Fraction
from math import isfinite


_UNIT = Fraction(1, 2**32)
_V = (Fraction(1, 4), Fraction(1, 5), Fraction(4, 5))
_A = (Fraction(1, 2), Fraction(1, 2), Fraction(1))
_PLANAR = Fraction("0.32015621187164245")
_AXES = ("x", "y", "yaw")


def _floor_code(value):
    """Tìm mã cuối cùng có vận tốc không lớn hơn value trong [-1,1]."""
    left, right = -(2**32), 2**32
    while left < right:
        mid = (left + right + 1) // 2
        if mid * _UNIT <= value:
            left = mid
        else:
            right = mid - 1
    return left


def _ceil_code(value):
    return -_floor_code(-value)


def _physical(codes):
    if (type(codes) is not tuple or len(codes) != 3
            or any(type(k) is not int for k in codes)):
        raise ValueError("CODES")
    values = tuple(k * _UNIT for k in codes)
    if any(abs(x) > v for x, v in zip(values, _V)):
        raise ValueError("RANGE")
    if values[0]**2 + values[1]**2 > _PLANAR**2:
        raise ValueError("PLANAR")
    return values


def encode(action):
    if type(action) is not tuple or len(action) != 3:
        raise ValueError("SHAPE")
    if any(type(x) is not float for x in action):
        raise ValueError("TYPE")
    if not all(map(isfinite, action)):
        raise ValueError("NONFINITE")
    if any(abs(x) > 1 for x in action):
        raise ValueError("RANGE")
    result = []
    for x, limit in zip(action, _V):
        exact = Fraction.from_float(x) * limit
        adjacent = (_floor_code(exact), _ceil_code(exact))
        inside = [k for k in adjacent if abs(k * _UNIT) <= limit]
        result.append(min(inside, key=lambda k: (abs(k * _UNIT - exact), abs(k))))
    _physical(tuple(result))
    return tuple(result)


def _bounds(c, d, n):
    start, goal = _physical(c), _physical(d)
    if type(n) is not int or not 0 < n < 2**63:
        raise ValueError("TIME")
    elapsed = Fraction(n, 10**9)
    for x, y, v, a in zip(start, goal, _V, _A):
        lo = max(-v, x - a * elapsed, min(x, y))
        hi = min(v, x + a * elapsed, max(x, y))
        yield lo, hi, y


def project(c, d, n):
    """Xét hai đầu của đoạn khả thi. Kiểm trực tiếp mã kề về phía đích."""
    result = []
    for lo, hi, goal in _bounds(c, d, n):
        left, right = _ceil_code(lo), _floor_code(hi)
        if left > right:
            raise ArithmeticError("EMPTY")
        best = min((left, right), key=lambda k: abs(k * _UNIT - goal))
        if best * _UNIT != goal:
            neighbor = best + (1 if best * _UNIT < goal else -1)
            if lo <= neighbor * _UNIT <= hi:
                raise ArithmeticError("NEIGHBOR")
        result.append(best)
    _physical(tuple(result))
    return tuple(result)


def compare(actual, expected, *, case, inputs, target=None):
    """So cả kiểu, thứ tự trục và mã. Ghi đủ dữ liệu cho sai lệch đầu."""
    if type(actual) is not tuple or len(actual) != 3:
        raise AssertionError(f"SHAPE {case=} {inputs=} {expected=} {actual=}")
    for i, axis in enumerate(_AXES):
        got, want = actual[i], expected[i]
        if type(got) is not int or got != want:
            neighbor = None
            if type(got) is int and target is not None and got != target[i]:
                neighbor = got + (1 if target[i] > got else -1)
            raise AssertionError(
                f"CODE_MISMATCH {case=} {inputs=} {axis=} {expected=} "
                f"{actual=} {neighbor=}"
            )
