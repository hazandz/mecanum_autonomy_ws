"""Kiểm seam _run_b2_soak với bốn ledger/physics hoàn toàn tổng hợp."""
import asyncio
import copy
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace as NS

import pytest
from rclpy.serialization import deserialize_message, serialize_message
from mecanum_nav_rl_interfaces.msg import FinalIssuedCommandReceipt, SimulationContactState
from mecanum_nav_rl.runtime_simulation.b23_runner import _run_b2_soak

spec = importlib.util.spec_from_file_location(
    'm1_soak_runner_fixture', Path(__file__).with_name('test_b23_runner.py'))
runner_fixture = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runner_fixture)


def read_rows(path):
    return [json.loads(line) for line in path.read_text().splitlines()]


def write_rows(path, rows):
    path.write_text(''.join(json.dumps(row) + '\n' for row in rows))


def build_synthetic_books(root):
    """Tạo 1000 identity join, 6 window motion; không phải evidence runtime."""
    runner_fixture._write_r08_motion_fixture(root)
    issued = read_rows(root / 'policy_adapter_issued.jsonl')
    published = read_rows(root / 'policy_final_published.jsonl')
    applied = read_rows(root / 'policy_backend_applied.jsonl')
    included = {row['facts']['transition_id'] for row in published}
    for index, row in enumerate(issued):
        facts = row['facts']
        if facts['transition_id'] in included:
            continue
        pub = copy.deepcopy(published[0])
        app = copy.deepcopy(applied[0])
        pub_facts, app_facts = pub['facts'], app['facts']
        receipt = deserialize_message(bytes.fromhex(pub_facts['receipt_cdr_hex']),
                                      FinalIssuedCommandReceipt)
        status = deserialize_message(bytes.fromhex(app_facts['status_cdr_hex']),
                                     SimulationContactState)
        identity = facts['identity']
        publisher, sequence, iteration = 10_000 + index, 100_000 + index, 1_000_000 + index
        applied_stamp = 10_000_000_000 + index * 10_000_000
        receipt.episode_generation, receipt.reset_epoch, receipt.runtime_generation = identity
        receipt.step_index = receipt.sequence = facts['step_index']
        receipt.transition_id = facts['transition_id']
        receipt.final_publisher_instance_id, receipt.final_publish_sequence = publisher, sequence
        pub_facts.update(identity=identity, transition_id=facts['transition_id'],
                         source_sequence=facts['step_index'], publisher_instance_id=publisher,
                         publish_sequence=sequence, receipt_cdr_hex=serialize_message(receipt).hex())
        status.episode_generation, status.reset_epoch, status.runtime_generation = identity
        status.physics_iteration = status.applied_physics_iteration = iteration
        status.applied_final_publisher_instance_id, status.applied_final_publish_sequence = publisher, sequence
        status.header.stamp.sec, status.header.stamp.nanosec = divmod(applied_stamp, 1_000_000_000)
        status.applied_sim_stamp.sec, status.applied_sim_stamp.nanosec = divmod(applied_stamp, 1_000_000_000)
        app_facts.update(identity=identity, transition_id=facts['transition_id'],
                         publisher_instance_id=publisher, publish_sequence=sequence,
                         iteration=iteration, stamp_ns=applied_stamp,
                         status_cdr_hex=serialize_message(status).hex())
        published.append(pub)
        applied.append(app)
    publication_by_id = {row['facts']['transition_id']: row['facts'] for row in published}
    application_by_id = {row['facts']['transition_id']: row['facts'] for row in applied}
    commits = []
    for row in issued:
        issue = row['facts']
        publication = publication_by_id[issue['transition_id']]
        application = application_by_id[issue['transition_id']]
        assert (publication['publisher_instance_id'], publication['publish_sequence']) == (
            application['publisher_instance_id'], application['publish_sequence'])
        commits.append({'event': 'b1_transition_committed', 'role': 'worker', 'run_id': 'R08-TEST',
            'invocation_id': 'inv-test', 'facts': {
                'step_index': issue['step_index'], 'transition_id': issue['transition_id'],
                'receipt_key': f"{publication['publisher_instance_id']}:{publication['publish_sequence']}",
                'cutoff_ns': application['stamp_ns'], 'reward': 0.0,
                'terminated': False, 'truncated': False, 'steady_ns': application['stamp_ns']}})
    assert len(issued) == len(published) == len(applied) == len(commits) == 1000
    assert {r['facts']['transition_id'] for r in issued} == {
        r['facts']['transition_id'] for r in published} == {
        r['facts']['transition_id'] for r in applied} == {
        r['facts']['transition_id'] for r in commits}
    return issued, published, applied, commits


