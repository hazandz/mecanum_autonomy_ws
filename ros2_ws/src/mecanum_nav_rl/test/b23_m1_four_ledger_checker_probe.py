"""Checker độc lập trong test cho join bốn sổ, không phải verifier acceptance."""
import copy
import importlib.util
from pathlib import Path

import pytest
from rclpy.serialization import deserialize_message
from mecanum_nav_rl_interfaces.msg import FinalIssuedCommandReceipt, SimulationContactState


def load(name, filename):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(filename))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


soak = load('m1_independent_soak', 'b23_m1_soak_verifier_probe.py')


def check_four_books(issued, published, applied, commits, *, run_id, invocation, session, config, backend):
    """Join từng B1 theo transition, key, CDR và cutoff; scope fixture có đủ rows."""
    for name, role, rows in (('policy_adapter_issued', 'worker', issued),
                             ('policy_final_published', 'final', published),
                             ('policy_backend_applied', 'worker', applied),
                             ('b1_transition_committed', 'worker', commits)):
        if any(row.get('event') != name or row.get('role') != role
               or row.get('run_id') != run_id or row.get('invocation_id') != invocation
               for row in rows):
            raise ValueError('ledger ownership mismatch')
    issues = {}
    for row in issued:
        f = row['facts']
        token = f['transition_id']
        if not token or token in issues:
            raise ValueError('issue UUID missing/duplicate')
        issues[token] = f
    seen = set()
    for row in commits:
        f = row['facts']
        token = f['transition_id']
        if token not in issues or token in seen:
            raise ValueError('B1 UUID mismatch/duplicate')
        seen.add(token)
        issue = issues[token]
        if f['step_index'] != issue['step_index']:
            raise ValueError('B1 step mismatch')
        publisher, sequence = map(int, f['receipt_key'].split(':'))
        finals = [r['facts'] for r in published if r['facts'].get('publisher_instance_id') == publisher
                  and r['facts'].get('publish_sequence') == sequence]
        apps = [r['facts'] for r in applied if r['facts'].get('publisher_instance_id') == publisher
                and r['facts'].get('publish_sequence') == sequence]
        if len(finals) != 1 or len(apps) != 1:
            raise ValueError('receipt/application key missing or duplicate')
        final, app = finals[0], apps[0]
        if final['transition_id'] != token or app['transition_id'] != token:
            raise ValueError('receipt/application UUID mismatch')
        receipt = deserialize_message(bytes.fromhex(final['receipt_cdr_hex']), FinalIssuedCommandReceipt)
        status = deserialize_message(bytes.fromhex(app['status_cdr_hex']), SimulationContactState)
        identity = tuple(issue['identity'])
        if (tuple(final['identity']) != identity or tuple(app['identity']) != identity
                or (receipt.episode_generation, receipt.reset_epoch, receipt.runtime_generation) != identity
                or (status.episode_generation, status.reset_epoch, status.runtime_generation) != identity
                or receipt.source != receipt.SOURCE_POLICY or receipt.transition_id != token
                or receipt.step_index != issue['step_index'] or receipt.sequence != issue['step_index']
                or (receipt.final_publisher_instance_id, receipt.final_publish_sequence) != (publisher, sequence)
                or not status.applied_receipt_valid
                or (status.applied_final_publisher_instance_id, status.applied_final_publish_sequence) != (publisher, sequence)
                or status.session_id != session or status.config_hash != config
                or status.backend_instance_id != backend):
            raise ValueError('CDR identity mismatch')
        applied_ns = status.applied_sim_stamp.sec * 1_000_000_000 + status.applied_sim_stamp.nanosec
        header_ns = status.header.stamp.sec * 1_000_000_000 + status.header.stamp.nanosec
        publish_ns = receipt.header.stamp.sec * 1_000_000_000 + receipt.header.stamp.nanosec
        if (applied_ns != app['stamp_ns'] or applied_ns != header_ns
                or status.applied_physics_iteration != status.physics_iteration
                or not publish_ns <= applied_ns <= f['cutoff_ns']):
            raise ValueError('application cutoff mismatch')
    if seen != set(issues):
        raise ValueError('B1 set differs from issues')
    return len(seen)


