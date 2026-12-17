"""L1–L3 · Dữ liệu tổng hợp, không suy ra thông số của X3."""

from dataclasses import replace
import math
import unittest

from mecanum_nav_rl.observations.lidar_ray_classification import (
    Geometry, HealthLimits, Ray, Scan, ScanProfile, classify_ray, classify_scan,
)


def fixture(count=144, source="synthetic"):
    delta = math.tau / count
    start = -math.pi + delta / 2
    geometry = Geometry(count, 0.1, 8.0, start, start + (count - 1) * delta, delta)
    limits = HealthLimits(0.0, 0.1, 0.0, 0.5)
    return (Scan(source, "lidar_frame", 100, geometry, (4.0,) * count, 3, True, frozenset()),
            ScanProfile(source, geometry, True, 1e-7, 10, limits, False, 3))


class LidarTests(unittest.TestCase):
    def setUp(self):
        self.scan, self.profile = fixture()

    def run_scan(self, *first, **overrides):
        raw = first + self.scan.ranges[len(first):]
        return classify_scan(replace(self.scan, ranges=raw), replace(self.profile, **overrides), now_ns=110)

    def test_l1_limits(self):
        for v in (math.nan, -math.inf, -1., 0., -0.):
            self.assertEqual(classify_ray(v, 0., 8.), (Ray.INVALID, 8.))
        self.assertEqual(classify_ray(math.nextafter(.1, 0.), .1, 8.), (Ray.NEAR, .1))
        for v in (.1, math.nextafter(.1, 1.), math.nextafter(8., 1.), 8.):
            self.assertEqual(classify_ray(v, .1, 8.), (Ray.VALID, v))
        for v in (math.nextafter(8., math.inf), math.inf):
            self.assertEqual(classify_ray(v, .1, 8.), (Ray.NO_RETURN, 8.))
        for v in (None, True, "3"):
            with self.assertRaises(ValueError):
                classify_ray(v, .1, 8.)

    def test_l1_invalid_counts_and_no_partial_vector(self):
        result = self.run_scan(.01, math.nan, math.inf, 8.1)
        self.assertEqual(result.total.invalid, 2/144)
        self.assertEqual(result.total.no_return, 2/144)
        self.assertIn("invalid_ray", result.reasons)
        self.assertIsNone(result.sectors)

    def test_l1_nearest_wins(self):
        result = self.run_scan(math.inf, .5, 3., 2.)
        self.assertEqual(result.reasons, ())
        self.assertEqual(result.sectors, (.0625, .25) + (.5,) * 70)
        self.assertEqual(result.by_sector[0].no_return, .5)
        self.assertEqual(self.scan.ranges, (4.,)*144)

    def test_l2_angular_edges(self):
        from mecanum_nav_rl.observations.lidar_ray_classification import _sector
        self.assertEqual(_sector(math.pi), 0)
        self.assertEqual(_sector(-math.pi), 0)
        for i in range(1, 72):
            edge = math.radians(-180 + 5*i)
            self.assertEqual(_sector(edge), i)
            self.assertEqual(_sector(math.nextafter(edge, -math.inf)), i-1)
            self.assertEqual(_sector(math.nextafter(edge, math.inf)), i)

    def test_l2_coverage_and_endpoint(self):
        scan, profile = fixture(71)
        result = classify_scan(scan, profile, now_ns=100)
        self.assertIn("missing_sector", result.reasons)
        self.assertIsNone(result.sectors)
        scan, profile = fixture(72)
        self.assertEqual(classify_scan(scan, profile, now_ns=100).sectors, (.5,) * 72)
        with self.assertRaises(ValueError):
            classify_scan(scan, replace(profile, inclusive=False), now_ns=100)
        g = replace(scan.geometry, last=scan.geometry.first + math.tau)
        self.assertEqual(classify_scan(replace(scan, geometry=g),
                                       replace(profile, inclusive=False, geometry=g),
                                       now_ns=100).sectors, (.5,) * 72)

    def test_l2_reversed_geometry_requires_matching_profile(self):
        g = self.scan.geometry
        inv = replace(g, first=g.last, last=g.first, increment=-g.increment)
        reverse = replace(self.scan, geometry=inv, ranges=(1.,) + (4.,)*143)
        with self.assertRaises(ValueError):
            classify_scan(reverse, self.profile, now_ns=100)
        out = classify_scan(reverse, replace(self.profile, geometry=inv), now_ns=100)
        self.assertEqual(out.sectors, (.5,)*71 + (.125,))

    def test_l2_metadata_source_and_time(self):
        g = self.scan.geometry
        for change in (dict(count=0), dict(first=math.inf), dict(last=math.nan),
                       dict(increment=0.), dict(increment=g.increment*1.001),
                       dict(last=g.last+g.increment), dict(minimum=0.), dict(maximum=9.)):
            with self.assertRaises(ValueError):
                classify_scan(replace(self.scan, geometry=replace(g, **change)), self.profile, now_ns=100)
        for change in (dict(frame="lidar"), dict(source="other"), dict(stamp_ns=111),
                       dict(stamp_ns=99), dict(ranges=())):
            with self.assertRaises(ValueError):
                classify_scan(replace(self.scan, **change), self.profile, now_ns=110)

    def test_l3_same_ray_different_admission(self):
        strict = self.run_scan(8.1, 1.)
        observer = self.run_scan(8.1, 1., allow_above_max=True)
        self.assertEqual(strict.classes, observer.classes)
        self.assertEqual(strict.reasons, ("above_max",))
        self.assertIsNone(strict.sectors)
        self.assertEqual(observer.sectors[0], .125)
        scan, pin = fixture(500, "B2_GENERIC_2D_V1")
        self.assertEqual(len(classify_scan(scan, pin, now_ns=100).sectors), 72)
        with self.assertRaises(ValueError):
            classify_scan(scan, replace(pin, allow_above_max=True), now_ns=100)

    def test_l3_blind_region_even_when_global_rate_low(self):
        result = self.run_scan(math.inf, math.inf)
        self.assertLess(result.total.no_return, self.profile.limits.no_return)
        self.assertEqual(result.reasons, ("sector_limit",))
        self.assertIsNone(result.sectors)
        self.assertIsNone(self.run_scan(limits=None).sectors)
        permissive = HealthLimits(1., 1., 1., 1.)
        empty = self.run_scan(*((math.inf, 9.)*72), limits=permissive, allow_above_max=True)
        self.assertIn("all_no_return", empty.reasons)
        self.assertIsNone(empty.sectors)
        with self.assertRaises(ValueError):
            replace(permissive, invalid=math.nan)

    def test_l3_source_and_visibility_are_separate_from_ray_values(self):
        for change in (dict(generation=2), dict(source_verified=False), dict(blind_sectors=None),
                       dict(blind_sectors=frozenset({72}))):
            with self.assertRaises(ValueError):
                classify_scan(replace(self.scan, **change), self.profile, now_ns=100)
        hidden = replace(self.scan, blind_sectors=frozenset({7}))
        result = classify_scan(hidden, self.profile, now_ns=100)
        self.assertEqual(result.reasons, ("blind_sector",))
        self.assertIsNone(result.sectors)