@pytest.mark.parametrize('mutation', ['none', 'wrong_b1_uuid', 'wrong_b1_receipt', 'missing_application'])
def test_soak_verifier_four_books(tmp_path, mutation):
    issued, published, applied, commits = build_synthetic_books(tmp_path)
    if mutation == 'wrong_b1_uuid':
        commits[-1]['facts']['transition_id'] = 'wrong-but-unique-b1-uuid'
    elif mutation == 'wrong_b1_receipt':
        assert commits[-1]['facts']['receipt_key'] != commits[-2]['facts']['receipt_key']
        commits[-1]['facts']['receipt_key'] = commits[-2]['facts']['receipt_key']
    elif mutation == 'missing_application':
        applied.pop()
    for filename, rows in (('policy_adapter_issued.jsonl', issued),
                           ('policy_final_published.jsonl', published),
                           ('policy_backend_applied.jsonl', applied),
                           ('b1_transition_committed.jsonl', commits)):
        write_rows(tmp_path / filename, rows)

    class FakeIO:
        deadline_ns = 10**30
        descriptor = {'invocation_id': 'inv-test', 'session_id': 'session',
                      'config_hash': 'config', 'backend_instance_id': 3000}
        async def reset_episode(self, _b1, **_kwargs):
            pass
        async def policy_step(self, _b1, _action):
            return NS(termination=NS(terminated=False, truncated=False))
    class FakeSink:
        def record(self, _name, _facts):
            pass
        def sync(self):
            pass
    packet = {'reset_target': {'x_m': 0., 'y_m': 0., 'z_m': 0., 'yaw_rad': 0.},
              'episode_seeds': list(range(30)), 'run_root': str(tmp_path), 'run_id': 'R08-TEST'}
    if mutation == 'missing_application':
        with pytest.raises(RuntimeError, match='four-ledger counts do not reconcile'):
            asyncio.run(_run_b2_soak(FakeIO(), object(), packet, FakeSink()))
    else:
        result = asyncio.run(_run_b2_soak(FakeIO(), object(), packet, FakeSink()))
        assert result['policy_steps_committed'] == 1000
        assert len(result['motion_coverage']['motion_windows']) == 6
        assert result['collection_cutoff'] and len(result['collection_cutoff_records']) == 30
        if mutation == 'wrong_b1_uuid':
            assert {r['facts']['transition_id'] for r in commits} != {
                r['facts']['transition_id'] for r in issued}
        if mutation == 'wrong_b1_receipt':
            assert commits[-1]['facts']['receipt_key'] == commits[-2]['facts']['receipt_key']


def test_synthetic_b1_shape_matches_production_policy_fixture(tmp_path, monkeypatch):
    """Đối chiếu shape với B1 thật; transport, physics và cleanup vẫn giả."""
    synthetic_root = tmp_path / 'synthetic'
    synthetic_root.mkdir()
    _issued, _published, _applied, commits = build_synthetic_books(synthetic_root)
    policy_root = tmp_path / 'policy-fixture'
    policy_root.mkdir()
    chain_spec = importlib.util.spec_from_file_location(
        'm1_soak_shape_chain', Path(__file__).with_name('test_b23_m1_policy_chain.py'))
    chain = importlib.util.module_from_spec(chain_spec)
    chain_spec.loader.exec_module(chain)
    chain.test_m1_real_policy_step_one_virtual_schedule(policy_root, monkeypatch, 'native_gate_normal')
    actual = read_rows(policy_root / 'b1_transition_committed.jsonl')[0]['facts']
    sample = commits[0]['facts']
    assert set(sample) == set(actual)
    assert all(type(sample[key]) is type(actual[key]) for key in actual)
