from array import array
from copy import deepcopy
import ast
from fractions import Fraction
import math
from pathlib import Path
from types import SimpleNamespace as NS
import unittest

import pytest

from mecanum_base_bridge.sim_eval_wheel_odometry_emulator import (
    MAX_SOURCE_GAP_S,
    SimEvalWheelOdometryEmulator,
)


# Cố định tên từ cấu hình sim_eval để phát hiện lỗi ánh xạ trong chính emulator.
NAMES = ["Wheel_LF_Joint", "Wheel_RF_Joint", "Wheel_LB_Joint", "Wheel_RB_Joint"]


def message(stamp_ns, velocities, names=None):
    sec, nanosec = divmod(stamp_ns, 1_000_000_000)
    return NS(header=NS(stamp=NS(sec=sec, nanosec=nanosec)), name=NAMES.copy() if names is None else names,
              velocity=velocities)


def new_integrator():
    core = SimEvalWheelOdometryEmulator()
    assert core.process(message(1_000_000_000, [1.0] * 4)) is None
    return core


class TestSimEvalKinematics(unittest.TestCase):
    """K1–K3 dùng dữ liệu tham chiếu độc lập với hằng số và phép tính trong module."""

    def check_twist(self, sample, vx, vy, wz):
        self.assertIsNotNone(sample)
        self.assertAlmostEqual(sample.linear_x, vx, delta=1e-12)
        self.assertAlmostEqual(sample.linear_y, vy, delta=1e-12)
        self.assertAlmostEqual(sample.angular_z, wz, delta=1e-12)

    def check_pose(self, sample, x, y, yaw):
        self.assertIsNotNone(sample)
        self.assertAlmostEqual(sample.x, x, delta=1e-9)
        self.assertAlmostEqual(sample.y, y, delta=1e-9)
        self.assertLessEqual(abs(sample.yaw), math.pi)
        self.assertAlmostEqual(math.remainder(sample.yaw - yaw, math.tau), 0.0, delta=1e-12)

    def test_k1_eleven_reference_motions(self):
        # Vận tốc vành bánh (µm/s) chia bán kính 48 500 µm, chỉ làm tròn một lần.
        # Mỗi hàng ghi riêng vận tốc thân và pose sau 100 ms từ gốc.
        cases = (
            ((100000, 100000, 100000, 100000), (0.1, 0, 0), (0.01, 0, 0)),
            ((-100000, 100000, 100000, -100000), (0, 0.1, 0), (0, 0.01, 0)),
            ((-87636, 87636, -87636, 87636), (0, 0, 0.4), (0, 0, 0.04)),
            ((0, 200000, 200000, 0), (0.1, 0.1, 0), (0.01, 0.01, 0)),
            ((200000, 0, 0, 200000), (0.1, -0.1, 0), (0.01, -0.01, 0)),
        )
        for wheels, twist, pose in cases:
            for sign in (1, -1):
                with self.subTest(wheels=wheels, sign=sign):
                    rates = array("d", (float(Fraction(sign * u, 48500)) for u in wheels))
                    sample = new_integrator().process(message(1_100_000_000, rates))
                    self.check_twist(sample, *(sign * v for v in twist))
                    self.check_pose(sample, *(sign * v for v in pose))

        # Chuyển động hỗn hợp, đảo thứ tự hai bánh sau trong bản tin.
        names = [NAMES[0], NAMES[1], NAMES[3], NAMES[2]]
        rates = [float(Fraction(u, 48500)) for u in (-37636, 237636, 137636, 62364)]
        sample = new_integrator().process(message(1_100_000_000, rates, names))
        self.check_twist(sample, 0.1, 0.05, 0.4)
        self.check_pose(sample, 0.009897346879280783, 0.005198640108084785, 0.04)

    def test_k1_single_wheel_columns(self):
        for index, (lateral, rotation) in enumerate(((-1, -1), (1, 1), (1, -1), (-1, 1))):
            with self.subTest(joint=NAMES[index]):
                rates = [0.0] * 4
                rates[index] = 1.0
                sample = new_integrator().process(message(1_100_000_000, rates))
                self.check_twist(sample, 0.012125, lateral * 0.012125, rotation * 0.05534255328860286)

    def test_k2_arcs_across_yaw_wrap_then_straight(self):
        for sign in (1, -1):
            with self.subTest(sign=sign):
                core = new_integrator()
                pair = [12364 / 48500, 187636 / 48500][::sign]
                for step in range(1, 101):
                    sample = core.process(message(1_000_000_000 + step * 100_000_000, pair * 2))
                    angle = 0.04 * step
                    self.check_twist(sample, 0.1, 0, sign * 0.4)
                    self.check_pose(sample, 0.25 * math.sin(angle),
                                    sign * 0.25 * (1 - math.cos(angle)), sign * angle)

                sample = core.process(message(11_100_000_000, [100000 / 48500] * 4))
                self.check_pose(sample, 0.25 * math.sin(4) + 0.01 * math.cos(4),
                                sign * (0.25 * (1 - math.cos(4)) + 0.01 * math.sin(4)), sign * 4)

    def test_k2_turn_in_place_then_advance(self):
        core = new_integrator()
        rotation = [-87636 / 48500, 87636 / 48500] * 2
        turn = core.process(message(1_100_000_000, rotation))
        self.check_pose(turn, 0, 0, 0.04)
        advance = core.process(message(1_200_000_000, [100000 / 48500] * 4))
        self.check_pose(advance, 0.01 * math.cos(0.04), 0.01 * math.sin(0.04), 0.04)

    def test_k2_small_rates_on_both_sides_of_straight_motion_threshold(self):
        # Đáp án độc lập tính với 65 chữ số theo cung liên tục trên tổng T=10 s.
        # q trái, q phải (rad/s), tốc độ quay, x, y. Đảo hai phía cho chiều âm.
        cases = (
            (100000 / 48500, 100000 / 48500, 0.0, 1.0, 0.0),
            (2.0618556700986206, 2.061855670107565, 0.99e-12, 1.0, 4.95e-12),
            (2.0618556700985304, 2.061855670107655, 1.01e-12, 1.0, 5.05e-12),
            (2.061855218371134, 2.0618561218350515, 1e-7, 0.9999999999998334, 4.999999999999584e-7),
        )
        for left, right, wz, x, y in cases:
            for sign in ((1, -1) if wz else (1,)):
                with self.subTest(wz=sign * wz):
                    core = new_integrator()
                    rates = [left, right][::sign] * 2
                    for step in range(1, 101):
                        sample = core.process(message(1_000_000_000 + step * 100_000_000, rates))
                        self.assertIsNotNone(sample)
                        self.assertAlmostEqual(sample.angular_z, sign * wz, delta=1e-16)
                    self.check_pose(sample, x, sign * y, sign * wz * 10)

    def test_k3_exact_gap_and_recovery_after_invalid_interval(self):
        rates = [-87636 / 48500, 87636 / 48500] * 2
        for stamp, names, values in (
            (1_200_000_000, NAMES, rates),
            (1_400_000_001, NAMES, rates),
            (1_300_000_000, NAMES[:-1], rates[:-1]),
            (1_300_000_000, NAMES[:-1] + [NAMES[0]], rates),
            (1_300_000_000, NAMES, rates[:-1] + [math.nan]),
        ):
            with self.subTest(stamp=stamp, names=names, values=values):
                core = new_integrator()
                self.check_pose(core.process(message(1_200_000_000, rates)), 0, 0, 0.08)
                pose = core.trusted_pose
                self.assertIsNone(core.process(message(stamp, values, names)))
                self.assertEqual(core.trusted_pose, pose)
                self.assertIsNone(core.last_stamp_ns)
                self.assertIsNone(core.process(message(1_500_000_000, rates)))
                self.check_pose(core.process(message(1_600_000_000, rates)), 0, 0, 0.12)

    def test_k3_rollback_precedes_bad_payload(self):
        core = new_integrator()
        rates = [-87636 / 48500, 87636 / 48500] * 2
        self.check_pose(core.process(message(1_100_000_000, rates)), 0, 0, 0.04)
        self.assertIsNone(core.process(message(900_000_000, [math.nan], NAMES[:1])))
        self.assertEqual(core.trusted_pose, (0.0, 0.0, 0.0))
        self.assertIsNone(core.last_stamp_ns)
        self.assertIsNone(core.process(message(1_000_000_000, rates)))
        self.check_pose(core.process(message(1_100_000_000, rates)), 0, 0, 0.04)


