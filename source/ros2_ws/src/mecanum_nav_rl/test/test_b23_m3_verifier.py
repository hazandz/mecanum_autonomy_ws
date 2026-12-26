"""Chạy từ package với PYTHONPATH=.:test python3 -m unittest discover -s test -p 'test_b23_m3*.py'."""
import copy
import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from b23_m3_fixture import sample, seal
from b23_m3_verifier import APPLY, COMMIT, FINAL, ISSUE, MS, canonical, verify


def audit(packet, reseal=True):
    raw = canonical(seal(packet) if reseal else packet)
    return verify(raw, hashlib.sha256(raw).hexdigest())


class TestVerifier(unittest.TestCase):
    def test_terminal_truth_table(self):
        from itertools import product
        for index, allowed in [(0, {(False, False, False)}),
                               (1, {(True, False, False), (False, True, False),
                                    (False, False, True)})]:
            for flags in product((False, True), repeat=3):
                with self.subTest(index=index, flags=flags):
                    p = sample()
                    c = p['streams'][COMMIT][index]
                    c['terminated'], c['truncated'], c['collection_cutoff'] = flags
                    result = audit(p)
                    self.assertEqual(result['verdict'],
                                     'FIXTURE_OK' if flags in allowed else 'FAIL')
                    if flags[0] and flags[1]:
                        self.assertEqual(result['reason'], 'TERMINAL_CONFLICT')
                    self.assertFalse(result['campaign_pass'])

    def test_policy_and_stop_are_both_legal(self):
        for stop in (False, True):
            result = audit(sample(selected_stop=stop))
            self.assertEqual(result['verdict'], 'FIXTURE_OK', result)
            self.assertFalse(result['campaign_pass'])

    def test_integrity(self):
        packet = sample()
        packet['streams'][FINAL][0]['stamp'] += 1
        self.assertEqual(audit(packet, False)['reason'], 'HASH')
        self.assertEqual(verify(b'{}', 'x')['reason'], 'INPUT_HASH')
        packet = sample()
        packet['manifest']['native']['closed'] = False
        self.assertEqual(audit(packet, False)['verdict'], 'INCOMPLETE')
        packet['streams']['native'].pop()
        self.assertEqual(audit(packet)['reason'], 'INGRESS_TAIL')
        self.assertEqual(verify(b'', 'x')['verdict'], 'INCOMPLETE')

    def test_semantic_mutations_with_fresh_manifest(self):
        cases = [
            (ISSUE, 'source_seq', True, 'INVALID_INTEGER'),
            (FINAL, 'invocation', 'foreign', 'OWNER'),
            (FINAL, 'command', [0, 0, 0], 'FINAL_JOIN'),
            (COMMIT, 'terminated', True, 'EARLY_TERMINAL'),
            (COMMIT, 'collection_cutoff', True, 'COLLECTION_CUTOFF'),
            (COMMIT, 'life', [1, 2, 3], 'UUID_STEP'),
            (COMMIT, 'selected', '7:1', 'WRONG_SELECTION'),
            (COMMIT, 'selected', '7:5', 'WRONG_SELECTION'),
            (COMMIT, 'adjacent', '7:4', 'WRONG_SELECTION'),
            (COMMIT, 'noisy', 1120*MS+1, 'SENSOR_SKEW'),
            (COMMIT, 'visible', ['7:2','7:3'], 'SNAPSHOT'),
            (COMMIT, 'steady', 4132*MS, 'SNAPSHOT_TIME'),
            (COMMIT, 'ros', 1631*MS, 'B1_SELECTOR'),
            ('native', 'digest', 'a'*64, 'PAYLOAD'),
            ('worker', 'result', 'REPLAY', 'REPLAY_BEFORE_ORIGINAL'),
            ('applications', 'override', True, 'APPLICATION'),
            ('applications', 'backend', 2, 'APPLICATION'),
            (APPLY, 'key', '7:1', 'APPLY_JOIN'),
            ('resets', 'confirmed', False, 'RESET_SCHEDULE'),
        ]
        for name, field, value, reason in cases:
            with self.subTest(reason=reason, field=field):
                packet = sample()
                packet['streams'][name][0][field] = value
                result = audit(packet)
                self.assertEqual(result['verdict'], 'FAIL', result)
                self.assertEqual(result['reason'], reason, result)

    def test_adjacent_missing_and_late_application(self):
        packet = sample()
        s = packet['streams']
        s['applications'][1]['received'] = s[COMMIT][0]['steady']+1
        self.assertEqual(audit(packet)['reason'], 'LATE_SELECTED')
        packet = sample()
        s = packet['streams']
        s[COMMIT][0]['high'] = 2
        s[COMMIT][0]['visible'].pop()
        s['worker'][2]['received'] = s[COMMIT][0]['steady']+1
        self.assertEqual(audit(packet)['verdict'], 'INCOMPLETE')
        packet = sample(selected_stop=True)
        packet['streams']['applications'].pop(2)
        for i, row in enumerate(packet['streams']['applications'], 1):
            row['index'] = i
        self.assertEqual(audit(packet)['reason'], 'SELECTED_PROOF_MISSING')

    def test_source_loss_and_cutoff_boundaries(self):
        packet = sample()
        packet['cleanup'] = 'CLOSE_UNCONFIRMED'
        self.assertEqual(audit(packet)['verdict'], 'INCOMPLETE')
        packet = sample()
        packet['streams'][COMMIT][0]['steady'] = 4631*MS
        self.assertEqual(audit(packet)['reason'], 'HIDDEN_RECEIPT')
        packet = sample()
        c = packet['streams'][COMMIT][0]
        c['cutoff'] = c['scan'] = c['noisy'] = 1080*MS
        self.assertEqual(audit(packet)['verdict'], 'FIXTURE_OK')
        c['cutoff'] = c['scan'] = c['noisy'] = 1080*MS-1
        self.assertEqual(audit(packet)['reason'], 'LATE_SELECTED')

    def test_epoch_and_manifest(self):
        packet = sample()
        packet['header']['world_seed'] += 1
        self.assertEqual(audit(packet)['reason'], 'SEED_PROFILE')
        packet = sample()
        packet['streams']['worker'].pop(1)
        self.assertEqual(audit(packet)['reason'], 'ORDER')
        raw = b'{"a":1,"a":2}'
        self.assertEqual(verify(raw, hashlib.sha256(raw).hexdigest())['reason'],
                         'DUPLICATE_JSON_KEY')

    def test_equal_stamp_and_no_adjacent_application(self):
        from b23_m3_fixture import sha
        packet = sample()
        s = packet['streams']
        p = s['publications'][1]
        p['stamp'] = s[FINAL][1]['stamp'] = s['publications'][0]['stamp']
        for stream in ('native', 'worker'):
            s[stream][1]['digest'] = sha(p)
        self.assertEqual(audit(packet)['verdict'], 'FIXTURE_OK')
        s[COMMIT][0]['selected'] = '7:1'
        self.assertEqual(audit(packet)['reason'], 'WRONG_SELECTION')

    def test_exact_replay_and_conflict(self):
        packet = sample()
        rows = packet['streams']['native']
        rows.append(dict(rows[-1], index=len(rows)+1, result='REPLAY'))
        self.assertEqual(audit(packet)['verdict'], 'FIXTURE_OK')
        rows[-1]['digest'] = 'changed'
        self.assertEqual(audit(packet)['reason'], 'PAYLOAD')

    def test_cli_reads_only(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d)/'fixture.json'
            raw = canonical(sample())
            path.write_bytes(raw)
            args = [sys.executable, str(Path(__file__).with_name('b23_m3_verifier.py')),
                    str(path), hashlib.sha256(raw).hexdigest()]
            for expected in (0, 1, 2):
                run = subprocess.run(args, capture_output=True, text=True, check=False)
                self.assertEqual(run.returncode, expected, run.stderr)
                self.assertFalse(json.loads(run.stdout)['campaign_pass'])
                if expected == 0:
                    self.assertEqual(path.read_bytes(), raw)
                    self.assertEqual(list(Path(d).iterdir()), [path])
                    args[-1] = 'wrong'
                elif expected == 1:
                    path.unlink()


