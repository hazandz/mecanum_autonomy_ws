"""E1–E4 · Chỉ sử dụng lượt, điều kiện và mã băm tổng hợp."""

from dataclasses import replace
from itertools import product
import math
import unittest

from mecanum_nav_rl.core.evaluation_attempts import (
    Attempt, Cell, Controller, Outcome, Pins, check_preregistration,
    paired_comparison, summarize,
)


DWB, HYBRID = Controller.DWB, Controller.HYBRID
GOAL, CRASH, INFRA = Outcome.GOAL, Outcome.COLLISION, Outcome.INFRA
PINS = Pins(*(c * 64 for c in "abcdef0"))


def attempt(n, outcome, controller=HYBRID, seed=0, family="a"):
    return Attempt(
        f"{seed}-{family}-{n}-{controller.name}", Cell(seed, family, "case", 42, n),
        controller, "1"*64, PINS.dwb_config if controller is DWB else PINS.hybrid_config, 10,
        frozenset() if outcome is INFRA else frozenset({outcome}),
        outcome is not INFRA, outcome is INFRA, outcome is CRASH, False, 2., 4.,
    )


def summary(rows, retries=False):
    return summarize(rows, controller=HYBRID, include_retries=retries)


def sample():
    # Mỗi seed có hai họ. Họ a có hai cặp thắng, họ b có một cặp thua.
    return [attempt(n, result, mode, seed, family)
            for seed in range(3)
            for family, n in (("a", 0), ("a", 1), ("b", 0))
            for mode in (HYBRID, DWB)
            for result in [GOAL if (family == "a") == (mode is HYBRID) else CRASH]]