def test_array_double_sequence_baseline_then_integration_matches_list():
    rates = [1.5, 2.5, 3.5, 4.5]
    list_core = SimEvalWheelOdometryEmulator()
    array_core = SimEvalWheelOdometryEmulator()
    assert list_core.process(message(1_000_000_000, rates)) is None
    assert array_core.process(message(1_000_000_000, array("d", rates))) is None
    list_sample = list_core.process(message(1_100_000_000, rates))
    array_sample = array_core.process(message(1_100_000_000, array("d", rates)))
    assert array_sample is not None
    assert array_sample.linear_x == list_sample.linear_x
    assert array_sample.linear_y == list_sample.linear_y
    assert array_sample.angular_z == list_sample.angular_z
    assert (array_sample.x, array_sample.y, array_sample.yaw) == (list_sample.x, list_sample.y, list_sample.yaw)
    assert array_sample == list_sample
    assert array_sample.publishes_tf is False


@pytest.mark.parametrize(
    "bad_names,bad_velocity",
    [
        (NAMES[:-1], [1.0] * 3),
        (NAMES + [NAMES[0]], [1.0] * 5),
        (NAMES, [1.0] * 3),
        (NAMES, [1.0, float("nan"), 1.0, 1.0]),
        (NAMES, [1.0, float("inf"), 1.0, 1.0]),
        (NAMES, [1.0, True, 1.0, 1.0]),
    ],
)
def test_malformed_forward_sample_clears_interval_preserves_pose_and_rebaselines(bad_names, bad_velocity):
    core = new_integrator()
    trusted = core.process(message(1_100_000_000, [1.0] * 4))
    assert trusted is not None
    trusted_pose = core.trusted_pose
    assert core.process(message(1_200_000_000, bad_velocity, bad_names)) is None
    assert core.trusted_pose == trusted_pose
    assert core.last_stamp_ns is None
    assert core.process(message(1_300_000_000, [2.0] * 4)) is None
    resumed = core.process(message(1_400_000_000, [2.0] * 4))
    assert resumed is not None
    assert resumed.x - trusted_pose[0] == pytest.approx(resumed.linear_x * 0.1)
    assert resumed.stamp_ns == 1_400_000_000