@pytest.mark.parametrize('mutation', [
    'none', 'wrong_b1_uuid', 'wrong_b1_receipt', 'missing_application',
    'duplicate_publication', 'wrong_session', 'wrong_step', 'wrong_cutoff', 'wrong_owner',
    'wrong_receipt_cdr', 'wrong_application_cdr',
])
def test_independent_four_book_join_synthetic(tmp_path, mutation):
    books = soak.build_synthetic_books(tmp_path)
    issued, published, applied, commits = copy.deepcopy(books)
    if mutation == 'wrong_b1_uuid':
        commits[-1]['facts']['transition_id'] = 'wrong-but-unique-b1-uuid'
    elif mutation == 'wrong_b1_receipt':
        commits[-1]['facts']['receipt_key'] = commits[-2]['facts']['receipt_key']
    elif mutation == 'missing_application':
        applied.pop()
    elif mutation == 'duplicate_publication':
        published.append(copy.deepcopy(published[-1]))
    elif mutation == 'wrong_session':
        from rclpy.serialization import serialize_message
        f = applied[-1]['facts']
        status = deserialize_message(bytes.fromhex(f['status_cdr_hex']), SimulationContactState)
        status.session_id = 'wrong-session'
        f['status_cdr_hex'] = serialize_message(status).hex()
    elif mutation == 'wrong_step':
        commits[-1]['facts']['step_index'] += 1
    elif mutation == 'wrong_cutoff':
        commits[-1]['facts']['cutoff_ns'] = 0
    elif mutation == 'wrong_owner':
        commits[-1]['invocation_id'] = 'wrong-invocation'
    elif mutation in ('wrong_receipt_cdr', 'wrong_application_cdr'):
        from rclpy.serialization import serialize_message
        f = (published[-1] if mutation == 'wrong_receipt_cdr' else applied[-1])['facts']
        field, message_type = (('receipt_cdr_hex', FinalIssuedCommandReceipt)
                               if mutation == 'wrong_receipt_cdr'
                               else ('status_cdr_hex', SimulationContactState))
        message = deserialize_message(bytes.fromhex(f[field]), message_type)
        if mutation == 'wrong_receipt_cdr':
            message.final_publish_sequence += 1
        else:
            message.applied_final_publish_sequence += 1
        f[field] = serialize_message(message).hex()
        assert [len(issued), len(published), len(applied), len(commits)] == [1000] * 4
    if mutation == 'none':
        assert check_four_books(issued, published, applied, commits,
                                run_id='R08-TEST', invocation='inv-test',
                                session='session', config='config', backend=3000) == 1000
    else:
        match = 'CDR identity mismatch' if mutation in ('wrong_receipt_cdr', 'wrong_application_cdr') else None
        with pytest.raises(ValueError, match=match):
            check_four_books(issued, published, applied, commits,
                             run_id='R08-TEST', invocation='inv-test',
                             session='session', config='config', backend=3000)


