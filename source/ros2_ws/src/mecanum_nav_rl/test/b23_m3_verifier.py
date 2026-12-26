"""M3-A. Chỉ đọc JSON tổng hợp cho kiểm thử, không cấp PASS campaign.

Từ thư mục mecanum_nav_rl, chạy với PYTHONPATH=. và đường dẫn fixture,
SHA-256 của tệp lấy từ bên ngoài. Xem test_b23_m3_verifier để dựng dữ liệu.
Mỗi luồng là danh sách theo thứ tự nguồn. Đơn vị ns, m/s và rad/s.
"""
import argparse
import hashlib
import json
import math
from pathlib import Path

from mecanum_nav_rl.core.issued_command_cutoff import (
    CutoffStatus, IssuedCommandReceiptView, PolicyActionIssuance,
    ReceiptSource, ReceiptStreamBinding, select_final_issued_at_cutoff,
)
from mecanum_nav_rl.core.lifecycle_types import (
    EpisodeLifecycleIdentity, policy_transition_identity,
)

MS = 1_000_000
ISSUE = 'policy_adapter_issued'
FINAL = 'policy_final_published'
APPLY = 'policy_backend_applied'
COMMIT = 'b1_transition_committed'
STREAMS = (ISSUE, FINAL, APPLY, COMMIT, 'resets', 'publications',
           'worker', 'native', 'applications', 'physics')
SCALES = (0.25, 0.20, 0.80)
KINDS = ('forward', 'reverse', 'lateral', 'rotation', 'diagonal', 'mixed')


class Finding(Exception):
    def __init__(self, reason, verdict='FAIL'):
        self.reason = reason
        self.verdict = verdict


def check(ok, reason):
    if not ok:
        raise Finding(reason)


def present(ok, reason):
    if not ok:
        raise Finding(reason, 'INCOMPLETE')


def integer(value, minimum=0):
    check(type(value) is int and value >= minimum, 'INVALID_INTEGER')
    return value


def triple(v):
    check(type(v) is list and len(v) == 3 and
          all(type(x) in (int, float) and math.isfinite(x) for x in v), 'VECTOR')
    return tuple(v)


def canonical(item):
    return json.dumps(item, sort_keys=True, allow_nan=False, separators=(',', ':')).encode()


def unique_keys(pairs):
    obj = dict(pairs)
    check(len(pairs) == len(obj), 'DUPLICATE_JSON_KEY')
    return obj


def direction(kind, v, measured):
    x, y, w = v
    linear, yaw = (0.02, 0.05) if measured else (0, 0)

    def passes(value, limit):
        return value >= limit if measured else value > limit

    return (passes(x, linear), passes(-x, linear), passes(y, linear),
            passes(w, yaw), passes(x, linear) and passes(y, linear),
            passes(x, linear) and passes(-y, linear) and passes(w, yaw))[kind]