def test_joint_reorder_is_resolved_by_joint_name():
    core = SimEvalWheelOdometryEmulator()
    reordered = [NAMES[2], NAMES[0], NAMES[3], NAMES[1]]
    rates = [3.0, 1.0, 4.0, 2.0]
    assert core.process(message(1_000_000_000, rates, reordered)) is None
    sample = core.process(message(1_100_000_000, rates, reordered))
    assert sample is not None
    reference = SimEvalWheelOdometryEmulator()
    ordered_rates = [1.0, 2.0, 3.0, 4.0]
    assert reference.process(message(1_000_000_000, ordered_rates)) is None
    assert reference.process(message(1_100_000_000, ordered_rates)) == sample


@pytest.mark.parametrize("bad_velocity", [(value for value in [1.0] * 4), "1,1,1,1", b"1234", bytearray(b"1234")])
def test_non_indexable_or_string_velocity_is_rejected(bad_velocity):
    core = SimEvalWheelOdometryEmulator()
    assert core.process(message(1_000_000_000, [1.0] * 4)) is None
    assert core.process(message(1_100_000_000, bad_velocity)) is None
    assert core.last_stamp_ns is None


def test_string_names_are_rejected_and_sequence_names_must_contain_strings():
    core = SimEvalWheelOdometryEmulator()
    assert core.process(message(1_000_000_000, [1.0] * 4, "|".join(NAMES))) is None
    assert core.process(message(1_100_000_000, [1.0] * 4, [*NAMES[:3], 4])) is None


