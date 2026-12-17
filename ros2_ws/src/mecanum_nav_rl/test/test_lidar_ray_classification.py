"""L1–L3 · Dữ liệu tổng hợp, không suy ra thông số của X3."""

from dataclasses import replace
import math
import unittest

from mecanum_nav_rl.observations.lidar_ray_classification import (
    AngleRule, Geometry, HealthLimits, Ray, Scan, ScanProfile, classify_ray, classify_scan,
)


def fixture(count=144, source="synthetic"):
    delta = math.tau / count
    start = -math.pi + delta / 2
    geometry = Geometry(count, 0.1, 8.0, start, start + (count - 1) * delta, delta)
    limits = HealthLimits(0.0, 0.1, 0.0, 0.5)
    return (Scan(source, "lidar_frame", 100, geometry, (4.0,) * count, 3, True, frozenset()),
            ScanProfile(source, geometry, True, 1e-7, 10, limits, False, 3, AngleRule.FULL_TURN))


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

    def test_r1_sector_limit_and_nearest(self):
        step = math.tau / 144
        g = replace(self.scan.geometry, first=-math.pi, last=-math.pi + 143*step)
        raw = [4.] * 144
        raw[72:75] = (math.inf, math.inf, .2)
        scan = replace(self.scan, geometry=g, ranges=tuple(raw))
        pin = replace(self.profile, geometry=g, limits=HealthLimits(0., .1, 0., .7))
        out = classify_scan(scan, pin, now_ns=100)
        self.assertEqual(out.reasons, ("sector_limit",))
        self.assertIsNone(out.sectors)
        self.assertEqual(out.by_sector[36].no_return, 1.)
        self.assertEqual(out.by_sector[37].no_return, 0.)
        raw[72] = 4.
        out = classify_scan(replace(scan, ranges=tuple(raw)), pin, now_ns=100)
        self.assertEqual(out.sectors[36:38], (.5, .025))

    def test_r1_nominal_grids_in_both_directions(self):
        for n in (72, 144):
            scan, pin = fixture(n)
            step = math.tau/n
            # Đối chứng bằng số nguyên theo đơn vị nửa độ, độc lập với hàm chia vùng.
            raw = tuple((i + 4)/32 for i in range(n))
            mins = [8.] * 72
            for i, value in enumerate(raw):
                degrees_twice = -360 + i * (720 // n)
                j = (degrees_twice + 360) // 10
                mins[j] = min(mins[j], value)
            for reverse in (False, True):
                with self.subTest(count=n, reverse=reverse):
                    last = -math.pi + (n-1)*step
                    g = replace(scan.geometry, first=last if reverse else -math.pi,
                                last=-math.pi if reverse else last,
                                increment=-step if reverse else step)
                    sample = replace(scan, geometry=g, ranges=raw[::-1] if reverse else raw)
                    out = classify_scan(sample, replace(pin, geometry=g), now_ns=100)
                    self.assertEqual(out.sectors, tuple(d/8 for d in mins))

    def test_r1_mismatched_b2_field(self):
        scan, pin = fixture(500, "B2_GENERIC_2D_V1")
        g = replace(scan.geometry, first=math.radians(-176), last=math.radians(176),
                    increment=math.radians(352)/499)
        with self.assertRaises(ValueError):
            classify_scan(replace(scan, geometry=g), replace(pin, geometry=g), now_ns=100)

    def test_r1_global_only_and_unconditional_rejection(self):
        raw = [4.] * 144
        raw[:32:2] = [math.inf]*16
        out = self.run_scan(*raw)
        self.assertEqual(out.total.no_return, 16/144)
        self.assertEqual(out.reasons, ("global_limit",))
        for values, reason in (((math.inf,)*144, "all_no_return"), ((math.nan,), "invalid_ray")):
            out = self.run_scan(*values, limits=HealthLimits(1., 1., 1., 1.))
            self.assertEqual(out.reasons, (reason,))
            self.assertIsNone(out.sectors)

    def test_r1_adjacent_floats_full_scan_and_wrap(self):
        for n in (72, 144):
            scan, pin = fixture(n)
            for sign in (-1, 1):
                step = sign * math.tau/n
                for deg in (-175, 0, 5, 175):
                    edge = math.radians(deg)
                    for side in (-1, 0, 1):
                        a = math.nextafter(edge, side*math.inf) if side else edge
                        g = replace(scan.geometry, first=a, last=a+(n-1)*step, increment=step)
                        sample = replace(scan, geometry=g, ranges=(.25,) + (4.,)*(n-1))
                        out = classify_scan(sample, replace(pin, geometry=g), now_ns=100)
                        expected = (deg + 180)//5 - int(side < 0)
                        self.assertEqual(out.sectors.index(.25/8), expected)
        for angle in (math.pi, -math.pi):
            g = replace(scan.geometry, first=angle, last=angle+(n-1)*step, increment=step)
            out = classify_scan(replace(sample, geometry=g), replace(pin, geometry=g), now_ns=100)
            self.assertEqual(out.sectors[0], .25/8)

    def test_r1_pinned_rule_and_measured_geometry(self):
        for rule in (None, "full_turn_v1"):
            with self.assertRaises(ValueError):
                self.run_scan(angle_rule=rule)
        g = self.scan.geometry
        changed = replace(g, increment=math.nextafter(g.increment, 1.))
        with self.assertRaises(ValueError):
            classify_scan(replace(self.scan, geometry=changed), self.profile, now_ns=100)
        with self.assertRaises(ValueError):
            self.run_scan(angle_rule=AngleRule.MEASURED)
        pin = replace(self.profile, geometry=changed, angle_rule=AngleRule.MEASURED)
        result = classify_scan(replace(self.scan, geometry=changed), pin, now_ns=100)
        self.assertEqual(result.sectors, (.5,) * 72)

    @staticmethod
    def _full_scan(geometry, raw, *, inclusive=True, tol=1e-7):
        scan, pin = fixture(len(raw))
        limits = HealthLimits(0., .1, 0., .7)
        return classify_scan(replace(scan, geometry=geometry, ranges=tuple(raw)),
                             replace(pin, geometry=geometry, inclusive=inclusive,
                                     angle_tolerance=tol, limits=limits), now_ns=100)

    def test_r2_shifted_limit_invariant(self):
        d = math.tau / 144
        first = -math.pi + d
        raw = [4.] * 144
        raw[71:74] = math.inf, math.inf, .2
        for reverse in (False, True):
            g = (Geometry(144, .1, 8., math.pi, first, -d) if reverse
                 else Geometry(144, .1, 8., first, math.pi, d))
            with self.subTest(reverse=reverse):
                out = self._full_scan(g, raw[::-1] if reverse else raw, tol=0.)
                self.assertEqual(out.reasons, ("sector_limit",))
                self.assertIsNone(out.sectors)
                self.assertEqual(out.total.no_return, 2/144)
                self.assertEqual([r.no_return for r in out.by_sector[35:38]], [0., 1., 0.])
                valid = raw.copy()
                valid[71] = 4.
                out = self._full_scan(g, valid[::-1] if reverse else valid, tol=0.)
                self.assertEqual(out.reasons, ())
                self.assertEqual(out.by_sector[36].no_return, .5)
                self.assertEqual(out.sectors[35:38], (.5, .5, .025))

    def test_r2_all_cyclic_phases_with_integer_oracle(self):
        # Dùng đơn vị nửa độ nguyên, độc lập với cách làm tròn biên của hàm.
        for n in (72, 144):
            delta = 720 // n
            values = tuple((i+4)/32 for i in range(n))
            expected = tuple(values[j*n//72]/8 for j in range(72))
            for shift in range(n):
                for sign in (1, -1):
                    start = shift if sign == 1 else (shift - 1) % n
                    if sign == -1 and start == 0:
                        start = n  # +π và −π cùng biểu diễn một tia.
                    angles = [-360 + (start + sign*i)*delta for i in range(n)]
                    raw = [values[((a+360) % 720)//delta] for a in angles]
                    for inclusive in (True, False):
                        end = angles[-1] if inclusive else angles[-1] + sign*delta
                        g = Geometry(n, .1, 8., math.radians(angles[0]/2),
                                     math.radians(end/2), sign*math.tau/n)
                        out = self._full_scan(g, raw, inclusive=inclusive)
                        self.assertEqual(out.sectors, expected, (n, shift, sign, inclusive))

    def test_r2_reversed_pair_around_seam(self):
        # Đảo chính xác hai đầu và dấu bước góc.
        for n in (72, 144, 360, 500):
            step = math.tau / n
            for fraction in (0., .125, .5, .875, 1.):
                low = -math.pi + fraction*step
                high = math.pi - (1-fraction)*step
                raw = [math.inf if i % 17 == 0 else .25 + i/100 for i in range(n)]
                a = self._full_scan(Geometry(n, .1, 8., low, high, step), raw)
                b = self._full_scan(Geometry(n, .1, 8., high, low, -step), raw[::-1])
                self.assertEqual(a.classes, b.classes[::-1])
                self.assertEqual(a.total, b.total)
                self.assertEqual(a.by_sector, b.by_sector)
                self.assertEqual(a.reasons, b.reasons)
                self.assertEqual(a.sectors, b.sectors)

    def test_r2_first_ray_on_both_sides_of_half_sector(self):
        # Góc kề −177,5° có thể đẩy tia kế tiếp sang vùng bên cạnh.
        mid = math.radians(-177.5)
        step = math.tau / 144
        for first, sector in ((math.nextafter(mid, -math.inf), 0), (mid, 1),
                              (math.nextafter(mid, math.inf), 1)):
            g = Geometry(144, .1, 8., first, first+143*step, step)
            out = self._full_scan(g, [4., .25] + [4.]*142)
            self.assertEqual(out.sectors.index(.25/8), sector)

    def test_r2_repeated_endpoint(self):
        for n in (72, 144):
            raw = [4.] * (n + 1)
            raw[-1] = .25
            for sign in (1, -1):
                g = Geometry(n+1, .1, 8., -sign*math.pi, sign*math.pi, sign*math.tau/n)
                out = self._full_scan(g, raw if sign == 1 else raw[::-1])
                self.assertEqual(out.sectors, (.25/8,) + (.5,)*71)

    def test_r2_conflicting_inclusive_endpoints(self):
        # Cùng một cặp mốc có thể nằm trong dung sai hình học nhưng cho hai
        # vùng khác nhau tại +π. Không để chiều quét quyết định bên được tin.
        d = math.tau/144
        low = math.nextafter(-math.pi+d, -math.inf)
        for a, b, step in ((low, math.pi, d), (math.pi, low, -d)):
            with self.assertRaises(ValueError):
                self._full_scan(Geometry(144, .1, 8., a, b, step), [4.]*144)

    def test_r2_non_divisible_grid_with_nearest_and_ratios(self):
        # 500 tia, 72 vùng. Tính theo microđộ nguyên, không dùng hàm chia góc.
        n = 500
        raw = [math.inf if i % 19 == 0 else .25 + (i % 121)/16 for i in range(n)]
        bins = [[] for _ in range(72)]
        for i, distance in enumerate(raw):
            angle = -180_000_000 + i*720_000
            bins[(angle + 180_000_000)//5_000_000].append(distance)
        expected = tuple(min(group)/8 for group in bins)
        ratios = [group.count(math.inf)/len(group) for group in bins]
        for reverse in (False, True):
            d = math.tau / n
            first, last = -math.pi, math.radians(179.28)
            g = (Geometry(n, .1, 8., last, first, -d) if reverse
                 else Geometry(n, .1, 8., first, last, d))
            out = self._full_scan(g, raw[::-1] if reverse else raw)
            self.assertEqual(out.sectors, expected)
            self.assertEqual([r.no_return for r in out.by_sector], ratios)