class TestSoak(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = sample(soak=True)

    def test_thousand_steps_six_windows(self):
        result = audit(self.data)
        self.assertEqual(result['verdict'], 'FIXTURE_OK', result)
        self.assertEqual(result['steps'], 1000)
        self.assertEqual(len(result['motion']), 6)

    def test_same_count_wrong_uuid(self):
        packet = copy.deepcopy(self.data)
        x, y = packet['streams'][COMMIT][500:502]
        x['uuid'], y['uuid'] = y['uuid'], x['uuid']
        self.assertEqual(audit(packet)['reason'], 'UUID_STEP')

    def test_conflicting_flags_at_episode_boundary(self):
        packet = copy.deepcopy(self.data)
        packet['streams'][COMMIT][33].update(
            terminated=True, truncated=True, collection_cutoff=False)
        result = audit(packet)
        self.assertEqual(result['reason'], 'TERMINAL_CONFLICT')
        self.assertFalse(result['campaign_pass'])

    def test_tick_mutations(self):
        for field, value, reason in [
                ('key', '7:17', 'HELD_PROOF'), ('effective', False, 'HELD_AUTHORITY'),
                ('twist', [.019, 0, 0], 'MOTION_WINDOW'), ('new_key', '7:16', 'NATIVE_TICK_MISMATCH'),
                ('mode', 'ZERO_OVERRIDE', 'HELD_PROOF')]:
            with self.subTest(field=field):
                packet = copy.deepcopy(self.data)
                packet['streams']['physics'][3][field] = value
                result = audit(packet)
                self.assertEqual(result['reason'], reason, result)