@pytest.mark.parametrize("bad_stamp", [1_100_000_000, 1_400_000_001])
def test_duplicate_stamp_and_forward_gap_clear_interval_keep_trusted_pose(bad_stamp):
    core = SimEvalWheelOdometryEmulator()
    baseline = message(1_000_000_000, [1.0] * 4)
    assert core.process(baseline) is None
    accepted = core.process(message(1_100_000_000, [1.0] * 4))
    trusted_pose = core.trusted_pose
    assert accepted is not None
    assert core.process(message(bad_stamp, [1.0] * 4)) is None
    assert core.trusted_pose == trusted_pose
    assert core.last_stamp_ns is None


def test_timestamp_rollback_resets_pose_and_requires_new_baseline():
    core = new_integrator()
    assert core.process(message(1_100_000_000, [1.0] * 4)) is not None
    assert core.trusted_pose != (0.0, 0.0, 0.0)
    assert core.process(message(900_000_000, [1.0] * 4)) is None
    assert core.trusted_pose == (0.0, 0.0, 0.0)
    assert core.last_stamp_ns is None
    assert core.process(message(950_000_000, [1.0] * 4)) is None
    assert core.process(message(1_000_000_000, [1.0] * 4)) is not None


@pytest.mark.parametrize(
    "malformed_names,malformed_velocity",
    [
        (NAMES, [1.0, float("nan"), 1.0, 1.0]),
        (NAMES[:-1], [1.0, 1.0, 1.0]),
        (NAMES + [NAMES[0]], [1.0] * 5),
    ],
    ids=("nan-rate", "missing-joint", "duplicate-joint"),
)
def test_backward_timestamp_takes_precedence_over_malformed_wheel_payload(
    malformed_names, malformed_velocity
):
    core = new_integrator()
    assert core.process(message(1_100_000_000, [1.0] * 4)) is not None
    assert core.trusted_pose != (0.0, 0.0, 0.0)

    assert core.process(message(0, malformed_velocity, malformed_names)) is None
    assert core.trusted_pose == (0.0, 0.0, 0.0)
    assert core.last_stamp_ns is None

    assert core.process(message(100_000_000, [1.0] * 4)) is None
    assert core.last_stamp_ns == 100_000_000
    assert core.trusted_pose == (0.0, 0.0, 0.0)
    resumed = core.process(message(200_000_000, [1.0] * 4))
    assert resumed is not None
    assert resumed.stamp_ns == 200_000_000
    assert resumed.x > 0.0


def test_source_orders_timestamp_rollback_before_payload_validation_and_keeps_sequence_support():
    source_path = (
        Path(__file__).resolve().parents[1]
        / "mecanum_base_bridge"
        / "sim_eval_wheel_odometry_emulator.py"
    )
    source = source_path.read_text(encoding="utf-8")
    tree = ast.parse(source)
    process = next(
        node for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == "process"
    )
    process_text = ast.get_source_segment(source, process)
    stamp_call = process_text.index("stamp_ns = self._stamp_ns(message)")
    rollback_check = process_text.index("stamp_ns < self._trusted_stamp_ns")
    rollback_reset = process_text.index("self.reset_pose_and_baseline()", rollback_check)
    payload_access = min(process_text.index("message.name"), process_text.index("message.velocity"))
    assert stamp_call < rollback_check < rollback_reset < payload_access
    assert "from collections.abc import Sequence" in source
    assert "isinstance(value, Sequence)" in source
    assert "array(" not in source  # array.array is accepted through Sequence, without source coercion.
    assert "type(names) in (list, tuple)" not in source

    # Keep direct behavioral evidence that ROSIDL's array('d') survives both stages.
    core = SimEvalWheelOdometryEmulator()
    values = array("d", [1.0] * 4)
    assert core.process(message(1_000_000_000, values)) is None
    assert core.process(message(1_100_000_000, array("d", values))) is not None