class Audit:
    """Dữ liệu tổng hợp có luồng riêng cho từng nguồn, tách thời gian ROS/steady."""

    def __init__(self):
        self.layer = 1
        self.where = 'manifest'
        self.facts = {}
        self.result = {'scope': 'M3_SYNTHETIC_ONLY', 'campaign_pass': False}

    def rows(self, name):
        for i, row in enumerate(self.facts[name], 1):
            self.where = f'{name}[{i}]'
            yield row

    def sources(self, packet):
        check(packet['schema'] == 'M3_SYNTHETIC_V1', 'FIXTURE_ONLY')
        h = self.h = packet['header']
        check(h['session'] == h['run'] and
              all(type(h[k]) is str and h[k].strip() for k in ('run', 'invocation')),
              'SESSION')
        check(len(h['config']) == 64 and all(c in '0123456789abcdef' for c in h['config']),
              'CONFIG')
        for k in ('publisher', 'policy', 'stop', 'backend'):
            integer(h[k], 1)
        check(h['policy'] != h['stop'], 'SOURCE')
        check(h['profile'] in ('MINI', 'R08'), 'PROFILE')
        self.soak = h['profile'] == 'R08'
        check(integer(h['world_seed']) == 20261029 and h['noise'] == 'B2_NOISE_N0_V1',
              'SEED_PROFILE')
        self.schedule = [34] * 10 + [33] * 20 if self.soak else [2]
        self.facts = packet['streams']
        for name in STREAMS:
            self.where = name
            meta = packet['manifest'][name]
            rows = self.facts[name]
            check(type(rows) is list, 'STREAM_TYPE')
            present(meta['closed'] is True and integer(meta['drops']) == 0, 'SOURCE_LOSS')
            present(integer(meta['count']) == len(rows), 'TAIL')
            check(meta['sha256'] == hashlib.sha256(canonical(rows)).hexdigest(), 'HASH')
            for i, row in enumerate(self.rows(name), 1):
                check(integer(row['index']) == i, 'ORDER')
                check(row['invocation'] == h['invocation'] and row['run'] == h['run'],
                      'OWNER')
        present(packet['cleanup'] == 'CONFIRMED', 'CLOSE_UNCONFIRMED')
        check(len(self.facts['resets']) == len(self.schedule), 'RESET_COUNT')
        for name in (ISSUE, APPLY, COMMIT):
            check(len(self.facts[name]) == sum(self.schedule), 'COUNT_' + name)

    def identities(self):
        self.layer = 2
        self.episodes, self.keys = {}, {}
        ordered = []
        for episode, row in enumerate(self.rows('resets')):
            life = tuple(integer(n) for n in row['life'])
            check(len(life) == 3 and life not in self.episodes, 'RESET_ID')
            identity = EpisodeLifecycleIdentity(*life)
            check(row['confirmed'] is True and integer(row['seed']) == 2026102900 + episode,
                  'RESET_SCHEDULE')
            self.episodes[life] = (episode, integer(row['barrier'], 1))
            for step in range(1, self.schedule[episode] + 1):
                uid = policy_transition_identity(
                    identity=identity, session_id=self.h['session'],
                    source_instance_id=self.h['policy'], source_sequence=step,
                    step_index=step).transition_id
                ordered.append(uid)
                self.keys[uid] = (life, step)
        self.books = {}
        for name in (ISSUE, FINAL, APPLY, COMMIT):
            index = {}
            for row in self.rows(name):
                uid = row['uuid']
                life = tuple(integer(v) for v in row['life'])
                check(self.keys.get(uid) == (life, integer(row['step'], 1)), 'UUID_STEP')
                if name == ISSUE:
                    check(integer(row['source_seq']) == row['step'] and
                          integer(row['source_id']) == self.h['policy'], 'ISSUE_SOURCE')
                    check(integer(row['barrier']) > self.episodes[life][1], 'BARRIER')
                if name != FINAL:
                    check(uid not in index, 'DUPLICATE_STEP')
                index[uid] = row
            check(set(index) == set(ordered), 'UUID_SET')
            check(list(index) == ordered, 'STEP_ORDER')
            self.books[name] = index
        self.result['steps'] = len(ordered)

    def publications(self):
        self.layer = 3
        self.pubs, self.apps, self.at_tick = {}, {}, {}
        policy_order = []
        for p in self.rows('publications'):
            key = p['key']
            check(key == f"{self.h['publisher']}:{integer(p['seq'], 1)}" and
                  key not in self.pubs, 'PUBLICATION_KEY')
            self.pubs[key] = p
            check(tuple(p['life']) in self.episodes and p['frame'] == 'base_link', 'CONTEXT')
            cmd = triple(p['command'])
            check(all(abs(x) <= m for x, m in zip(cmd, SCALES)), 'ENVELOPE')
            if p['source'] == 'SAFE_STOP':
                check(not any(cmd) and p['uuid'] == '' and integer(p['step']) == 0
                      and integer(p['source_id']) == self.h['stop'], 'STOP')
            else:
                check(p['source'] == 'POLICY' and p['uuid'] in self.keys, 'POLICY')
                if not policy_order or policy_order[-1] != p['uuid']:
                    policy_order.append(p['uuid'])
                issue = self.books[ISSUE][p['uuid']]
                check(all(p[k] == issue[k] for k in ('life', 'step', 'source_seq', 'source_id'))
                      and integer(p['stamp']) > issue['barrier'], 'BINDING')

        check(policy_order == list(self.books[ISSUE]), 'PUBLICATION_STEP_ORDER')
        seen = set()
        last_final = 0
        for row in self.rows(FINAL):
            key = row['key']
            present(key in self.pubs, 'NO_PUBLICATION')
            p = self.pubs[key]
            check(p['source'] == 'POLICY' and key not in seen and
                  row['uuid'] == p['uuid'] and triple(row['command']) == tuple(p['command'])
                  and row['stamp'] == p['stamp'], 'FINAL_JOIN')
            check(p['seq'] > last_final, 'FINAL_LEDGER_ORDER')
            last_final = p['seq']
            seen.add(key)
        present(seen == {k for k, p in self.pubs.items() if p['source'] == 'POLICY'},
                'FINAL_COVERAGE')
        last = last_stamp = last_seq = 0
        for a in self.rows('applications'):
            key = a['key']
            present(key in self.pubs, 'NO_PUBLICATION')
            p = self.pubs[key]
            check(key not in self.apps and integer(a['iteration']) > last and
                  a['life'] == p['life'] and a['backend'] == self.h['backend'] and
                  a['override'] is False and integer(a['stamp']) >= p['stamp'],
                  'APPLICATION')
            check(p['seq'] > last_seq and a['stamp'] > last_stamp, 'APPLICATION_ORDER')
            last_seq, last_stamp = p['seq'], a['stamp']
            self.at_tick[a['iteration']] = key
            integer(a['received'])
            self.apps[key] = a
            last = a['iteration']
        for row in self.rows(APPLY):
            key = row['key']
            present(key in self.apps, 'APPLICATION_MISSING')
            check(self.pubs[key]['uuid'] == row['uuid'] and
                  all(self.apps[key][k] == row[k] for k in ('stamp', 'iteration', 'life')),
                  'APPLY_JOIN')

    def ingress(self):
        self.layer = 4
        stop = stamp = 0
        for i, p in enumerate(self.rows('publications'), 1):
            check(p['seq'] == i and integer(p['stamp']) >= stamp, 'FINAL_ORDER')
            stamp = p['stamp']
            if p['source'] == 'SAFE_STOP':
                stop += 1
                check(integer(p['source_seq']) == stop, 'STOP_SEQUENCE')
        for name in ('worker', 'native'):
            seen = {}
            last = 0
            for r in self.rows(name):
                key = r['key']
                present(key in self.pubs, 'NO_PUBLICATION')
                p = self.pubs[key]
                check(r['digest'] == hashlib.sha256(canonical(p)).hexdigest(), 'PAYLOAD')
                check(integer(r['received']) >= last, 'RECEIVE_ORDER')
                last = r['received']
                if r['result'] == 'REPLAY':
                    check(key in seen, 'REPLAY_BEFORE_ORIGINAL')
                    continue
                check(r['result'] == 'ACCEPTED' and p['seq'] == len(seen) + 1,
                      'INGRESS_ORDER')
                seen[key] = r
                if name == 'native' and key in self.apps:
                    check(self.apps[key]['received'] >= last, 'APPLICATION_BEFORE_RECEIPT')
            present(len(seen) == len(self.pubs), 'INGRESS_TAIL')
            if name == 'worker':
                self.worker = seen

    def selection(self, c, previous):
        uid = c['uuid']
        issue = self.books[ISSUE][uid]
        life, step = self.keys[uid]
        barrier = issue['barrier']
        cutoff, now, steady = (integer(c[k], 1) for k in ('cutoff', 'ros', 'steady'))
        check(previous < barrier < cutoff <= now, 'CUTOFF_ORDER')
        check(c['scan'] == c['noisy'] == cutoff, 'SENSOR_SKEW')
        last_slot = step == self.schedule[self.episodes[life][0]]
        check(type(c['terminated']) is bool and type(c['truncated']) is bool, 'TERMINAL_TYPE')
        # ACR B1, quy tắc 7. sự kiện nhiệm vụ ưu tiên khi trùng hạn.
        check(not (c['terminated'] and c['truncated']), 'TERMINAL_CONFLICT')
        ended = c['terminated'] or c['truncated']
        check(not ended or last_slot, 'EARLY_TERMINAL')
        check(c['collection_cutoff'] is (last_slot and not ended), 'COLLECTION_CUTOFF')
        # Chỉ dùng lịch sử sau khi loại bản cũ, không lấy bản đến sau.
        first, high = integer(c['first'], 1), integer(c['high'], 1)
        check(first <= high <= len(self.pubs), 'HISTORY_RANGE')
        history = self.facts['publications'][first-1:high]
        check(c['visible'] == [p['key'] for p in history], 'SNAPSHOT')
        views = []
        identity = EpisodeLifecycleIdentity(*life)
        for p in history:
            r = self.worker[p['key']]
            check(r['received'] <= steady and p['stamp'] <= now and
                  tuple(p['life']) == life and p['stamp'] > barrier, 'SNAPSHOT_TIME')
            views.append(IssuedCommandReceiptView(
                p['stamp'], self.h['publisher'], p['seq'], ReceiptSource(p['source']),
                p['source_id'], p['source_seq'], p['step'], p['uuid'], identity,
                self.h['session'], self.h['config'], tuple(p['command']),
                r['received'], 'base_link', True))
        if high < len(self.pubs):
            following = self.facts['publications'][high]
            check(self.worker[following['key']]['received'] > steady, 'HIDDEN_RECEIPT')
        # Đối chiếu độc lập trước khi so với selector B1 thật.
        eligible = [p for p in history if p['stamp'] <= cutoff]
        present(eligible, 'NO_SELECTION')
        for p in history:
            check(p['source'] != 'POLICY' or p['uuid'] == uid, 'FOREIGN_STEP')
        selected = eligible[-1]
        present(selected['seq'] < high, 'ADJACENT_MISSING')
        adjacent = self.facts['publications'][selected['seq']]
        check(c['selected'] == selected['key'] and c['adjacent'] == adjacent['key']
              and cutoff < adjacent['stamp'] <= now, 'WRONG_SELECTION')
        check(selected['source'] == 'SAFE_STOP' or selected['uuid'] == uid, 'WRONG_POLICY')
        choice = select_final_issued_at_cutoff(
            tuple(views), binding=ReceiptStreamBinding(self.h['publisher'], self.h['session'],
                                                       self.h['config'], identity, 'base_link'),
            issuance=PolicyActionIssuance(self.h['policy'], step, identity, step, uid),
            cutoff_ros_ns=cutoff, evaluation_ros_now_ns=now,
            evaluation_steady_now_ns=steady, reset_barrier_ros_ns=self.episodes[life][1],
            action_barrier_ros_ns=barrier, physical_scales=SCALES)
        check(choice.status == CutoffStatus.READY and
              choice.receipt.receipt_key == selected['key'] and
              choice.adjacent_receipt.receipt_key == adjacent['key'], 'B1_SELECTOR')
        self.layer = 6

        def applied(key):
            a = self.apps.get(key)
            return a is not None and a['received'] <= steady and a['stamp'] <= cutoff

        present(c['selected'] in self.apps, 'SELECTED_PROOF_MISSING')
        check(applied(c['selected']), 'LATE_SELECTED')
        matching = [p for p in eligible if p['uuid'] == uid and applied(p['key'])]
        check(matching and matching[-1]['key'] == self.books[APPLY][uid]['key'],
              'POLICY_APPLICATION')
        return cutoff

    def motion(self):
        windows = set()
        prior = None
        live = None
        length = 0
        for tick in self.rows('physics'):
            i, stamp = integer(tick['iteration'], 1), integer(tick['stamp'], 1)
            v = triple(tick['twist'])
            if prior:
                check(i > prior[0] and stamp > prior[1], 'TICK_ORDER')
            life = tuple(tick['life'])
            check(life in self.episodes, 'TICK_LIFECYCLE')
            episode = self.episodes[life][0]
            kind = episode % 6
            consecutive = prior == (i-1, stamp-10*MS, life)
            prior = (i, stamp, life)
            if not consecutive:
                length, live = 0, None
            if tick['mode'] == 'ZERO_OVERRIDE':
                check(tick['new_key'] is None and i not in self.at_tick, 'OVERRIDE_CONFLICT')
                length, live = 0, None
                continue
            key = tick['key']
            present(key in self.apps, 'NO_NATIVE_PROOF')
            a = self.apps[key]
            p = self.pubs[key]
            check(integer(tick['order']) == i and tick['frame'] == 'base_link', 'TICK_FRAME')
            check(life == tuple(a['life']) and p['source'] == 'POLICY' and
                  tick['backend'] == self.h['backend'], 'TICK_CONTEXT')
            check(self.at_tick.get(i) == tick['new_key'], 'NATIVE_TICK_MISMATCH')
            if tick['mode'] == 'NEW_APPLICATION':
                check((i, stamp) == (a['iteration'], a['stamp']) and
                      tick['new_key'] == key, 'NEW_PROOF')
                live = key
            else:
                check(tick['mode'] == 'HELD_VALID_COMMAND' and live == key and
                      tick['new_key'] is None and a['iteration'] < i, 'HELD_PROOF')
            check(tick['effective'] is True and tick['healthy'] is True, 'HELD_AUTHORITY')
            if (6 <= p['step'] <= 25 and direction(kind, p['command'], False)
                    and direction(kind, v, True)):
                length += 1
                if length >= 11:
                    windows.add(KINDS[kind])
            else:
                length = 0
        self.result['motion'] = sorted(windows)
        check(len(windows) == len(KINDS), 'MOTION_WINDOW')

    def run(self, packet):
        self.sources(packet)
        self.identities()
        self.publications()
        self.ingress()
        previous = 0
        last_steady = 0
        for c in self.rows(COMMIT):
            self.layer = 5
            check(integer(c['steady']) > last_steady, 'STEADY_ORDER')
            last_steady = c['steady']
            previous = self.selection(c, previous)
        if self.soak:
            present(self.facts['physics'], 'NO_PHYSICS')
            self.motion()
        return dict(self.result, verdict='FIXTURE_OK', layers=6)


def verify(raw, expected_sha256):
    audit = Audit()
    try:
        present(raw and expected_sha256, 'INPUT_MISSING')
        check(hashlib.sha256(raw).hexdigest() == expected_sha256, 'INPUT_HASH')
        return audit.run(json.loads(raw, object_pairs_hook=unique_keys))
    except Finding as err:
        verdict, reason = err.verdict, err.reason
    except KeyError as err:
        verdict, reason = 'INCOMPLETE', 'MISSING_' + str(err)
    except (TypeError, ValueError, IndexError, OverflowError, RecursionError):
        verdict, reason = 'FAIL', 'INVALID_DATA'
    return dict(audit.result, verdict=verdict, layer=audit.layer,
                source=audit.where, reason=reason)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('fixture', type=Path)
    parser.add_argument('sha256')
    args = parser.parse_args()
    try:
        raw = args.fixture.read_bytes()
    except OSError:
        raw = b''
    result = verify(raw, args.sha256)
    print(json.dumps(result, sort_keys=True))
    return {'FIXTURE_OK': 0, 'FAIL': 1, 'INCOMPLETE': 2}[result['verdict']]


if __name__ == '__main__':
    raise SystemExit(main())
