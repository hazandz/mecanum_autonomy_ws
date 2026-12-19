"""Đối chứng OBS-001 bằng điểm tổng hợp, không cần ROS hoặc model."""

from dataclasses import replace
import math
import unittest

import numpy as np

from mecanum_nav_rl.observations.policy_reference_features import (
    PathIdentity, ReferenceBinding, ReferencePoint, encode_reference, verify_reference_features,
)
from mecanum_nav_rl.observations.v3_snapshot_types import (
    ActiveLifecycleConfigContext, LIFECYCLE_BARRIER_CONTRACT_ID,
)
from mecanum_nav_rl.observations import v3_snapshot_types as v3
from mecanum_nav_rl.observations.v3_observation_assembler import assemble_observation
from mecanum_nav_rl.observations.v3_snapshot_validation import validate_observation_inputs


class ReferenceTests(unittest.TestCase):
    def setUp(self):
        self.life = ActiveLifecycleConfigContext(LIFECYCLE_BARRIER_CONTRACT_ID, 1, 2, 3, "a" * 64)
        self.local = ReferenceBinding(self.life, "LOCAL_TASK_GOAL", "b" * 64, 10.0, "arena", None)
        self.path = PathIdentity("goal", 7, "map", "c" * 64)
        self.hybrid = ReferenceBinding(self.life, "ComputePathToPose", "b" * 64, 10.0, None, self.path)
        self.point = ReferencePoint(self.local, "base_link", "m", 0.5, 0.0, 100, 8000, 9000, True)
        self.clock = dict(odom_stamp_ns=105, ros_now_ns=110, steady_now_ns=8500,
                          max_skew_ns=5, max_age_ns=10)

    def encode(self, **changes):
        return encode_reference(replace(self.point, **changes), expected=self.local, **self.clock)

    def test_o1_scales_and_saturation(self):
        for scale, answers in [(10.0, (0, .05, .5, .6, 1, 1)), (5.0, (0, .1, 1, 1, 1, 1))]:
            # /5 chỉ là cấu hình tổng hợp để đối chiếu phép tính.
            binding = replace(self.local, scale_m=scale, schema_hash="f" * 64)
            for x, answer in zip((0., .5, 5., 6., 10., 12.), answers):
                result = encode_reference(replace(self.point, x=x, binding=binding),
                                          expected=binding, **self.clock)
                self.assertEqual(result, (np.float32(answer), 0., 1.))
            for x in (scale - 1e-5, scale + 1e-5):
                value = encode_reference(replace(self.point, binding=binding, x=x),
                                         expected=binding, **self.clock)[0]
                self.assertEqual(value, np.float32(min(x / scale, 1)))

    def test_o2_axes_quadrants_and_layout(self):
        for x, y in [(0., -0.), (1., 0.), (-1., 0.), (0., 1.), (0., -1.), (3., -4.), (-3., 4.)]:
            features = self.encode(x=x, y=y)
            d = math.sqrt(x*x + y*y)
            oracle = (d/10, y/d, x/d) if d else (0, 0, 1)
            np.testing.assert_allclose(features, oracle, atol=1e-7, rtol=0)
            self.assertTrue(all(type(v) is np.float32 for v in features))
            hybrid = encode_reference(replace(self.point, binding=self.hybrid, x=x, y=y),
                                      expected=self.hybrid, **self.clock)
            self.assertEqual(np.array(features).tobytes(), np.array(hybrid).tobytes())

    def test_o2_unchanged_v3_assembler_with_synthetic_snapshot(self):
        common = (v3.FRAME_TF_CONTRACT_ID, 1, 2, 3, "a"*64)
        sectors = tuple(n/72 for n in range(1, 73))
        velocity, last = (.2, -.3, .1), (-.5, .1, .25)
        reference = tuple(float(v) for v in self.encode(x=3., y=4.))
        inputs = validate_observation_inputs(
            context=self.life,
            lidar=v3.LidarSnapshot(v3.LIDAR_CONTRACT_ID, *common, "lidar_frame", sectors),
            local_reference=v3.LocalReferenceSnapshot(
                v3.LOCAL_REFERENCE_CONTRACT_ID, *common, "base_link", reference),
            measured_twist=v3.MeasuredTwistSnapshot(
                v3.MEASURED_TWIST_CONTRACT_ID, *common, "base_link", velocity),
            receipt=v3.FinalIssuedReceiptContext(
                LIFECYCLE_BARRIER_CONTRACT_ID, *common, "base_link", last))
        result = assemble_observation(inputs)
        self.assertTrue(result.ready)
        self.assertFalse(result.vector.flags.writeable)
        expected = np.array(sectors + (.5, .8, .6) + velocity + last, dtype=np.float32)
        self.assertEqual(result.vector.shape, (81,))
        self.assertEqual(result.vector.tobytes(), expected.tobytes())

    def test_o3_bad_domain(self):
        for value in (None, True, 0., -1., math.inf, math.nan):
            with self.assertRaises(ValueError):
                replace(self.local, scale_m=value)
        for value in (True, None, math.nan, math.inf, -math.inf):
            with self.assertRaises(ValueError):
                self.encode(x=value)
        with self.assertRaises(ValueError):
            self.encode(x=1.7e308, y=1.7e308)

    def test_o3_time_and_epoch(self):
        self.encode(stamp_ns=100, received_steady_ns=8500)
        for changes in (dict(stamp_ns=99), dict(stamp_ns=111), dict(received_steady_ns=8501),
                        dict(expiry_steady_ns=8500), dict(stamp_ns=True), dict(source_verified=False)):
            with self.assertRaises(ValueError):
                self.encode(**changes)
        for key in ("episode_generation", "runtime_generation", "reset_epoch", "config_hash"):
            life = replace(self.life, **{key: "f"*64 if key == "config_hash" else 8})
            with self.assertRaises(ValueError):
                self.encode(binding=replace(self.local, lifecycle=life))
        with self.assertRaises(ValueError):
            encode_reference(self.point, expected=self.local, **dict(self.clock, max_skew_ns=4))

    def test_o3_replan_cancel_or_mismatched_map(self):
        point = replace(self.point, binding=self.hybrid)
        for fields in (dict(sequence=8), dict(goal_id="new"), dict(map_hash="d"*64), dict(map_id="new")):
            active = replace(self.hybrid, path=replace(self.path, **fields))
            with self.assertRaises(ValueError):
                encode_reference(point, expected=active, **self.clock)
        with self.assertRaises(ValueError):
            encode_reference(point, expected=None, **self.clock)

    def test_o4_wrong_observer_and_ambiguous_values(self):
        for source in ("GATE_B", "STEP07_RESEARCH", "GROUND_TRUTH"):
            with self.assertRaises(ValueError):
                replace(self.local, source=source)
        for changes in (dict(frame="map"), dict(unit="normalized"), dict(binding=self.hybrid),
                        dict(binding=replace(self.local, scale_m=5.0)),
                        dict(binding=replace(self.local, scenario_id="other")),
                        dict(binding=replace(self.local, schema_hash="e"*64))):
            with self.assertRaises(ValueError):
                self.encode(**changes)
        for value in (.5, .1, .05):
            with self.assertRaises(ValueError):
                encode_reference((value, 0., 1.), expected=self.local, **self.clock)

    def test_r1_exact_string_types(self):
        class Disguised(str):
            def __ne__(self, other):
                return False

        for key, text in (("frame", "map"), ("unit", "normalized"),
                          ("frame", "base_link"), ("unit", "m")):
            with self.subTest(field=key, value=text), self.assertRaises(ValueError):
                self.encode(**{key: Disguised(text)})

    def test_r1_rotated_frame(self):
        # Robot tại (2, 3), quay +90°. Điểm (5, 7) trên bản đồ thành (4, −3).
        dx, dy = 5. - 2., 7. - 3.
        body = np.array([[0., 1.], [-1., 0.]]) @ (dx, dy)
        actual = self.encode(x=float(body[0]), y=float(body[1]))
        np.testing.assert_array_equal(actual, np.array([.5, -.6, .8], dtype=np.float32))

    def test_r1_age_future_and_skew_isolated(self):
        def pair(stamp, odom):
            return encode_reference(replace(self.point, stamp_ns=stamp), expected=self.local,
                                    **dict(self.clock, odom_stamp_ns=odom))

        for stamps in ((100, 100), (110, 110), (100, 105), (105, 110)):
            self.assertEqual(pair(*stamps), self.encode())
        # Hai lượt đầu không lệch nhau. Bốn lượt sau chỉ một nguồn ngoài hạn.
        for stamps in ((99, 99), (111, 111), (99, 100), (100, 99), (111, 110), (110, 111),
                       (100, 106), (106, 100)):
            with self.subTest(stamps=stamps), self.assertRaises(ValueError):
                pair(*stamps)
        for field in self.clock:
            with self.subTest(field=field), self.assertRaises(ValueError):
                encode_reference(self.point, expected=self.local, **dict(self.clock, **{field: True}))

    def test_r1_wrong_scale_with_typed_input(self):
        # Cùng một điểm 0,5 m. Cả ba bộ số đều hợp lệ về kiểu và miền giá trị.
        for scale, correct in ((10., .05), (5., .1)):
            binding = replace(self.local, scale_m=scale)
            point = replace(self.point, binding=binding)
            verify_reference_features((np.float32(correct), np.float32(0), np.float32(1)),
                                      point, expected=binding, **self.clock)
            for value in (.5, .1, .05):
                if value == correct:
                    continue
                triple = tuple(map(np.float32, (value, 0., 1.)))
                with self.subTest(scale=scale, value=value), self.assertRaisesRegex(ValueError, "thang"):
                    verify_reference_features(triple, point, expected=binding, **self.clock)
            other = replace(binding, scale_m=5. if scale == 10. else 10.)
            with self.assertRaises(ValueError):
                encode_reference(point, expected=other, **self.clock)

    def test_reference_oracle_from_metres_and_separate_schema(self):
        # Bản ghi chuẩn của fixture được ghim độc lập với binding do caller đưa vào.
        life = ActiveLifecycleConfigContext(LIFECYCLE_BARRIER_CONTRACT_ID, 1, 2, 3, "a"*64)
        pin = ReferenceBinding(life, "LOCAL_TASK_GOAL", "b"*64, 10., "arena", None)
        for x, y in ((0., 0.), (.5, 0.), (3., 4.), (4., -3.), (-3., 4.), (-3., -4.),
                     (0., 1.), (0., -1.), (-1., 0.), (10., 0.), (12., 0.),
                     (10. - 1e-5, 0.), (10. + 1e-5, 0.)):
            d = math.sqrt(x*x + y*y)
            geometric = (min(1., d/10.), y/d, x/d) if d else (0., 0., 1.)
            actual = encode_reference(replace(self.point, x=x, y=y), expected=pin, **self.clock)
            self.assertTrue(all(type(v) is np.float32 for v in actual))
            np.testing.assert_allclose(actual, geometric, rtol=0, atol=1e-7)
            self.assertEqual(actual[0], np.float32(geometric[0]))
        for bad in (dict(source_verified=1), dict(x=np.float32(.5)), dict(y=-math.inf)):
            with self.assertRaises(ValueError):
                encode_reference(replace(self.point, **bad), expected=pin, **self.clock)
        with self.assertRaises(ValueError):
            verify_reference_features((.05, 0., 1.), self.point, expected=pin, **self.clock)

    def test_shared_wrong_scale_and_double_normalization_need_external_pins(self):
        local = ReferenceBinding(self.life, "LOCAL_TASK_GOAL", "b"*64, 10., "arena", None)
        metres = .5
        expected = tuple(map(np.float32, (.05, 0., 1.)))
        wrong = replace(self.local, scale_m=5.)
        caller_point = replace(self.point, x=metres, binding=wrong)
        self.assertEqual(encode_reference(caller_point, expected=wrong, **self.clock),
                         tuple(map(np.float32, (.1, 0., 1.))))
        with self.assertRaises(ValueError):
            encode_reference(caller_point, expected=local, **self.clock)
        with self.assertRaises(ValueError):
            encode_reference(self.point, expected=wrong, **self.clock)
        mislabeled = replace(self.point, x=.05)
        self.assertEqual(encode_reference(mislabeled, expected=local, **self.clock)[0],
                         np.float32(.005))
        for bad_distance in (.005, .1):
            with self.assertRaises(ValueError):
                verify_reference_features(tuple(map(np.float32, (bad_distance, 0., 1.))),
                                          self.point, expected=local, **self.clock)
        verify_reference_features(expected, self.point, expected=local, **self.clock)

    def test_signed_zero_snapshot_layout_and_exact_verification(self):
        common = (v3.FRAME_TF_CONTRACT_ID, 1, 2, 3, "a"*64)
        sectors = tuple((i+1)/72 for i in range(72))
        velocity, last = (.2, -.3, .1), (-.5, .1, .25)
        for y, bits in ((0., "00000000"), (-0., "00000080")):
            p = replace(self.point, y=y)
            triple = encode_reference(p, expected=self.local, **self.clock)
            self.assertEqual(math.copysign(1., math.atan2(y, .5)), math.copysign(1., y))
            self.assertEqual(bool(np.signbit(triple[1])), bits == "00000080")
            self.assertEqual(np.asarray(triple, dtype="<f4").tobytes().hex(),
                             "cdcc4c3d" + bits + "0000803f")
            # Cùng biểu diễn được ghim theo IEEE-754, bao gồm dấu của zero.
            fixed = tuple(map(np.float32, (.05, y, 1.)))
            verify_reference_features(fixed, p, expected=self.local, **self.clock)
            with self.assertRaises(ValueError):
                verify_reference_features((fixed[0], -fixed[1], fixed[2]), p,
                                          expected=self.local, **self.clock)
            args = (v3.LOCAL_REFERENCE_CONTRACT_ID, *common, "base_link")
            with self.assertRaises(TypeError):
                v3.LocalReferenceSnapshot(*args, triple)
            inputs = validate_observation_inputs(
                context=self.life,
                lidar=v3.LidarSnapshot(v3.LIDAR_CONTRACT_ID, *common, "lidar_frame", sectors),
                local_reference=v3.LocalReferenceSnapshot(*args, tuple(map(float, triple))),
                measured_twist=v3.MeasuredTwistSnapshot(
                    v3.MEASURED_TWIST_CONTRACT_ID, *common, "base_link", velocity),
                receipt=v3.FinalIssuedReceiptContext(
                    LIFECYCLE_BARRIER_CONTRACT_ID, *common, "base_link", last))
            result = assemble_observation(inputs)
            self.assertTrue(result.ready)
            vec = result.vector
            self.assertEqual((vec.shape, vec.dtype, vec.nbytes), ((81,), np.dtype("float32"), 324))
            self.assertTrue(vec.flags.c_contiguous)
            self.assertFalse(vec.flags.writeable)
            expected = np.array(sectors + (.05, y, 1.) + velocity + last, dtype=np.float32)
            self.assertEqual(vec.tobytes(), expected.tobytes())