def test_nonfinite_kinematics_does_not_mutate_trusted_pose():
    core = new_integrator()
    assert core.process(message(1_100_000_000, [1.0] * 4)) is not None
    pose = deepcopy(core.trusted_pose)
    assert core.process(message(1_200_000_000, [1e308] * 4)) is None
    assert core.trusted_pose == pose
    assert core.last_stamp_ns is None


def test_covariance_is_finite_diagonal_and_no_tf():
    core = SimEvalWheelOdometryEmulator()
    assert core.process(message(1_000_000_000, [1.0] * 4)) is None
    sample = core.process(message(1_100_000_000, [1.0] * 4))
    assert sample.publishes_tf is False
    for matrix in (sample.pose_covariance, sample.twist_covariance):
        assert len(matrix) == 36
        assert all(value == value and abs(value) != float("inf") for value in matrix)
        assert all(matrix[row * 6 + column] == 0.0 for row in range(6) for column in range(6) if row != column)
    assert MAX_SOURCE_GAP_S == 0.20


@pytest.mark.parametrize("barrier", ["nan", "chain", "duplicate", "gap", "invalid_stamp"])
def test_rollback_survives_interval_barrier(barrier):
    core = SimEvalWheelOdometryEmulator()
    rates = array("d", [0.1 / 0.0485] * 4)
    assert core.process(message(1_000_000_000, rates)) is None
    assert core.process(message(1_100_000_000, rates)).x == pytest.approx(.01, abs=1e-15)
    pose = core.trusted_pose
    invalid = message(1_200_000_000, [math.nan, 0., 0., 0.])
    bad_stamp = message(1_200_000_000, rates)
    bad_stamp.header.stamp.nanosec = 1_000_000_000
    failures = {
        "nan": [invalid],
        "chain": [invalid, message(1_250_000_000, rates, NAMES[:-1]), bad_stamp],
        "duplicate": [message(1_100_000_000, rates)],
        "gap": [message(1_300_000_001, rates)],
        "invalid_stamp": [bad_stamp],
    }
    for bad in failures[barrier]:
        assert core.process(bad) is None
        assert core.trusted_pose == pose and core.last_stamp_ns is None

    assert core.process(message(100_000_000, rates)) is None
    assert core.trusted_pose == (0., 0., 0.) and core.last_stamp_ns is None
    assert core.process(message(200_000_000, rates)) is None
    assert core.last_stamp_ns == 200_000_000 and core.trusted_pose == (0., 0., 0.)
    sample = core.process(message(300_000_000, rates))
    assert sample.x == pytest.approx(.01, abs=1e-15)
    assert (sample.y, sample.yaw, sample.frame_id, sample.child_frame_id) == (0., 0., "odom", "base_link")
    assert not sample.publishes_tf
    assert sample.pose_covariance[::7] == (.0025, .0025, 1e6, 1e6, 1e6, .007615435)
    assert sample.twist_covariance[::7] == (.01, .01, 1e6, 1e6, 1e6, .04)


def test_rollback_after_error_never_reads_payload_and_resets_all_axes():
    class TimestampOnly:
        header = message(5, []).header

        @property
        def name(self):
            raise AssertionError("rollback must precede joint access")

        velocity = name

    core = new_integrator()
    core.process(message(1_100_000_000, [0., 1., 0., 0.]))
    assert all(value != 0 for value in core.trusted_pose)
    assert core.process(message(1_200_000_000, [math.inf] * 4)) is None
    assert core.process(TimestampOnly()) is None
    assert core.trusted_pose == (0., 0., 0.) and core.last_stamp_ns is None
    for stamp in (4, 3, 2):
        assert core.process(message(stamp, [1.] * 4)) is None
    assert core.last_stamp_ns == 2
    core.reset_pose_and_baseline()
    core.reset_pose_and_baseline()
    assert core.process(message(1, [1.] * 4)) is None
    assert core.last_stamp_ns == 1


