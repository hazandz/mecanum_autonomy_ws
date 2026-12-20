"""E1–E4 · Chỉ sử dụng lượt, điều kiện và mã băm tổng hợp."""

from dataclasses import replace
from hashlib import sha256
from itertools import product
import json
import math
import unittest

from mecanum_nav_rl.core.evaluation_attempts import (
    Attempt, Cell, Controller, Outcome, Pins, check_preregistration,
    paired_comparison, summarize,
)


DWB, HYBRID = Controller.DWB, Controller.HYBRID
GOAL, CRASH, INFRA = Outcome.GOAL, Outcome.COLLISION, Outcome.INFRA
def oracle_hash(plan):
    # Tuần tự hóa độc lập theo thứ tự trường đã khóa, không gọi hàm được thử.
    cells = [[c.training_seed, c.family, c.scenario, c.evaluation_seed, c.replicate,
              plan[c]] for c in plan]
    names = sorted({c.family for c in plan})
    body = ["pairing-v1", ["dev"], names, sorted(cells)]
    return sha256(json.dumps(body, separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()


REFERENCE = {Cell(seed, family, "case", 42, n): "1"*64 for seed in range(3)
             for family, n in (("a", 0), ("a", 1), ("b", 0))}
PINS = Pins(*(c * 64 for c in "abcdef"), oracle_hash(REFERENCE))


def attempt(n, outcome, controller=HYBRID, seed=0, family="a"):
    return Attempt(
        f"{seed}-{family}-{n}-{controller.name}", Cell(seed, family, "case", 42, n),
        controller, "1"*64, PINS.dwb_config if controller is DWB else PINS.hybrid_config, 10,
        frozenset() if outcome is INFRA else frozenset({outcome}),
        outcome is not INFRA, outcome is INFRA, outcome is CRASH, False, 2., 4.,
        sha256(f"raw/{seed}/{family}/{n}/{controller.name}".encode()).hexdigest(),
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
                                 evaluation_families=frozenset({"a", "b"}))
        self.rows = sample()
        self.plan = {r.cell: r.conditions_hash for r in self.rows}

    def compare(self, rows):
        return paired_comparison(rows, planned=self.plan, pins=PINS, registration=self.registration)

    def independent_plan(self, rows):
        plan = {r.cell: r.conditions_hash for r in rows}
        pins = replace(PINS, pairing=oracle_hash(plan))
        reg = dict(self.registration, approved=pins, observed=pins,
                   evaluation_families=frozenset(c.family for c in plan))
        return paired_comparison(rows, planned=plan, pins=pins, registration=reg)

    def test_e1_pins_family_and_normalizer(self):
        check_preregistration(planned=self.plan, **self.registration)
        for field in ("acceptance", "scorer", "manifest", "dwb_config", "hybrid_config",
                      "models_and_normalizers", "pairing"):
            changed = replace(PINS, **{field: "9"*64})
            with self.assertRaises(ValueError):
                check_preregistration(planned=self.plan, **dict(self.registration, observed=changed))
        for change in (dict(evaluation_families=frozenset({"dev"})), dict(resolved=False),
                       dict(normalizer_frozen=False), dict(dwb_final=False), dict(hybrid_final=False)):
            with self.assertRaises(ValueError):
                check_preregistration(planned=self.plan, **dict(self.registration, **change))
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
        retry = replace(attempt(1, GOAL), attempt_id="retry", evidence_hash="7"*64, parent_id=first.attempt_id, started_ns=11)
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
        result = self.independent_plan(rows)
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
            report = self.independent_plan(rows)
            self.assertAlmostEqual(report.delta, choices.count(GOAL)/3 - .5)
            self.assertLessEqual(report.interval95[0], 0)
            self.assertGreaterEqual(report.interval95[1], 0)

    def test_e4_retry_does_not_repair_original_pair_or_change_primary_score(self):
        item = next(r for r in self.rows if r.controller is HYBRID and r.outcome is CRASH)
        retry = replace(item, attempt_id="another", evidence_hash="7"*64, parent_id=item.attempt_id,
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
                check_preregistration(planned=self.plan, **dict(self.registration, **change))
        for rows in (self.rows[1:], self.rows[2:], self.rows+[self.rows[0]],
                     [replace(self.rows[0], conditions_hash="e"*64)]+self.rows[1:],
                     [replace(self.rows[0], config_hash=PINS.dwb_config)]+self.rows[1:]):
            with self.assertRaises(ValueError):
                self.compare(rows)
        for rows in (self.rows[2:], self.rows[:12]):
            with self.assertRaises(ValueError):
                self.independent_plan(rows)

    def test_r1_registered_cells(self):
        self.assertEqual(self.compare(self.rows).delta, 0.)
        for case, rows in (
                ("family", [r for r in self.rows if r.cell.family != "b"]),
                ("replicate", [r for r in self.rows if r.cell.replicate != 1]),
                ("condition", [replace(r, conditions_hash="8"*64) for r in self.rows])):
            with self.subTest(case=case):
                plan = {r.cell: r.conditions_hash for r in rows}
                with self.assertRaises(ValueError):
                    paired_comparison(rows, planned=plan, pins=PINS, registration=self.registration)
                # Ngay cả khi sửa luôn danh sách họ, pin cũ phải chặn trước đọc lượt.
                reg = dict(self.registration, evaluation_families=frozenset(c.family for c in plan))
                with self.assertRaisesRegex(ValueError, "mã băm"):
                    paired_comparison(None, planned=plan, pins=PINS, registration=reg)

    def test_r1_preregistration_and_snapshot(self):
        for reg in ({}, dict(self.registration, signature_verified=False),
                    dict(self.registration, evaluation_families=frozenset({"held"})),
                    dict(self.registration, development_families=frozenset({"new"}))):
            with self.assertRaises(ValueError):
                paired_comparison(self.rows, planned=self.plan, pins=PINS, registration=reg)

        def shrinking():
            for cell in list(self.plan):
                if cell.family == "b":
                    del self.plan[cell]
            yield from (r for r in self.rows if r.cell.family == "a")

        self.plan = dict(reversed(list(self.plan.items())))
        self.assertEqual(self.compare(self.rows).delta, 0.)
        with self.assertRaisesRegex(ValueError, "Thiếu ô"):
            self.compare(shrinking())

    def test_r1_unique_evidence(self):
        left, right = (i for i, row in enumerate(self.rows) if row.controller is DWB
                       and row.cell.family == "a" and row.cell.training_seed == 0)
        rows = self.rows.copy()
        rows[right] = replace(rows[right], evidence_hash=rows[left].evidence_hash)
        with self.assertRaisesRegex(ValueError, "Dùng lại"):
            self.compare(rows)
        with self.assertRaises(ValueError):
            replace(rows[left], evidence_hash="")

    def test_r1_controller_failure(self):
        row = attempt(0, Outcome.CONTROLLER_FAILURE)
        result = summary([row])
        self.assertEqual((result.valid, result.successes, result.infrastructure_rate,
                          result.spl), (1, 0, 0., 0.))
        with self.assertRaises(ValueError):
            replace(row, events=row.events | {GOAL})
        collision = replace(row, events=row.events | {GOAL, CRASH}, collision=True)
        self.assertEqual(collision.outcome, CRASH)

    def test_r1_nonzero_sample_std_and_unclipped_interval(self):
        # 50 khối +1 và 50 khối −1. Tổng bình phương độ lệch là 100.
        rows = [attempt(0, GOAL if (seed < 50) == (mode is HYBRID) else CRASH, mode, seed)
                for seed in range(100) for mode in (DWB, HYBRID)]
        report = self.independent_plan(rows)
        self.assertEqual(report.delta, 0.)
        self.assertAlmostEqual(report.sample_std, math.sqrt(100/99))
        lo, hi = report.interval95
        self.assertAlmostEqual(lo, -.2716203031481239)
        self.assertAlmostEqual(hi, .2716203031481239)


class AttemptSpy:
    """Đếm cả lần mở iterator lẫn lần đọc, kể cả khi đã hết dữ liệu."""

    def __init__(self, rows):
        self.rows = iter(rows)
        self.opens = self.reads = 0

    def __iter__(self):
        self.opens += 1
        return self

    def __next__(self):
        self.reads += 1
        return next(self.rows)


class PlanBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.rows = [attempt(n, GOAL if controller is HYBRID else CRASH, controller, seed)
                     for seed in range(3) for n in (0, 1) for controller in (HYBRID, DWB)]

    @staticmethod
    def registration(rows):
        plan = {row.cell: row.conditions_hash for row in rows}
        pins = replace(PINS, pairing=oracle_hash(plan))
        registration = dict(
            approved=pins, observed=pins, signature_verified=True,
            approved_ns=9, first_access_ns=10, resolved=True, dwb_final=True,
            hybrid_final=True, normalizer_frozen=True,
            development_families=frozenset({"dev"}),
            evaluation_families=frozenset(cell.family for cell in plan))
        return dict(planned=plan, pins=pins, registration=registration)

    def assert_blocked_before_read(self, rows):
        params = self.registration(rows)
        spy = AttemptSpy(rows)
        with self.assertRaisesRegex(ValueError, "ba khối seed cân bằng"):
            paired_comparison(spy, **params)
        self.assertEqual((spy.opens, spy.reads), (0, 0))

    def test_two_training_seeds_valid_digest_zero_reads(self):
        self.assert_blocked_before_read(self.rows[:8])

    def test_unbalanced_seed_valid_digest_zero_reads(self):
        self.assert_blocked_before_read(self.rows[:-2])

    def test_equal_counts_different_dimensions_zero_reads(self):
        for change in (dict(family="b"), dict(scenario="other"), dict(evaluation_seed=7),
                       dict(replicate=2)):
            with self.subTest(change=change):
                rows = self.rows[:-2] + [replace(row, cell=replace(row.cell, **change))
                                         for row in self.rows[-2:]]
                self.assert_blocked_before_read(rows)

    def test_registration_gate_and_positive_read_control(self):
        params = self.registration(self.rows)
        for change in (dict(signature_verified=False), dict(resolved=False),
                       dict(normalizer_frozen=False), dict(dwb_final=False), dict(hybrid_final=False),
                       dict(development_families=frozenset({"a"})),
                       dict(evaluation_families=frozenset({"missing"})),
                       dict(observed=replace(params["pins"], acceptance="9"*64))):
            spy = AttemptSpy(self.rows)
            with self.subTest(change=change), self.assertRaises(ValueError):
                paired_comparison(spy, **dict(params, registration=dict(params["registration"], **change)))
            self.assertEqual((spy.opens, spy.reads), (0, 0))
        spy = AttemptSpy(self.rows)
        result = paired_comparison(spy, **params)
        self.assertEqual((spy.opens, spy.reads), (1, 13))
        self.assertEqual(result.by_seed, ((0, 1.), (1, 1.), (2, 1.)))
        self.assertEqual(result.delta, 1.)
        self.assertAlmostEqual(result.interval95[0], 1. - math.sqrt(2*math.log(40)/3))
        self.assertEqual(result.interval95[1], 1.)

    def test_plan_mutation_cannot_admit_unregistered_cell(self):
        params = self.registration(self.rows)
        new_cell = replace(self.rows[0].cell, scenario="new")

        def mutate():
            params["planned"].pop(self.rows[0].cell)
            params["planned"][new_cell] = "1"*64
            yield from (replace(row, cell=new_cell) for row in self.rows[:2])
            yield from self.rows[2:]

        with self.assertRaisesRegex(ValueError, "không khớp kế hoạch"):
            paired_comparison(mutate(), **params)

    def test_retry_cannot_change_conditions_or_controller(self):
        parent = self.rows[0]
        retry = replace(parent, attempt_id="retry", evidence_hash="9"*64, started_ns=11,
                        parent_id=parent.attempt_id)
        for bad in (replace(retry, controller=DWB, config_hash=PINS.dwb_config),
                    replace(retry, conditions_hash="0"*64), replace(retry, parent_id="missing")):
            with self.assertRaisesRegex(ValueError, "liên kết"):
                paired_comparison(self.rows + [bad], **self.registration(self.rows))

    def test_clock_domain_and_missing_attempt_limitations(self):
        # Không có định danh clock nối started_ns với hai mốc phê duyệt và truy cập.
        rows = [replace(row, started_ns=1) for row in self.rows]
        self.assertEqual(paired_comparison(rows, **self.registration(rows)).delta, 1.)
        population = [attempt(0, GOAL), attempt(1, CRASH), attempt(2, INFRA)]
        self.assertEqual(summary(population).end_to_end_success, 1/3)
        self.assertEqual(summary(population[:1]).end_to_end_success, 1.)
        self.assertEqual(summary(population[:1]).attempted, 1)

    def test_event_rates_bounds_and_independent_denominators(self):
        rows = [attempt(i, outcome) for i, outcome in enumerate(
            (GOAL, Outcome.OUT, Outcome.STUCK, Outcome.TIMEOUT, Outcome.CONTROLLER_FAILURE, INFRA))]
        rows[0] = replace(rows[0], intervention=True, infrastructure_error=True)
        rows[-1] = replace(rows[-1], intervention=None, collision=None)
        result = summary(rows)
        self.assertEqual((result.attempted, result.valid, result.successes,
                          result.infrastructure_failures, result.auxiliary_errors), (6, 5, 1, 1, 1))
        self.assertEqual((result.policy_success, result.end_to_end_success,
                          result.infrastructure_rate, result.spl), (1/5, 1/6, 1/6, .5/5))
        self.assertEqual((result.timeout_rate, result.out_of_bounds_rate, result.stuck_rate),
                         (1/5, 1/5, 1/5))
        self.assertEqual(result.collision_bounds, (0., 1/6))
        self.assertEqual(result.intervention_bounds, (1/6, 2/6))