def test_independent_join_policy_fixture(tmp_path, monkeypatch):
    from mecanum_nav_rl.core.issued_command_cutoff import (
        CutoffStatus, IssuedCommandReceiptView, PolicyActionIssuance,
        ReceiptSource, ReceiptStreamBinding, select_final_issued_at_cutoff,
    )
    from mecanum_nav_rl.core.lifecycle_types import EpisodeLifecycleIdentity

    chain = load('m1_independent_chain', 'test_b23_m1_policy_chain.py')
    chain.test_m1_real_policy_step_one_virtual_schedule(tmp_path, monkeypatch, 'native_gate_normal')
    books = [soak.read_rows(tmp_path / (name + '.jsonl')) for name in (
        'policy_adapter_issued', 'policy_final_published',
        'policy_backend_applied', 'b1_transition_committed')]
    assert len(books[1]) > 1
    assert check_four_books(*books, run_id='M1-FIXTURE', invocation='fixture-1',
                            session='b23-test', config='a' * 64, backend=22) == 1
    bad_uuid = copy.deepcopy(books)
    bad_uuid[3][0]['facts']['transition_id'] = 'wrong-b1-uuid'
    with pytest.raises(ValueError, match='B1 UUID mismatch'):
        check_four_books(*bad_uuid, run_id='M1-FIXTURE', invocation='fixture-1',
                         session='b23-test', config='a' * 64, backend=22)
    bad_key = copy.deepcopy(books)
    applied_keys = {f"{row['facts']['publisher_instance_id']}:{row['facts']['publish_sequence']}"
                    for row in bad_key[2]}
    other = next(f"{row['facts']['publisher_instance_id']}:{row['facts']['publish_sequence']}"
                 for row in bad_key[1]
                 if f"{row['facts']['publisher_instance_id']}:{row['facts']['publish_sequence']}" not in applied_keys)
    bad_key[3][0]['facts']['receipt_key'] = other
    with pytest.raises(ValueError):
        check_four_books(*bad_key, run_id='M1-FIXTURE', invocation='fixture-1',
                         session='b23-test', config='a' * 64, backend=22)

    # Receipt POLICY cũ cùng transition có application vẫn join; chứng minh
    # phép join chưa xác minh quy tắc chọn max sequence tại cutoff.
    older = copy.deepcopy(books)
    previous = next(row['facts'] for row in older[2]
                    if f"{row['facts']['publisher_instance_id']}:{row['facts']['publish_sequence']}"
                    != older[3][0]['facts']['receipt_key'])
    older[3][0]['facts']['receipt_key'] = f"{previous['publisher_instance_id']}:{previous['publish_sequence']}"
    assert check_four_books(*older, run_id='M1-FIXTURE', invocation='fixture-1',
                            session='b23-test', config='a' * 64, backend=22) == 1

    # Cùng bốn sổ có thể không chứa SAFE_STOP r_plus: selector production
    # cần toàn stream receipt và thời điểm nhận/đánh giá ngoài bốn sổ này.
    f = books[3][0]['facts']
    publisher, sequence = map(int, f['receipt_key'].split(':'))
    boundary_books = copy.deepcopy(books)
    boundary_books[1] = [row for row in boundary_books[1]
                         if not (row['facts']['publisher_instance_id'] == publisher
                                 and row['facts']['publish_sequence'] == sequence + 1)]
    assert check_four_books(*boundary_books, run_id='M1-FIXTURE', invocation='fixture-1',
                            session='b23-test', config='a' * 64, backend=22) == 1
    policy = next(row['facts'] for row in books[1]
                  if row['facts']['publisher_instance_id'] == publisher
                  and row['facts']['publish_sequence'] == sequence)
    receipt = deserialize_message(bytes.fromhex(policy['receipt_cdr_hex']), FinalIssuedCommandReceipt)
    identity = EpisodeLifecycleIdentity(receipt.episode_generation, receipt.reset_epoch,
                                        receipt.runtime_generation)
    command = (receipt.final_command.linear.x, receipt.final_command.linear.y,
               receipt.final_command.angular.z)
    stamp = receipt.header.stamp.sec * 1_000_000_000 + receipt.header.stamp.nanosec
    selected_view = IssuedCommandReceiptView(stamp, publisher, sequence, ReceiptSource.POLICY,
        receipt.source_instance_id, receipt.sequence, receipt.step_index, receipt.transition_id,
        identity, 'b23-test', 'a' * 64, command, 4_980_000_000, 'base_link', True)
    adjacent = IssuedCommandReceiptView(f['cutoff_ns'] + 10_000_000, publisher, sequence + 1,
        ReceiptSource.SAFE_STOP, 44, 999, 0, '', identity, 'b23-test', 'a' * 64,
        (0., 0., 0.), 4_990_000_000, 'base_link', True)
    issuance = PolicyActionIssuance(receipt.source_instance_id, receipt.sequence, identity,
                                    receipt.step_index, receipt.transition_id)
    binding = ReceiptStreamBinding(publisher, 'b23-test', 'a' * 64, identity, 'base_link')
    def select(stream):
        return select_final_issued_at_cutoff(tuple(stream), binding=binding, issuance=issuance,
            cutoff_ros_ns=f['cutoff_ns'], evaluation_ros_now_ns=adjacent.publish_stamp_ns,
            evaluation_steady_now_ns=5_000_000_000, reset_barrier_ros_ns=0,
            action_barrier_ros_ns=0, physical_scales=(.25, .2, .8))
    assert select((selected_view, adjacent)).status is CutoffStatus.READY
    assert select((selected_view,)).status is CutoffStatus.PENDING
    history = []
    for row in boundary_books[1]:
        item = deserialize_message(bytes.fromhex(row['facts']['receipt_cdr_hex']), FinalIssuedCommandReceipt)
        if item.final_publish_sequence > sequence:
            continue
        item_stamp = item.header.stamp.sec * 1_000_000_000 + item.header.stamp.nanosec
        history.append(IssuedCommandReceiptView(item_stamp, publisher, item.final_publish_sequence,
            ReceiptSource.POLICY, item.source_instance_id, item.sequence, item.step_index,
            item.transition_id, identity, 'b23-test', 'a' * 64,
            (item.final_command.linear.x, item.final_command.linear.y, item.final_command.angular.z),
            4_980_000_000, 'base_link', True))
    selected_by_core = select((*history, adjacent))
    assert selected_by_core.status is CutoffStatus.READY
    assert selected_by_core.receipt.final_publish_sequence == sequence
    assert int(older[3][0]['facts']['receipt_key'].split(':')[1]) < sequence