@pytest.mark.parametrize("bad", [math.nan, math.inf, -math.inf])
def test_invalid_future_payload_cannot_move_rollback_boundary(bad):
    core = new_integrator()
    rates = [0.1 / .0485] * 4
    assert core.process(message(1_100_000_000, rates)) is not None
    assert core.process(message(2_000_000_000_000_000_000, [bad] * 4)) is None
    assert core.process(message(1_200_000_000, rates)) is None
    assert core.trusted_pose[0] == pytest.approx(.01, abs=1e-15)
    assert core.process(message(1_300_000_000, rates)).x == pytest.approx(.02, abs=1e-15)


# F-01: mất mốc tích phân không xóa timestamp tin cậy trong cùng epoch.
_S, _T, _U, _V = 1_000_000_000, 1_100_000_000, 1_200_000_000, 1_300_000_000
_A, _B, _C = 100_000_000, 200_000_000, 300_000_000
_FUTURE = 2_000_000_000_000_000_000
_FORWARD = [0.1 / 0.0485] * 4


def _assert_step(core, item, trusted, baseline, pose, twist=None):
    if item is None:
        core.reset_pose_and_baseline()
        sample = None
    else:
        sample = core.process(item)
    assert core._trusted_stamp_ns == trusted
    assert core.last_stamp_ns == baseline
    assert core.trusted_pose == pytest.approx(pose, rel=0, abs=1e-14)
    if twist is None:
        assert sample is None
        return
    assert sample is not None and sample.stamp_ns == baseline
    assert (sample.x, sample.y, sample.yaw) == pytest.approx(pose, rel=0, abs=1e-14)
    assert (sample.linear_x, sample.linear_y, sample.angular_z) == pytest.approx(twist, rel=0, abs=1e-14)
    assert (sample.frame_id, sample.child_frame_id, sample.publishes_tf) == ("odom", "base_link", False)
    assert sample.pose_covariance[::7] == (.0025, .0025, 1e6, 1e6, 1e6, .007615435)
    assert sample.twist_covariance[::7] == (.01, .01, 1e6, 1e6, 1e6, .04)


@pytest.mark.parametrize("case", range(1, 11), ids=lambda i: f"K-DUP-{i:02d}")
def test_trusted_timestamp_sequence(case):
    core = SimEvalWheelOdometryEmulator()
    zero, one, two = (0., 0., 0.), (.01, 0., 0.), (.02, 0., 0.)
    forward = (.1, 0., 0.)
    d = message(_T, _FORWARD)
    nan = message(_U, [math.nan, *_FORWARD[1:]])
    errors = {
        1: (d, d),
        2: (nan, d),
        3: (d, d, d, d),
        4: (d, message(_T, _FORWARD, NAMES[:-1]), d),
        5: (message(1_400_000_001, _FORWARD), d),
        7: (d,),
        9: (message(_FUTURE, [math.nan, *_FORWARD[1:]]),),
        10: (nan,),
    }
    _assert_step(core, message(_S, _FORWARD), _S, _S, zero)
    if case == 6:
        for _ in range(2):
            _assert_step(core, message(_S, _FORWARD), _S, None, zero)
    else:
        _assert_step(core, d, _T, _T, one, forward)
        for bad in errors.get(case, ()):
            _assert_step(core, bad, _T, None, one)
    if case in (7, 10):
        _assert_step(core, message(_A, _FORWARD), None, None, zero)
        _assert_step(core, message(_B, _FORWARD), _B, _B, zero)
        _assert_step(core, message(_C, _FORWARD), _C, _C, one, forward)
    elif case in (6, 8):
        if case == 8:
            _assert_step(core, None, None, None, zero)
        _assert_step(core, d, _T, _T, zero)
        _assert_step(core, message(_U, _FORWARD), _U, _U, one, forward)
    else:
        _assert_step(core, message(_U, _FORWARD), _U, _U, one)
        _assert_step(core, message(_V, _FORWARD), _V, _V, two, forward)


@pytest.mark.parametrize("dt", [1, 200_000_000, 200_000_001])
def test_interval_boundary_after_explicit_reset(dt):
    core = SimEvalWheelOdometryEmulator()
    zero = (0., 0., 0.)
    _assert_step(core, message(0, _FORWARD), 0, 0, zero)
    for _ in range(2):
        _assert_step(core, None, None, None, zero)
    _assert_step(core, message(0, _FORWARD), 0, 0, zero)
    if dt <= 200_000_000:
        _assert_step(core, message(dt, _FORWARD), dt, dt, (.1 * dt / 1e9, 0., 0.), (.1, 0., 0.))
    else:
        _assert_step(core, message(dt, _FORWARD), 0, None, zero)