class EvaluationTests(unittest.TestCase):
    def setUp(self):
        self.registration = dict(approved=PINS, observed=PINS, signature_verified=True,
                                 approved_ns=9, first_access_ns=10, resolved=True, dwb_final=True,
                                 hybrid_final=True, normalizer_frozen=True,
                                 development_families=frozenset({"dev"}),
                                 evaluation_families=frozenset({"held"}))
        self.rows = sample()
        self.plan = {r.cell: r.conditions_hash for r in self.rows}

    def compare(self, rows):
        return paired_comparison(rows, planned=self.plan, pins=PINS)

    def test_e1_pins_family_and_normalizer(self):
        check_preregistration(**self.registration)
        for field in ("acceptance", "scorer", "manifest", "dwb_config", "hybrid_config",
                      "models_and_normalizers", "pairing"):
            changed = replace(PINS, **{field: "9"*64})
            with self.assertRaises(ValueError):
                check_preregistration(**dict(self.registration, observed=changed))
        for change in (dict(evaluation_families=frozenset({"dev"})), dict(resolved=False),
                       dict(normalizer_frozen=False), dict(dwb_final=False), dict(hybrid_final=False)):
            with self.assertRaises(ValueError):
                check_preregistration(**dict(self.registration, **change))
        with self.assertRaises(ValueError):
            replace(PINS, acceptance="TBD_PROJECT_ACCEPTANCE")
        with self.assertRaises(ValueError):
            replace(PINS, dwb_config=PINS.hybrid_config)

    def test_e2_attempt_denominators(self):
        rows = [attempt(i, event) for i, event in enumerate([GOAL]*6+[CRASH]*2+[INFRA]*2)]
        result = summary(rows)
        self.assertEqual((result.attempted, result.valid, result.successes), (10, 8, 6))
        self.assertEqual((result.policy_success, result.end_to_end_success, result.infrastructure_rate),
                         (.75, .60, .20))
        self.assertEqual(result.collision_bounds, (.2, .2))
        self.assertIsNone(summary([]).end_to_end_success)
        infra = summary([attempt(0, INFRA)])
        self.assertEqual(infra.infrastructure_rate, 1.)
        self.assertIsNone(infra.spl)
        self.assertIsNone(infra.policy_success)

    def test_e2_late_or_early_log_loss_preserves_collision(self):
        rows = [attempt(i, GOAL) for i in range(9)]
        late = replace(attempt(9, CRASH), infrastructure_error=True)
        early = replace(late, result_verified=False, intervention=None)
        for record, conditional, auxiliary in ((late, .9, 1), (early, 1., 0)):
            report = summary(rows + [record])
            self.assertEqual(report.collision_bounds, (.1, .1))
            self.assertEqual(report.end_to_end_success, .9)
            self.assertEqual(report.policy_success, conditional)
            self.assertEqual(report.auxiliary_errors, auxiliary)
        self.assertEqual(summary(rows+[early]).intervention_bounds, (0., .1))

    def test_e2_precedence_and_invalid_claims(self):
        order = [CRASH, GOAL, Outcome.OUT, Outcome.STUCK, Outcome.TIMEOUT]
        for i, outcome in enumerate(order):
            row = replace(attempt(i, outcome), events=frozenset(order[i:]))
            self.assertEqual(row.outcome, outcome)
        for change in (dict(collision=True), dict(events=frozenset()), dict(path_m=None),
                       dict(shortest_m=0.), dict(path_m=math.nan), dict(result_verified=False)):
            with self.assertRaises(ValueError):
                replace(attempt(1, GOAL), **change)

    def test_e2_retry_keeps_parent_and_replaying_log_is_not_a_new_attempt(self):
        first = attempt(1, INFRA)
        retry = replace(attempt(1, GOAL), attempt_id="retry", parent_id=first.attempt_id, started_ns=11)
        self.assertEqual(summary([first, retry]).end_to_end_success, 0.)
        self.assertEqual(summary([retry, first], True).end_to_end_success, .5)
        for invalid in ([first, first], [retry], [first, replace(retry, started_ns=10)],
                        [first, replace(retry, parent_id=None)],
                        [first, replace(retry, parent_id="retry")]):
            with self.assertRaises(ValueError):
                summary(invalid)

    def test_e3_spl(self):
        self.assertEqual(summary([attempt(0, GOAL), attempt(1, CRASH)]).spl, .25)
        self.assertEqual(summary([replace(attempt(0, GOAL), path_m=1.)]).spl, 1.)

    def test_e3_weights_and_order(self):
        report = self.compare(self.rows)
        self.assertEqual(report.delta, 0.)
        self.assertEqual(report.by_seed, ((0, 0.), (1, 0.), (2, 0.)))
        self.assertEqual(self.compare(reversed(self.rows)), report)
        self.assertEqual(report.interval95, (-1., 1.))

    def test_e3_swap_and_infrastructure_failure(self):
        rows = [replace(r, events=frozenset({GOAL}), collision=False)
                if r.controller is HYBRID else replace(r, result_verified=False,
                                                       infrastructure_error=True) for r in self.rows]
        swapped = [replace(r, controller=DWB, config_hash=PINS.dwb_config) if r.controller is HYBRID
                   else replace(r, controller=HYBRID, config_hash=PINS.hybrid_config) for r in rows]
        self.assertEqual(self.compare(rows).delta, 1.)
        self.assertEqual(self.compare(swapped).delta, -1.)
        self.assertEqual(self.compare(rows).sample_std, 0.)
        self.assertLess(self.compare(rows).interval95[0], 0.)

    def test_e3_interval_uses_independent_blocks(self):
        rows = [attempt(0, GOAL if seed % 2 == 0 else CRASH, mode, seed)
                for seed in range(185) for mode in (DWB, HYBRID)]
        result = paired_comparison(rows, planned={r.cell: r.conditions_hash for r in rows}, pins=PINS)
        self.assertTrue(.199 < result.interval95[1] < .2)
        self.assertEqual(result.interval95[0], -result.interval95[1])

    def test_e3b_three_seed_null_all_eight_cases(self):
        # DWB đạt 1/2. Mỗi khối Hybrid thắng cả hai hoặc thua cả hai.
        # Khi hai khả năng ngang nhau, chênh lệch kỳ vọng bằng 0.
        for choices in product((GOAL, CRASH), repeat=3):
            rows = []
            for seed, hybrid in enumerate(choices):
                for n, baseline in enumerate((GOAL, CRASH)):
                    rows.extend((attempt(n, baseline, DWB, seed), attempt(n, hybrid, HYBRID, seed)))
            report = paired_comparison(rows, planned={r.cell: r.conditions_hash for r in rows}, pins=PINS)
            self.assertAlmostEqual(report.delta, choices.count(GOAL)/3 - .5)
            self.assertLessEqual(report.interval95[0], 0)
            self.assertGreaterEqual(report.interval95[1], 0)

    def test_e4_retry_does_not_repair_original_pair_or_change_primary_score(self):
        item = next(r for r in self.rows if r.controller is HYBRID and r.outcome is CRASH)
        retry = replace(item, attempt_id="another", parent_id=item.attempt_id,
                        started_ns=20, collision=False, events=frozenset({GOAL}))
        self.assertEqual(self.compare(self.rows), self.compare(self.rows + [retry]))
        with self.assertRaises(ValueError):
            self.compare([r for r in self.rows if r != item] + [retry])
        with self.assertRaises(ValueError):
            summary([item, replace(attempt(99, GOAL), config_hash="9"*64)])

    def test_e4_incomplete_pairs_configuration_and_missing_approval(self):
        for change in (dict(signature_verified=False), dict(signature_verified=1),
                       dict(approved_ns=10), dict(approved_ns=None)):
            with self.assertRaises(ValueError):
                check_preregistration(**dict(self.registration, **change))
        for rows in (self.rows[1:], self.rows[2:], self.rows+[self.rows[0]],
                     [replace(self.rows[0], conditions_hash="e"*64)]+self.rows[1:],
                     [replace(self.rows[0], config_hash=PINS.dwb_config)]+self.rows[1:]):
            with self.assertRaises(ValueError):
                self.compare(rows)
        for rows in (self.rows[2:], self.rows[:12]):
            with self.assertRaises(ValueError):
                paired_comparison(rows, planned={r.cell: r.conditions_hash for r in rows}, pins=PINS)
