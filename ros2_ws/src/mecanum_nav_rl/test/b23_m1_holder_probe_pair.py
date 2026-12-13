"""Đối chứng subprobe queue holder trong fixture policy; không có ROS executor."""
import importlib.util
import json
import shutil

import pytest
from pathlib import Path

spec = importlib.util.spec_from_file_location(
    'm1_policy_holder_fixture', Path(__file__).with_name('test_b23_m1_policy_chain.py'))
chain = importlib.util.module_from_spec(spec)
spec.loader.exec_module(chain)


def test_holder_probe_pair(tmp_path, monkeypatch):
    outputs = []
    for suffix in ('off', 'on'):
        root = tmp_path / suffix
        root.mkdir()
        chain.test_m1_real_policy_step_one_virtual_schedule(root, monkeypatch, 'native_gate_probe_' + suffix)
        books = {}
        for name in ('policy_adapter_issued', 'policy_final_published',
                     'policy_backend_applied', 'b1_transition_committed'):
            rows = [json.loads(line) for line in (root / (name + '.jsonl')).read_text().splitlines()]
            books[name] = [{key: value for key, value in row['facts'].items()
                            if key in ('transition_id', 'receipt_key', 'step_index',
                                       'publisher_instance_id', 'publish_sequence',
                                       'source_instance_id', 'source_sequence', 'sequence', 'identity')}
                           for row in rows]
        outputs.append(books)
    assert outputs[0] == outputs[1]
    assert not (tmp_path / 'off' / 'holder-probe.json').exists()
    report = json.loads((tmp_path / 'on' / 'holder-probe.json').read_text())
    assert report['records'] and report['dropped'] == report['metadata_errors'] == 0

    # _soak_ledger_counts là production helper đếm, không phải full verifier.
    from mecanum_nav_rl.runtime_simulation.b23_runner import _r08_motion_coverage, _soak_ledger_counts
    original = tmp_path / 'on'
    counts = _soak_ledger_counts(original)
    assert counts['unique_transition_ids'] == [1, 1, 1, 1]
    with pytest.raises(RuntimeError, match='expected 30 episode identities'):
        _r08_motion_coverage(original, run_id='M1-FIXTURE', invocation_id='fixture-1',
                             session_id='b23-test', config_hash='a' * 64, backend_instance_id=22)
    altered = tmp_path / 'altered'
    altered.mkdir()
    names = ('policy_adapter_issued', 'policy_final_published',
             'policy_backend_applied', 'b1_transition_committed')
    for name in names:
        shutil.copy2(original / (name + '.jsonl'), altered / (name + '.jsonl'))
    issue_file = altered / 'policy_adapter_issued.jsonl'
    issue = json.loads(issue_file.read_text())
    issue['facts']['transition_id'] = 'wrong-transition'
    issue_file.write_text(json.dumps(issue) + '\n')
    assert _soak_ledger_counts(altered) == counts
    books = {name: [json.loads(line) for line in (altered / (name + '.jsonl')).read_text().splitlines()]
             for name in names}
    key = books['b1_transition_committed'][0]['facts']['receipt_key']
    sequence = int(key.split(':')[1])
    for name in ('policy_final_published', 'policy_backend_applied'):
        books[name] = [row for row in books[name] if row['facts']['publish_sequence'] == sequence]
    with pytest.raises(AssertionError):
        chain._check_fixture_books(books, run_id='M1-FIXTURE', invocation='fixture-1',
                                   expected_receipt_key=key)


def test_final_cross_case_shared_policy_input(tmp_path, monkeypatch):
    """Cùng B2_SOAK/action/state/schedule; chỉ route và holder thay đổi."""
    projections = []
    for case_route in ('R01a', 'R08', 'R09a'):
        for mode in ('off', 'on'):
            root = tmp_path / (case_route + '-' + mode)
            root.mkdir()
            chain.test_m1_real_policy_step_one_virtual_schedule(
                root, monkeypatch, 'native_gate_probe_' + mode, case_route=case_route)
            projection = {}
            for name in ('policy_adapter_issued', 'policy_final_published',
                         'policy_backend_applied', 'b1_transition_committed'):
                rows = [json.loads(line) for line in (root / (name + '.jsonl')).read_text().splitlines()]
                projection[name] = [row['facts'] for row in rows]
            # CDR có padding serialization. Nội dung decoded đã kiểm trong chain.
            for rows in projection.values():
                for facts in rows:
                    for key in list(facts):
                        if key.endswith('_cdr_hex'):
                            facts.pop(key)
            projections.append(projection)
            if mode == 'on':
                report = json.loads((root / 'holder-probe.json').read_text())
                assert report['records'] and report['dropped'] == report['metadata_errors'] == 0
            else:
                assert not (root / 'holder-probe.json').exists()
    assert all(projection == projections[0] for projection in projections)
    (tmp_path / 'cross-case-decision.json').write_text(json.dumps(projections[0], indent=2))