@pytest.mark.parametrize("boundary", ["rollback", "reset"])
def test_duplicate_zero_in_new_epoch(boundary):
    core = new_integrator()
    zero = (0., 0., 0.)
    _assert_step(core, message(_T, _FORWARD), _T, _T, (.01, 0., 0.), (.1, 0., 0.))
    _assert_step(core, message(0, _FORWARD) if boundary == "rollback" else None, None, None, zero)
    _assert_step(core, message(0, _FORWARD), 0, 0, zero)
    for _ in range(2):
        _assert_step(core, message(0, _FORWARD), 0, None, zero)
    _assert_step(core, message(1, _FORWARD), 1, 1, zero)
    _assert_step(core, message(2, _FORWARD), 2, 2, (1e-10, 0., 0.), (.1, 0., 0.))


@pytest.mark.parametrize("use_array", [False, True], ids=["list", "array"])
@pytest.mark.parametrize("barrier", ["none", "nan", "missing", "gap", "future"])
@pytest.mark.parametrize("wheels,twist", [
    ((100000, 100000, 100000, 100000), (.1, 0., 0.)),
    ((-100000, 100000, 100000, -100000), (0., .1, 0.)),
    ((-21909, 21909, -21909, 21909), (0., 0., .1)),
    ((21909, -21909, 21909, -21909), (0., 0., -.1)),
], ids=["forward", "left", "ccw", "cw"])
def test_duplicate_interval_matrix(use_array, barrier, wheels, twist):
    # Vận tốc vành bánh theo µm/s. Pose chuẩn từ hai khoảng 100 ms trên một trục.
    def packet(stamp, *, invalid=False, missing=False):
        rates = [u / 48500 for u in wheels]
        if invalid:
            rates[0] = math.nan
        return message(stamp, array("d", rates) if use_array else rates, NAMES[:-1] if missing else None)

    one = tuple(v * .1 for v in twist)
    two = tuple(v * .2 for v in twist)
    for repeats in range(1, 13):
        core = SimEvalWheelOdometryEmulator()
        _assert_step(core, packet(_S), _S, _S, (0., 0., 0.))
        _assert_step(core, packet(_T), _T, _T, one, twist)
        if barrier != "none":
            bad = {
                "nan": packet(_U, invalid=True),
                "missing": packet(_U, missing=True),
                "gap": packet(_T + 200_000_001),
                "future": packet(_FUTURE, invalid=True),
            }[barrier]
            _assert_step(core, bad, _T, None, one)
        for _ in range(repeats):
            _assert_step(core, packet(_T), _T, None, one)
        _assert_step(core, packet(_U), _U, _U, one)
        _assert_step(core, packet(_V), _V, _V, two, twist)


def test_invalid_chain_and_duplicates_preserve_all_pose_components():
    core = new_integrator()
    core.process(message(_T, [0., 1., 0., 0.]))
    pose = core.trusted_pose
    assert all(v != 0. for v in pose)
    for field, value in (("nanosec", -1), ("nanosec", 10**9), ("sec", 1.), ("sec", True)):
        bad = message(_U, _FORWARD)
        setattr(bad.header.stamp, field, value)
        _assert_step(core, bad, _T, None, pose)
    for bad in (NS(), message(_U, _FORWARD, [NAMES[0], *NAMES[:-1]]),
                message(_U, _FORWARD[:-1]), message(_U, [10**500, 0., 0., 0.]),
                message(_T, _FORWARD), message(_T, _FORWARD)):
        _assert_step(core, bad, _T, None, pose)
    _assert_step(core, message(_U, [0.] * 4), _U, _U, pose)
    _assert_step(core, message(_V, [0.] * 4), _V, _V, pose, (0., 0., 0.))
