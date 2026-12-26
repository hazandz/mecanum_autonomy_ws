"""M1: phép thăm dò 270 lịch; test tổng FAIL nếu không có commit.

Chỉ chạy bằng đường dẫn file tường minh: tên không khớp test_*.py để tránh
làm kết quả suite mặc định mơ hồ. Clock, transport và native là mô hình;
feasibility và kỳ vọng success/timeout độc lập chưa được chứng minh.
Các record pytest là dữ liệu kiểm thử, không phải evidence runtime.
"""
import asyncio
import itertools
import copy
import importlib.util
import json
import os
import threading
import time
import traceback

import pytest
from pathlib import Path
from types import SimpleNamespace as NS

from rclpy.serialization import deserialize_message, serialize_message
from mecanum_nav_rl_interfaces.msg import FinalIssuedCommandReceipt, SimulationContactState, LocalTrainingSafetyInput
from mecanum_nav_rl.runtime_simulation.b23_runner import (
    FinalPublicationView, QueuedRunEvidence, RunEvidence, TrainingWorkerIO,
)
from mecanum_nav_rl.runtime_simulation.local_training_coordinator import (
    BackendControlAck, BackendControlSession, BackendSessionIdentity,
    LocalTrainingB1Adapter,
)
from mecanum_nav_rl.runtime_simulation.local_training_ports import LocalTrainingBackendControlPort
from mecanum_nav_rl.runtime_safety import final_twist_publisher_node as final_module
from mecanum_nav_rl.runtime_safety.safety_supervisor_node import LocalTrainingSafetyAdapter
from mecanum_nav_rl.tasks.scenario_artifact import ScenarioArtifactLoader
from mecanum_nav_rl_interfaces.srv import LocalTrainingBackendControl as Control


def _load(name, filename):
    path = Path(__file__).resolve().parent / filename
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _check_fixture_books(books, *, run_id, invocation, expected_receipt_key):
    """Kiểm join fixture; không thay verifier campaign hoặc ReceiptGate C++."""
    issued = books['policy_adapter_issued']
    committed = books['b1_transition_committed']
    assert len(issued) == len(committed) == 1
    for name, rows in books.items():
        for row in rows:
            assert row['event'] == name and row['run_id'] == run_id
            assert row['invocation_id'] == invocation
            assert row['role'] == ('final' if name == 'policy_final_published' else 'worker')
    issue, commit = issued[0], committed[0]
    token = issue['facts']['transition_id']
    assert token and token == commit['facts']['transition_id']
    assert commit['facts']['receipt_key'] == expected_receipt_key
    publisher, sequence = map(int, commit['facts']['receipt_key'].split(':'))
    finals = [row for row in books['policy_final_published']
              if row['facts']['publish_sequence'] == sequence]
    applied = [row for row in books['policy_backend_applied']
               if row['facts']['publish_sequence'] == sequence]
    assert len(finals) == len(applied) == 1
    final, application = finals[0], applied[0]
    assert final['facts']['publisher_instance_id'] == publisher == application['facts']['publisher_instance_id']
    assert final['facts']['transition_id'] == application['facts']['transition_id'] == token
    assert issue['facts']['identity'] == final['facts']['identity'] == application['facts']['identity']
    assert issue['facts']['source_instance_id'] == final['facts']['source_instance_id'] == application['facts']['source_instance_id']
    assert issue['facts']['sequence'] == final['facts']['source_sequence'] == application['facts']['source_sequence']
    assert issue['facts']['step_index'] == final['facts']['step_index'] == application['facts']['step_index'] == commit['facts']['step_index']
    receipt = deserialize_message(bytes.fromhex(final['facts']['receipt_cdr_hex']), FinalIssuedCommandReceipt)
    status = deserialize_message(bytes.fromhex(application['facts']['status_cdr_hex']), SimulationContactState)
    assert receipt.final_publisher_instance_id == status.applied_final_publisher_instance_id == publisher
    assert receipt.final_publish_sequence == status.applied_final_publish_sequence == sequence
    assert receipt.transition_id == token and status.applied_receipt_valid
    assert status.session_id == 'b23-test' and status.config_hash == 'a'*64
    assert (status.episode_generation, status.reset_epoch, status.runtime_generation) == tuple(issue['facts']['identity'])
    assert application['facts']['status_received_ns'] >= final['facts']['receipt_publish_started_steady_ns']
    assert issue['collected_ns'] <= final['collected_ns'] <= application['collected_ns'] <= commit['collected_ns']
    return token, publisher, sequence



def _check_selected_native_witness(facts, native_trace):
    """Kiểm độc lập arithmetic và key của witness đã chọn, không dự báo liveness."""
    stamp = facts['zero_publish_stamp_ns']
    observed = facts['steady_ns']
    received = facts['native_receive_ns']
    native = facts['native_ingress_event']['fields']
    key = int(native['key'])
    source_sequence = int(native['source_sequence'])
    assert stamp > facts['target_cutoff_ns']
    assert 25_000_000 <= 100_000_000 - stamp % 100_000_000 <= 35_000_000
    assert 0 <= observed - received <= 100_000_000
    assert int(native['publisher']) == 55
    assert int(native['stamp_ns']) == stamp and int(native['receive_ns']) == received
    assert any(row[0] == 'enqueue' and row[1] == received and row[2] == key
               and row[3] == 4 and row[4] == source_sequence and row[5] == 1
               for row in native_trace)


def test_selected_native_witness_rejects_changed_facts():
    facts = {'zero_publish_stamp_ns': 1_170_000_000, 'target_cutoff_ns': 1_100_000_000,
             'steady_ns': 2_170_000_000, 'native_receive_ns': 2_170_000_000,
             'native_ingress_event': {'fields': {'publisher': '55', 'key': '11',
                  'source_sequence': '11', 'stamp_ns': '1170000000', 'receive_ns': '2170000000'}}}
    trace = [['enqueue', 2_170_000_000, 11, 4, 11, 1]]
    _check_selected_native_witness(facts, trace)
    for key, wrong in (('zero_publish_stamp_ns', 1_160_000_000),
                       ('target_cutoff_ns', 1_170_000_000),
                       ('steady_ns', 2_270_000_001)):
        damaged = copy.deepcopy(facts)
        damaged[key] = wrong
        with pytest.raises(AssertionError):
            _check_selected_native_witness(damaged, trace)
    with pytest.raises(AssertionError):
        _check_selected_native_witness(facts, [])




def _observed_pause_candidates(trace, native_rows, *, target_cutoff_ns, baseline_sequence):
    """Proxy witness tại mốc pause đã ghi; không bao phủ direct check giữa các mốc."""
    current = None
    candidates = []
    for row in trace:
        if row[0] == 'accepted':
            current = (row[3], row[4])
        if row[0] != 'pause_before_yield' or current is None or current[0] != 4:
            continue
        steady, ros = row[1:3]
        if not 25_000_000 <= 100_000_000 - ros % 100_000_000 <= 35_000_000:
            continue
        for native in native_rows:
            if native['kind'] != 'B23_SAFE_STOP_RECEIPT_INGRESS':
                continue
            fields = native['fields']
            stamp, received = int(fields['stamp_ns']), int(fields['receive_ns'])
            sequence, publication = int(fields['source_sequence']), int(fields['key'])
            if (fields['publisher'] == '55' and sequence == current[1]
                    and publication > baseline_sequence and stamp > target_cutoff_ns
                    and stamp // 100_000_000 == ros // 100_000_000
                    and 25_000_000 <= 100_000_000 - stamp % 100_000_000 <= 35_000_000
                    and 0 <= steady - received <= 100_000_000):
                candidates.append((steady, ros, sequence, publication))
    return candidates


def test_observed_pause_candidate_proxy():
    trace = [('accepted', 2_170_000_000, 1_170_000_000, 4, 12),
             ('pause_before_yield', 2_171_000_000, 1_170_000_000)]
    rows = [{'kind':'B23_SAFE_STOP_RECEIPT_INGRESS', 'fields': {
        'publisher':'55', 'key':'12', 'source_sequence':'12',
        'stamp_ns':'1170000000', 'receive_ns':'2170000000'}}]
    assert len(_observed_pause_candidates(trace, rows, target_cutoff_ns=1_100_000_000,
                                          baseline_sequence=3)) == 1
    assert not _observed_pause_candidates(trace, rows, target_cutoff_ns=1_170_000_000,
                                           baseline_sequence=3)
    trace[-1] = ('pause_before_yield', 2_180_000_000, 1_180_000_000)
    assert not _observed_pause_candidates(trace, rows, target_cutoff_ns=1_100_000_000,
                                           baseline_sequence=3)




def _history_snapshot_candidates(trace, *, target_cutoff_ns, baseline_sequence):
    """Điều kiện cần trên snapshot receipt history; không dự báo liveness."""
    candidates = []
    for row in trace:
        stage, ros, steady, source, sequence, instance, episode, reset, runtime, vx, vy, wz, receipts = row
        if not (source == 4 and instance == 44 and (episode, reset, runtime) == (1, 2, 3)
                and (vx, vy, wz) == (0.0, 0.0, 0.0)
                and 25_000_000 <= 100_000_000 - ros % 100_000_000 <= 35_000_000):
            continue
        for receipt in receipts:
            publisher, key, kind, receipt_source, receipt_sequence, stamp, _received, ep, re, ru, command, native = receipt
            if (publisher == 55 and key > baseline_sequence and kind == 'SAFE_STOP'
                    and receipt_source == 44 and receipt_sequence == sequence
                    and (ep, re, ru) == (1, 2, 3) and command == [0.0, 0.0, 0.0]
                    and stamp > target_cutoff_ns and stamp // 100_000_000 == ros // 100_000_000
                    and 25_000_000 <= 100_000_000 - stamp % 100_000_000 <= 35_000_000
                    and native is not None and 0 <= steady - int(native) <= 100_000_000):
                candidates.append((stage, ros, steady, sequence, key))
    return candidates


def test_history_snapshot_candidate_condition():
    receipt = [55, 12, 'SAFE_STOP', 44, 12, 1_170_000_000, 2_170_000_000,
               1, 2, 3, [0.0, 0.0, 0.0], '2170000000']
    row = ['native_after', 1_170_000_000, 2_170_000_000, 4, 12, 44,
           1, 2, 3, 0.0, 0.0, 0.0, [receipt]]
    assert _history_snapshot_candidates([row], target_cutoff_ns=1_100_000_000, baseline_sequence=3)
    assert not _history_snapshot_candidates([row], target_cutoff_ns=1_170_000_000, baseline_sequence=3)
    damaged = copy.deepcopy(row)
    damaged[-1][0][-1] = None
    assert not _history_snapshot_candidates([damaged], target_cutoff_ns=1_100_000_000, baseline_sequence=3)


def _direct_snapshot_candidates(trace, *, target_cutoff_ns, baseline_sequence):
    """Điều kiện cần cho direct witness trên snapshot test; không kiểm receipt history."""
    candidates = []
    for row in trace:
        stage, ros, steady, source, sequence, instance, episode, reset, runtime, vx, vy, wz, matches = row
        if not (source == 4 and instance == 44 and (episode, reset, runtime) == (1, 2, 3)
                and (vx, vy, wz) == (0.0, 0.0, 0.0)
                and 25_000_000 <= 100_000_000 - ros % 100_000_000 <= 35_000_000):
            continue
        for publisher, key, source_sequence, raw_stamp, raw_receive in matches:
            stamp, received = int(raw_stamp), int(raw_receive)
            if (publisher == '55' and int(key) > baseline_sequence
                    and int(source_sequence) == sequence and stamp > target_cutoff_ns
                    and stamp // 100_000_000 == ros // 100_000_000
                    and 25_000_000 <= 100_000_000 - stamp % 100_000_000 <= 35_000_000
                    and 0 <= steady - received <= 100_000_000):
                candidates.append((stage, ros, steady, sequence, int(key)))
    return candidates


def test_direct_snapshot_candidate_condition():
    row = ['native_after', 1_170_000_000, 2_170_000_000, 4, 12, 44,
           1, 2, 3, 0.0, 0.0, 0.0, [['55', '12', '12', '1170000000', '2170000000']]]
    assert _direct_snapshot_candidates([row], target_cutoff_ns=1_100_000_000, baseline_sequence=3)
    assert not _direct_snapshot_candidates([row], target_cutoff_ns=1_170_000_000, baseline_sequence=3)
    damaged = copy.deepcopy(row)
    damaged[4] = 13
    assert not _direct_snapshot_candidates([damaged], target_cutoff_ns=1_100_000_000, baseline_sequence=3)


def _check_one_timeout_clock_trace(trace, forced):
    """Kiểm interleaving fixture đã thu; không dự báo mọi lịch timeout."""
    seq = forced['safe_stop_sequence']
    tick_steady, tick_ros = forced['steady_ns'], forced['ros_ns']
    match = next(i for i, row in enumerate(trace)
                 if row[0] == 'gate_enqueue' and row[3] == 4 and row[4] == seq)
    enqueue = trace[match]
    physics = next(i for i in range(match + 1, len(trace)) if trace[i][0] == 'physics')
    yield_index = next(i for i in range(match + 1, len(trace)) if trace[i][0] == 'pause_before_yield')
    assert enqueue[1] - tick_steady == 10_000_004
    assert enqueue[2] == tick_ros and physics < yield_index
    assert trace[physics][2] == tick_ros + 10_000_000
    assert trace[yield_index][2] == trace[physics][2]
    assert 100_000_000 - trace[yield_index][2] % 100_000_000 == 20_000_000



def _check_native_ingress_after_enqueue(native_rows, native_trace):
    """Native witness không thể có trước Enqueue gate thành công cùng key."""
    enqueued = {(str(row[6]), str(row[2]), str(row[4]), str(row[7])): row[1]
                for row in native_trace if row[0] == 'enqueue' and row[5]}
    for row in native_rows:
        if row.get('kind') != 'B23_SAFE_STOP_RECEIPT_INGRESS':
            continue
        fields = row['fields']
        key = (fields['publisher'], fields['key'], fields['source_sequence'], fields['stamp_ns'])
        assert key in enqueued
        assert enqueued[key] <= int(fields['receive_ns'])


def test_native_witness_must_follow_gate_enqueue():
    trace = [('enqueue', 101, 7, 4, 3, 1, 55, 970)]
    row = {'kind': 'B23_SAFE_STOP_RECEIPT_INGRESS', 'fields': {
        'publisher': '55', 'key': '7', 'source_sequence': '3',
        'stamp_ns': '970', 'receive_ns': '101'}}
    _check_native_ingress_after_enqueue([row], trace)
    old_order = copy.deepcopy(row)
    old_order['fields']['receive_ns'] = '100'
    with pytest.raises(AssertionError):
        _check_native_ingress_after_enqueue([old_order], trace)
    with pytest.raises(AssertionError):
        _check_native_ingress_after_enqueue([row], [])



def _lattice_witness_possible(phase_ms, native_delay_ticks, final_offset_ms):
    """Superset lịch ảo: physics 10ms, delay dương qua ít nhất một physics.

    Bỏ qua current output, identity, sức khỏe và publication join: True chỉ
    là có thể theo lưới thời gian; False không phải kết luận runtime.
    """
    assert type(phase_ms) is int and phase_ms >= 0
    assert native_delay_ticks in (0, 1, 2) and final_offset_ms in (-10, 0, 10)
    minimum_advance = 0 if native_delay_ticks == 0 and final_offset_ms == -10 else 10_000_000
    for tick in range(10):
        stamp = (phase_ms * 1_000_000 + tick * 10_000_000) % 100_000_000
        current = stamp + minimum_advance
        if (65_000_000 <= stamp <= 75_000_000
                and 65_000_000 <= current <= 75_000_000):
            return True
    return False


def test_lattice_necessary_condition_over_requested_grid():
    # 10 phase × 3 native delay × 3 Safety offset × 3 Final offset.
    outcomes = [_lattice_witness_possible(phase, delay, final)
                for phase, delay, _safety, final in itertools.product(
                    range(0, 100, 10), range(3), (-10, 0, 10), (-10, 0, 10))]
    assert len(outcomes) == 270 and outcomes.count(True) == 30
    # Lưới phase khác có thể còn hai điểm trong cửa sổ; tránh suy công thức
    # 30/240 thành quy tắc tổng quát ngoài tập đã giao.
    assert _lattice_witness_possible(5, 1, -10)


def _fixture_safe_stop_revokes_pending(*, native_receive_ns, bound_ns):
    """Mô hình ranh giới ReceiptGate: đến sau bind mới revoke pending."""
    return bound_ns is not None and native_receive_ns > bound_ns


def test_pending_bind_boundary_model_before_and_after_applied():
    request_ns, bound_ns = 100, 110
    assert not _fixture_safe_stop_revokes_pending(native_receive_ns=request_ns - 1, bound_ns=bound_ns)
    assert not _fixture_safe_stop_revokes_pending(native_receive_ns=request_ns + 5, bound_ns=bound_ns)
    assert not _fixture_safe_stop_revokes_pending(native_receive_ns=bound_ns, bound_ns=bound_ns)
    assert _fixture_safe_stop_revokes_pending(native_receive_ns=bound_ns + 1, bound_ns=bound_ns)
    assert not _fixture_safe_stop_revokes_pending(native_receive_ns=bound_ns + 1, bound_ns=None)


MATRIX_OUTCOMES = []

@pytest.mark.parametrize('scenario', [f'mx_{p}_{d}_{a}_{b}' for p, d, a, b in itertools.product(range(0,100,10), range(3), (-10,0,10), (-10,0,10))])
def test_m1_real_policy_step_one_virtual_schedule(tmp_path, monkeypatch, scenario):
    """Producer giả chỉ vận chuyển fact; Safety, ingress, B1 và joins chạy thật."""
    _, phase, delay, safety_off, final_off = scenario.split('_')
    phase, delay, safety_off, final_off = map(int, (phase, delay, safety_off, final_off))
    geometry_prediction = None
    outcome_prediction = None
    if os.environ.get('M1_GEOMETRY_ORACLE') == '1':
        oracle = _load('m1_geometry_oracle', 'b23_m1_geometry_oracle.py')
        geometry_prediction = oracle.classify(phase, delay, safety_off, final_off)
        if os.environ.get('M1_GEOMETRY_OUTCOME') == '1':
            outcome_prediction = oracle.classify_outcome(phase, delay, safety_off, final_off)
    trace_timeout = os.environ.get('M1_TRACE_TIMEOUT') == '1'
    fixture_trace = []
    pending_native = []
    pending_backend = []
    split_backend = os.environ.get('M1_BACKEND_SPLIT') == '1'
    ack_delay_ticks = int(os.environ.get('M1_ACK_DELAY_TICKS', '1'))
    assert ack_delay_ticks in (1, 2)
    use_native = os.environ.get('M1_NATIVE_GATE') == '1'
    assert not use_native or split_backend
    if outcome_prediction is not None:
        assert use_native and split_backend and ack_delay_ticks == 1
    native_gate = (_load('m1_native_gate', 'b23_m1_native_gate_helper.py').NativeGate()
                   if use_native else None)
    ing = _load('m1_policy_ingress_fixture', 'test_local_training_ingress.py')
    safety = _load('m1_policy_safety_fixture', 'test_local_training_safety.py')
    runner = _load('m1_policy_worker_fixture', 'test_b23_runner.py')
    controls = _load('m1_policy_control_fixture', 'test_local_training_coordinator.py')
    f = ing.source.__wrapped__()
    f.advance(phase * 1_000_000)
    s = safety.local_adapter.__wrapped__()
    run_id = 'B23_M1_FIXTURE' if scenario.startswith(('early_bind_', 'mx_')) else 'M1-FIXTURE'
    invocation = 'fixture-1'
    worker_evidence = RunEvidence(tmp_path, 'worker', run_id=run_id, invocation_id=invocation)
    final_evidence = RunEvidence(tmp_path, 'final', run_id=run_id, invocation_id=invocation)
    writer_entered, writer_release = threading.Event(), threading.Event()
    writer_wait_start, writer_release_times, producer_during_wait = [], [], []
    decision_while_writer_blocked = []
    queue_writer = None
    if scenario.startswith('queue_writer_'):
        class VirtualTimestampSink:
            def record(self, name, facts, *, collected_ns):
                facts = dict(facts)
                virtual_ns = facts.pop('_fixture_virtual_collected_ns')
                if name == 'POLICY_STEP_DEADLINE_ARMED':
                    if scenario == 'queue_writer_error':
                        raise OSError('fixture writer failure')
                    writer_entered.set()
                    if not writer_release.wait(5):
                        raise TimeoutError('fixture writer release not signaled')
                worker_evidence.record(name, facts, collected_ns=virtual_ns)
            def close(self):
                worker_evidence.close()
        queue_writer = QueuedRunEvidence(VirtualTimestampSink(), capacity=4096)
    def worker_emit(name, facts):
        if name == 'POLICY_STEP_DEADLINE_ARMED' and scenario.startswith('writer_'):
            f.advance(int(scenario.removeprefix('writer_').removesuffix('ms')) * 1_000_000)
            s.clock.ros, s.clock.steady = f.clock.ros, f.clock.steady
        if queue_writer is None:
            worker_evidence.record(name, facts, collected_ns=f.clock.steady)
        else:
            if writer_wait_start and not writer_release.is_set():
                producer_during_wait.append((name, f.clock.steady))
            queue_writer.record(name, {**facts, '_fixture_virtual_collected_ns':f.clock.steady})
            if name == 'POLICY_STEP_DEADLINE_ARMED':
                writer_wait_start.append(f.clock.steady)
                if scenario == 'queue_writer_error':
                    queue_writer._queue.join()
                    queue_writer.raise_if_error()
                assert writer_entered.wait(5)
                if scenario == 'queue_writer_full':
                    queue_writer._queue.maxsize = 1
                    queue_writer.record('M1_FIXTURE_QUEUE_FILL', {'_fixture_virtual_collected_ns': f.clock.steady})
                    queue_writer.record('M1_FIXTURE_QUEUE_OVERFLOW', {'_fixture_virtual_collected_ns': f.clock.steady})
                if scenario == 'queue_writer_0ms':
                    writer_release_times.append(f.clock.steady)
                    writer_release.set()
    def final_emit(name, facts):
        final_evidence.record(name, facts, collected_ns=f.clock.steady)
    f.ingress.emit = worker_emit
    root = Path(__file__).resolve().parents[4]
    asset = json.loads((root/'artifacts/simulation/roadmap_b_b2/asset_manifest.json').read_text())
    artifact = ScenarioArtifactLoader(expected_gazebo_world_name=asset['world_id'],
        expected_world_file_sha256=asset['world_file_sha256']).load(
            (root/'ros2_ws/src/mecanum_nav_rl/scenarios/local_training/B2_SOAK_V1.json').read_text())
    transform = NS(transform=NS(translation=NS(x=-.031765, y=0., z=.14),
                                rotation=NS(x=0., y=0., z=0., w=1.)))
    b1 = LocalTrainingB1Adapter(f.ingress, artifact, asset, scan_transform=lambda:transform,
                                emit=worker_emit)
    b1.begin_reset()
    initial_receipt_1 = f.receipt(1)
    f.ingress.on_receipt(initial_receipt_1)
    if native_gate:
        assert native_gate.enqueue(initial_receipt_1, f.clock.steady)
        assert native_gate.consume(f.clock.ros, f.clock.steady) == (2, 1)
    f.advance()
    f.ingress.on_ground_truth(f.gt())
    initial_status = f.backend(iteration=1, sequence=1)
    initial_status.applied_receipt_valid = True
    initial_status.applied_final_publisher_instance_id = 55
    initial_status.applied_final_publish_sequence = 1
    initial_status.applied_physics_iteration = 1
    initial_status.applied_sim_stamp = ing.stamp(f.clock.ros)
    f.ingress.on_backend(initial_status)
    scan = copy.deepcopy(s.scan)
    scan.header.stamp = ing.stamp(f.clock.ros)
    f.ingress.on_scan(scan)
    reset_cutoff = f.clock.ros
    f.advance()
    f.ingress.on_ground_truth(f.gt())
    f.ingress.on_backend(f.backend(iteration=2, sequence=2))
    initial_receipt_2 = f.receipt(2)
    f.ingress.on_receipt(initial_receipt_2)
    if native_gate:
        assert native_gate.enqueue(initial_receipt_2, f.clock.steady)
        assert native_gate.consume(f.clock.ros, f.clock.steady) == (3, 2)
    _, selected = b1.commit_observation0(reset_cutoff)
    pending_ack = f.ack(Control.Request.OP_CONFIRM_OBSERVATION0)
    request = pending_ack.request
    request.observation0_cutoff = ing.stamp(reset_cutoff)
    request.selected_zero_final_publish_sequence = selected.receipt.final_publish_sequence
    request.adjacent_boundary_final_publish_sequence = selected.adjacent_receipt.final_publish_sequence
    f.ingress.confirm_observation0(BackendControlAck(serialize_message(request),
        pending_ack.response_bytes, pending_ack.observed_steady_ns))

    s.clock.ros, s.clock.steady = f.clock.ros, f.clock.steady
    adapter = LocalTrainingSafetyAdapter(s.node, s.adapter.context,
        now_steady_ns=lambda:s.clock.steady, emit=worker_emit)
    # Observation0 dựng sẵn đã phát hai zero từ cùng Safety source.
    adapter.safe_stop_sequence = max(selected.receipt.source_sequence,
                                     selected.adjacent_receipt.source_sequence)
    f.life.header.stamp = ing.stamp(f.clock.ros)
    adapter.on_lifecycle(f.life)
    adapter.set_policy_hold(True)
    scan.header.stamp = ing.stamp(f.clock.ros)
    adapter.on_scan(scan)
    f.ingress.bind_safety_publisher_gid(bytes(range(24)))
    def state_pub(msg):
        f.ingress.register_safety_publication(msg, source_instance_id=44)
        f.ingress.on_safety_state(msg)
    s.node._state_pub.publish = state_pub

    io, _ = runner.worker()
    io.ingress, io.safety = f.ingress, NS(local_training=adapter)
    io.now, io.ros_now = lambda:f.clock.steady, lambda:f.clock.ros
    io.deadline_ns = f.clock.steady + 2_000_000_000
    native_path = tmp_path/'native-events.jsonl'
    native_path.touch()
    io.descriptor = {'run_root':str(tmp_path), 'run_id':run_id, 'invocation_id':invocation,
        'session_id':'b23-test', 'config_hash':'a'*64, 'backend_instance_id':22,
        'coordinator_ingress_instance_id':11, 'server_leader_pid':999,
        'native_events_path':str(native_path)}
    if scenario.startswith(('early_bind_', 'mx_')):
        packet_path = tmp_path/'fixture-packet.json'
        packet_path.write_text(json.dumps({'run_id': run_id, 'case': 'R01a'}))
        io.descriptor['packet_path'] = str(packet_path)
    io.document = {'training':{'local_training':{'max_vx_mps':.25,
        'max_vy_mps':.2, 'max_wz_radps':.8}}}
    io.policy_source_id, io.safe_stop_source_id = 33, 44
    io._final_events_offset, io._final_events_partial = 0, b''
    io._final_policy_deferral_events, io._final_policy_publication_events = [], []
    io._native_offset, io._native_partial, io._native_input_watermark = 0, b'', 0

    trace_direct = os.environ.get('M1_TRACE_DIRECT') == '1'
    direct_trace, direct_dropped = [], [0]
    trace_history = os.environ.get('M1_TRACE_HISTORY') == '1'
    assert not trace_history or trace_direct
    history_trace, history_dropped, latest_history = [], [0], [()]
    if trace_history:
        import mecanum_nav_rl.runtime_simulation.b23_runner as runner_source
        original_history = runner_source.ingress_receipt_snapshot
        def capture_history(stage):
            output = adapter.last_output
            if output is None:
                return
            selected = []
            for receipt in latest_history[0]:
                if receipt.source_sequence != output.sequence:
                    continue
                key = (str(receipt.final_publisher_instance_id), str(receipt.final_publish_sequence),
                       str(receipt.source_sequence), str(receipt.publish_stamp_ns))
                native = getattr(io, '_native_safe_stop_ingress', {}).get(key, {})
                selected.append([receipt.final_publisher_instance_id, receipt.final_publish_sequence,
                    receipt.source.value, receipt.source_instance_id, receipt.source_sequence,
                    receipt.publish_stamp_ns, receipt.received_steady_ns,
                    receipt.lifecycle.episode_generation, receipt.lifecycle.reset_epoch,
                    receipt.lifecycle.runtime_generation, list(receipt.final_command),
                    native.get('fields', {}).get('receive_ns')])
            row = [stage, f.clock.ros, f.clock.steady, output.source, output.sequence,
                   output.source_instance_id, output.episode_generation, output.reset_epoch,
                   output.runtime_generation, output.twist.linear.x, output.twist.linear.y,
                   output.twist.angular.z, selected]
            if not history_trace or row != history_trace[-1]:
                if len(history_trace) < 16384:
                    history_trace.append(row)
                else:
                    history_dropped[0] += 1
        def observed_history(ingress):
            result = original_history(ingress)
            latest_history[0] = result
            capture_history('history')
            return result
        monkeypatch.setattr(runner_source, 'ingress_receipt_snapshot', observed_history)

    if trace_direct:
        def capture_direct(stage):
            output = adapter.last_output
            if output is None:
                return
            matches = []
            for key, value in getattr(io, '_native_safe_stop_ingress', {}).items():
                if len(key) == 4 and key[2] == str(output.sequence):
                    matches.append([*key, value.get('fields', {}).get('receive_ns')])
            row = [stage, f.clock.ros, f.clock.steady, output.source, output.sequence,
                   output.source_instance_id, output.episode_generation, output.reset_epoch,
                   output.runtime_generation, output.twist.linear.x, output.twist.linear.y,
                   output.twist.angular.z, matches]
            if not direct_trace or row != direct_trace[-1]:
                if len(direct_trace) < 16384:
                    direct_trace.append(row)
                else:
                    direct_dropped[0] += 1
        def observed_ros_now():
            capture_direct('ros')
            return f.clock.ros
        original_native_read = io.read_native_input_watermark
        def observed_native_read():
            result = original_native_read()
            capture_direct('native_after')
            if trace_history:
                capture_history('native_after')
            return result
        io.ros_now = observed_ros_now
        io.read_native_input_watermark = observed_native_read

    io._accepted_policy_event_keys = set()
    io._r01a_smoke = True
    io._event_sink, io._emit_lock, io.events = worker_emit, threading.RLock(), []
    io.emit = io._emit
    io.final = FinalPublicationView(55)
    io.final.ingress = f.ingress
    pending_receipts, published_receipts, request_times = [], [], []
    deferred_delivery = []
    next_scan = [(f.clock.ros // 100_000_000 + 1) * 100_000_000]
    next_lifecycle = [f.clock.ros + 200_000_000]
    heartbeat_times = []
    admission_times, receipt_times, application_times = [], {}, {}
    delayed_receive_times = {}
    invalidation_journal, pending_rejections = [], []
    fake_binding = {'token':None, 'bind_started_ns':None, 'bound_ns':None, 'inhibited':False, 'transition_id':None}
    def native_row(kind, fields, *, gate_arrival=False):
        if native_gate and kind == 'B23_SAFE_STOP_RECEIPT_INGRESS' and not gate_arrival:
            return
        row = {'kind':kind, 'fields':fields, 'run_id':run_id,
               'invocation_id':invocation, 'server_leader_pid':999}
        if kind == 'B23_SAFE_STOP_RECEIPT_INGRESS' and delay and not gate_arrival:
            due = f.clock.steady + delay * 10_000_000
            row['fields']['receive_ns'] = str(due)
            pending_native.append((due, row))
        else:
            with native_path.open('a') as stream:
                stream.write(json.dumps(row)+'\n')
    def safety_input(msg):
        assert msg.session_id == 'b23-test' and msg.config_hash == 'a'*64
        assert msg.ingress_instance_id == 11
        native_accept = True
        if msg.admission_state == msg.ADMISSION_POLICY_OPEN:
            source_ros = msg.header.stamp.sec * 1_000_000_000 + msg.header.stamp.nanosec
            native_accept = (bool(native_gate.admit(bytes(msg.admission_token), source_ros, f.clock.steady))
                             if native_gate else (fake_binding['token'] is not None
                             and bytes(msg.admission_token) == fake_binding['token']))
            if native_accept:
                admission_times.append(f.clock.steady)
        adapter.on_safety_input(msg)
        if native_accept:
            native_row('B23_SAFETY_INPUT_OBSERVED', {'session':'b23-test',
                'backend':'22','ingress':'11','sample':str(msg.sample_sequence)})
    f.ingress.publish = safety_input
    last_safe_source_sequence = [adapter.safe_stop_sequence]
    def receipt_pub(receipt):
        if receipt.source == receipt.SOURCE_SAFE_STOP:
            assert receipt.sequence == last_safe_source_sequence[0] + 1
            last_safe_source_sequence[0] = receipt.sequence
        published_receipts.append(copy.deepcopy(receipt))
        receipt_times[receipt.final_publish_sequence] = f.clock.steady
        delivered = copy.deepcopy(receipt)
        if receipt.source == receipt.SOURCE_POLICY:
            if scenario == 'wrong_receipt_uuid':
                delivered.transition_id = 'incorrect-transition'
            elif scenario == 'wrong_receipt_publisher':
                delivered.final_publisher_instance_id = 56
            elif scenario == 'wrong_receipt_lifecycle':
                delivered.reset_epoch += 1
            elif scenario == 'wrong_receipt_source':
                delivered.source_instance_id = 34
            elif scenario == 'wrong_source_sequence':
                delivered.sequence += 1
        if scenario == 'receipt_delay_one_tick' and receipt.source == receipt.SOURCE_POLICY:
            deferred_delivery.append(delivered)
        else:
            f.ingress.on_receipt(delivered, received_ns=f.clock.steady)
            if receipt.source == receipt.SOURCE_POLICY and scenario in ('duplicate_policy_receipt', 'conflicting_policy_receipt'):
                duplicate = copy.deepcopy(delivered)
                if scenario == 'conflicting_policy_receipt':
                    duplicate.transition_id = 'conflicting-transition'
                f.ingress.on_receipt(duplicate, received_ns=f.clock.steady)
            if fake_binding['inhibited']:
                due = f.clock.steady + delay * 10_000_000
                pending_rejections.append((due, receipt.final_publish_sequence))
            else:
                pending_receipts.append((copy.deepcopy(receipt), f.clock.steady))
        if receipt.source == receipt.SOURCE_SAFE_STOP:
            native_row('B23_SAFE_STOP_RECEIPT_INGRESS', {
                'publisher':str(receipt.final_publisher_instance_id),
                'key':str(receipt.final_publish_sequence),
                'source_sequence':str(receipt.sequence),
                'stamp_ns':str((receipt.header.stamp.sec*1_000_000_000 + receipt.header.stamp.nanosec)),
                'receive_ns':str(f.clock.steady)})
    final_node = NS(_local_training=True, _local_admitted=True, _session_id='b23-test',
        _policy_source=33, _safe_stop_source=44, _identity=f.life,
        _identity_received_ns=f.clock.steady, _final_publish_sequence=2,
        _publisher_instance_id=55, _scan_period_ns=100_000_000, _physics_step_ns=10_000_000,
        _cmd_pub=NS(publish=lambda _:None), _receipt_pub=NS(publish=receipt_pub),
        _emit=final_emit,
        get_clock=lambda:NS(now=lambda:NS(nanoseconds=f.clock.ros, to_msg=lambda:ing.stamp(f.clock.ros))),
        get_logger=lambda:NS(error=lambda error:None))
    monkeypatch.setattr(final_module, 'time', NS(monotonic_ns=lambda:f.clock.steady))
    pending_final = []
    next_safety = [f.clock.steady + ((20 + safety_off) % 20 or 20) * 1_000_000]
    def publish_accepted(msg):
        if trace_timeout:
            fixture_trace.append(('accepted', f.clock.steady, f.clock.ros, msg.source, msg.sequence))
        due = f.clock.steady + (10 + final_off) * 1_000_000
        if due == f.clock.steady:
            final_module.FinalTwistPublisherNode._on_accepted(final_node, msg)
        else:
            pending_final.append((due, copy.deepcopy(msg)))
    s.node._accepted_pub.publish = publish_accepted
    adapter.emit = io.emit
    def respond(req, _count):
        assert req.schema_version == req.SCHEMA_VERSION
        assert req.session_id == 'b23-test' and req.config_hash == 'a'*64
        assert req.expected_backend_instance_id == 22 and req.coordinator_ingress_instance_id == 11
        assert req.operation in (req.OP_BIND_PENDING_STEP, req.OP_INHIBIT)
        if req.operation == req.OP_BIND_PENDING_STEP:
            assert req.pending_step_index == req.pending_source_sequence == 1
            assert req.pending_transition_id == b1.lifecycle.snapshot.active_transition_identity.transition_id
            if not scenario.startswith('mx_'):
                request_times.append(f.clock.steady)
                fake_binding['bind_started_ns'] = f.clock.steady
            fake_binding['transition_id'] = req.pending_transition_id
        ack_delay = 20_000_000 if (scenario == 'ack_delay_one_tick' and req.operation == req.OP_BIND_PENDING_STEP) else 10_000_000
        if not scenario.startswith('mx_'):
            f.advance(ack_delay)
            s.clock.ros, s.clock.steady = f.clock.ros, f.clock.steady
        out = Control.Response()
        out.schema_version, out.backend_instance_id = out.RESPONSE_SCHEMA_VERSION, (23 if scenario == 'wrong_ack_identity' and req.operation == req.OP_BIND_PENDING_STEP else 22)
        out.request_sequence, out.result, out.reason_code = req.request_sequence, out.RESULT_APPLIED, out.REASON_NONE
        out.binding_revision = out.applied_binding_revision = req.expected_binding_revision + 1
        out.applied_physics_iteration = max(1, f.ingress._last_join_iteration)
        out.applied_sim_stamp = ing.stamp(f.clock.ros)
        if req.operation == req.OP_BIND_PENDING_STEP:
            if native_gate:
                barrier = req.action_barrier_stamp.sec * 1_000_000_000 + req.action_barrier_stamp.nanosec
                assert native_gate.bind(req.pending_step_index, req.pending_transition_id, barrier,
                                        f.clock.ros, f.clock.steady)
            out.pending_admission_token = [7]*16
            fake_binding['token'] = bytes(out.pending_admission_token)
            fake_binding['bound_ns'] = f.clock.steady
        else:
            if native_gate:
                native_gate.inhibit(f.clock.steady)
            fake_binding['token'] = None
            inhibit_times.append(f.clock.steady)
            if split_backend:
                fake_binding['inhibited'] = True
                for receipt, received_ns in pending_receipts:
                    native_due_ns = received_ns + delay * 10_000_000
                    if native_due_ns <= f.clock.steady:
                        invalidation_journal.append(('invalidated_in_gate', receipt.final_publish_sequence, f.clock.steady))
                    else:
                        pending_rejections.append((native_due_ns, receipt.final_publish_sequence))
                pending_receipts.clear()
        return out
    late_futures = []
    inhibit_times, late_completion_times = [], []
    class DeferredFuture:
        def __init__(self, value):
            self.value, self.callbacks, self.ready = value, [], False
        def add_done_callback(self, callback):
            self.callbacks.append(callback)
        def done(self):
            return self.ready
        def result(self):
            assert self.ready
            return self.value
        def cancel(self):
            return False  # RPC native mô hình không hủy được.
        def complete(self):
            late_completion_times.append(f.clock.steady)
            self.ready = True
            for callback in self.callbacks:
                callback(self)
    class DeferredClient(controls.Client):
        def call_async(self, request):
            if request.operation != request.OP_BIND_PENDING_STEP:
                return super().call_async(request)
            self.raw.append(serialize_message(request))
            future = DeferredFuture(self.respond(request, len(self.raw)))
            late_futures.append(future)
            return future
    pending_rpc = []
    class MatrixClient(controls.Client):
        def call_async(self, request):
            self.raw.append(serialize_message(request))
            request = deserialize_message(self.raw[-1], Control.Request)
            if request.operation == request.OP_BIND_PENDING_STEP:
                request_times.append(f.clock.steady)
                fake_binding['bind_started_ns'] = f.clock.steady
            future = DeferredFuture(None)
            pending_rpc.append((f.clock.steady + ack_delay_ticks * 10_000_000,
                                request, future, len(self.raw)))
            return future
    client = MatrixClient(respond) if scenario.startswith('mx_') else (DeferredClient(respond) if scenario == 'early_bind_cancel_late_ack' else controls.Client(respond))
    outer_task = []
    io.control = BackendControlSession(LocalTrainingBackendControlPort(client),
        BackendSessionIdentity('b23-test','a'*64,'b'*64,11,22),
        emit=worker_emit, now_ns=io.now, pause=lambda seconds:pause(seconds))
    io.policy_publisher = NS(publish=adapter.on_command)
    next_physics = [f.clock.steady + 10_000_000]
    scheduler_stopping = [False]
    cleanup_residual_receipts = []
    async def pause(seconds):
        target = f.clock.steady + max(1, round(seconds * 1_000_000_000))
        due_times = [] if scheduler_stopping[0] else [next_physics[0], next_safety[0]]
        due_times += [due for due, _ in pending_final]
        due_times += [due for due, _ in pending_native]
        due_times += [due for due, _ in pending_rejections]
        if native_gate:
            due_times += [received + delay * 10_000_000 for _, received in pending_receipts]
        if split_backend:
            due_times += [due for due, _ in pending_backend]
        due_times += [due for due, *_ in pending_rpc]
        f.clock.steady = max(f.clock.steady + (1 if split_backend else 0), min(target, *due_times))
        s.clock.ros, s.clock.steady = f.clock.ros, f.clock.steady
        ready_final = [msg for due, msg in pending_final if due <= f.clock.steady]
        pending_final[:] = [(due, msg) for due, msg in pending_final if due > f.clock.steady]
        for msg in ready_final:
            if trace_timeout:
                fixture_trace.append(('before_final', f.clock.steady, f.clock.ros, msg.source, msg.sequence))
            f.clock.steady += 1
            s.clock.steady = f.clock.steady
            final_module.FinalTwistPublisherNode._on_accepted(final_node, msg)
            f.clock.steady += 1
            s.clock.steady = f.clock.steady
        if native_gate:
            ready_receipts = [(receipt, received) for receipt, received in pending_receipts
                              if received + delay * 10_000_000 <= f.clock.steady]
            pending_receipts[:] = [(receipt, received) for receipt, received in pending_receipts
                                   if received + delay * 10_000_000 > f.clock.steady]
            for receipt, received in ready_receipts:
                if trace_timeout:
                    fixture_trace.append(('gate_enqueue', f.clock.steady, f.clock.ros, receipt.source,
                                          receipt.sequence, receipt.final_publish_sequence))
                if not native_gate.enqueue(receipt, f.clock.steady):
                    raise RuntimeError('C++ ReceiptGate enqueue: ' + native_gate.reason())
                if receipt.source == receipt.SOURCE_SAFE_STOP:
                    stamp = receipt.header.stamp.sec * 1_000_000_000 + receipt.header.stamp.nanosec
                    native_row('B23_SAFE_STOP_RECEIPT_INGRESS', {
                        'publisher': str(receipt.final_publisher_instance_id),
                        'key': str(receipt.final_publish_sequence),
                        'source_sequence': str(receipt.sequence), 'stamp_ns': str(stamp),
                        'receive_ns': str(f.clock.steady)}, gate_arrival=True)
        ready_rpc = [(request, future, count) for due, request, future, count in pending_rpc
                     if due <= f.clock.steady]
        pending_rpc[:] = [(due, request, future, count) for due, request, future, count in pending_rpc
                          if due > f.clock.steady]
        for request, future, count in ready_rpc:
            future.value = respond(request, count)
            future.complete()
        due_rows = [row for due, row in pending_native if due <= f.clock.steady]
        pending_native[:] = [(due, row) for due, row in pending_native if due > f.clock.steady]
        ready_rejections = [(due, sequence) for due, sequence in pending_rejections if due <= f.clock.steady]
        pending_rejections[:] = [(due, sequence) for due, sequence in pending_rejections if due > f.clock.steady]
        for due, sequence in ready_rejections:
            invalidation_journal.append(('rejected_after_inhibit', sequence, f.clock.steady))
        if due_rows:
            with native_path.open('a') as stream:
                for row in due_rows:
                    stream.write(json.dumps(row)+'\n')
        if split_backend:
            ready_backend = [msg for due, msg in pending_backend if due <= f.clock.steady]
            pending_backend[:] = [(due, msg) for due, msg in pending_backend if due > f.clock.steady]
            for msg in ready_backend:
                f.ingress.on_backend(msg)
                adapter.on_backend(msg)
        if not scheduler_stopping[0] and f.clock.steady >= next_physics[0]:
            next_physics[0] += 10_000_000
            f.clock.ros += 10_000_000
            if trace_timeout:
                fixture_trace.append(('physics', f.clock.steady, f.clock.ros))
            s.clock.ros, s.clock.steady = f.clock.ros, f.clock.steady
            life = copy.deepcopy(f.life)
            life.header.stamp = ing.stamp(f.clock.ros)
            if split_backend:
                if f.clock.ros >= next_lifecycle[0]:
                    next_lifecycle[0] += 200_000_000
                    f.ingress.bind_lifecycle(life)
                    adapter.on_lifecycle(life)
                    heartbeat_times.append((f.clock.ros, f.clock.steady))
            else:
                adapter.on_lifecycle(life)
            if deferred_delivery:
                f.advance(1)
                s.clock.ros, s.clock.steady = f.clock.ros, f.clock.steady
                delayed_receipt = deferred_delivery.pop(0)
                f.ingress.on_receipt(delayed_receipt, received_ns=f.clock.steady)
                delayed_receive_times[delayed_receipt.final_publish_sequence] = f.clock.steady
                pending_receipts.append((delayed_receipt, f.clock.steady))
                f.advance(1)
                s.clock.ros, s.clock.steady = f.clock.ros, f.clock.steady
            iteration = f.ingress._last_join_iteration + 1
            f.ingress.on_ground_truth(f.gt())
            status = f.backend(iteration=iteration, sequence=iteration)
            if native_gate:
                if native_gate.lib.m1_gate_watchdog(native_gate.ptr, f.clock.steady):
                    raise RuntimeError('C++ ReceiptGate watchdog expired')
                disposition, native_key = native_gate.consume(f.clock.ros, f.clock.steady)
                if disposition == 6:
                    raise RuntimeError('C++ ReceiptGate fault: ' + native_gate.reason())
                if disposition in (2, 3):
                    status.applied_receipt_valid = True
                    status.applied_final_publisher_instance_id = 55
                    status.applied_final_publish_sequence = native_key
                    status.applied_physics_iteration = iteration
                    status.applied_sim_stamp = ing.stamp(f.clock.ros)
                    application_times[native_key] = f.clock.steady
            else:
                if (pending_receipts and f.clock.steady - pending_receipts[0][1] >= max(10_000_000, delay * 10_000_000)
                        and not (scenario == 'application_delay_one_tick'
                        and pending_receipts[0][0].source == pending_receipts[0][0].SOURCE_POLICY
                        and f.clock.steady - pending_receipts[0][1] < 20_000_000)):
                    receipt, received_ns = pending_receipts.pop(0)
                    if (receipt.source == receipt.SOURCE_SAFE_STOP
                            and _fixture_safe_stop_revokes_pending(
                                native_receive_ns=received_ns + delay * 10_000_000,
                                bound_ns=fake_binding['bound_ns'])):
                        fake_binding['token'] = None
                    allowed_application = (receipt.source != receipt.SOURCE_POLICY or
                        (fake_binding['token'] is not None and receipt.transition_id == fake_binding['transition_id']
                         and receipt.source_instance_id == 33 and receipt.sequence == 1))
                    if allowed_application and not (scenario == 'missing_application' and receipt.source == receipt.SOURCE_POLICY):
                        status.applied_receipt_valid = True
                        status.applied_final_publisher_instance_id = receipt.final_publisher_instance_id
                        status.applied_final_publish_sequence = receipt.final_publish_sequence
                        status.applied_physics_iteration = iteration
                        status.applied_sim_stamp = ing.stamp(f.clock.ros)
                        application_times[receipt.final_publish_sequence] = f.clock.steady
                        if scenario == 'wrong_backend_session' and receipt.source == receipt.SOURCE_POLICY:
                            status.session_id = 'wrong-session'
            if split_backend:
                pending_backend.append((f.clock.steady, status))
            else:
                f.ingress.on_backend(status)
                adapter.on_backend(status)
            if f.clock.ros >= next_scan[0]:
                next_scan[0] += 100_000_000
                fresh_scan = copy.deepcopy(scan)
                fresh_scan.header.stamp = ing.stamp(f.clock.ros)
                f.ingress.on_scan(fresh_scan)
                adapter.on_scan(fresh_scan)
        if not scheduler_stopping[0] and f.clock.steady >= next_safety[0]:
            next_safety[0] += 20_000_000
            adapter.tick()
        if trace_timeout:
            fixture_trace.append(('pause_before_yield', f.clock.steady, f.clock.ros))
        await asyncio.sleep(0)
    io.pause = pause
    if geometry_prediction is not None:
        original_align_for_oracle = io.align_policy_step_launch_window
        async def align_with_oracle_check(*args, **kwargs):
            callback = kwargs.get('after_native_ingress')
            if callback is not None:
                async def after_native_ingress(aligned):
                    assert geometry_prediction != 'NO_GEOMETRY', (
                        'geometry oracle bị phản ví dụ trước callback', scenario, aligned)
                    return await callback(aligned)
                kwargs['after_native_ingress'] = after_native_ingress
            return await original_align_for_oracle(*args, **kwargs)
        io.align_policy_step_launch_window = align_with_oracle_check
    retries = []
    if scenario == 'early_bind_zero_superseded':
        original_align = io.align_policy_step_launch_window
        async def align_with_one_intervening_tick(*args, **kwargs):
            callback = kwargs['after_native_ingress']
            async def after_native_ingress(aligned):
                if not retries:
                    original_sequence = adapter.last_output.sequence
                    adapter.tick()
                    assert adapter.last_output.sequence > original_sequence
                    before_requests = len(request_times)
                    result = await callback(aligned)
                    assert result.get('retry_alignment') is True
                    assert len(request_times) == before_requests
                    retries.append((original_sequence, adapter.last_output.sequence))
                    return result
                return await callback(aligned)
            kwargs['after_native_ingress'] = after_native_ingress
            return await original_align(*args, **kwargs)
        io.align_policy_step_launch_window = align_with_one_intervening_tick
    cleanup_errors, close_errors, stop_errors, context_closed, stop_records = [], [], [], [], []
    async def exercise():
        outer_task.append(asyncio.current_task())
        primary_error = None
        try:
            return await io.policy_step(b1, (0., .4, 0.))
        except BaseException as error:
            primary_error = error
            raise
        finally:
            if queue_writer is not None:
                decision_while_writer_blocked.append(not writer_release.is_set())
            try:
                scheduler_stopping[0] = split_backend
                adapter.set_policy_hold(True)
                if split_backend:
                    adapter.set_stream_enabled(False)
                f.ingress.inhibit()
                if b1.lifecycle.snapshot.step_in_progress:
                    b1.lifecycle.abort_step('M1 fixture cleanup')
                await io.control.inhibit(deadline_ns=io.now()+1_000_000_000)
                if split_backend:
                    cleanup_deadline = f.clock.steady + 1_000_000_000
                    while pending_final or pending_native or pending_backend or pending_rpc or pending_rejections:
                        if f.clock.steady >= cleanup_deadline:
                            raise TimeoutError('fixture event drain deadline')
                        await pause(0.001)
                    cleanup_residual_receipts.append(len(pending_receipts))
                    print('MODEL_INHIBIT_JOURNAL', scenario, invalidation_journal)
                for future in late_futures:
                    future.complete()
                io.control.cancel_pending_calls()
            except BaseException as cleanup_error:
                cleanup_errors.append(cleanup_error)
                if primary_error is None:
                    raise
    try:
        if scenario == 'early_bind_cancel_late_ack':
            with pytest.raises(asyncio.CancelledError):
                asyncio.run(exercise())
        elif scenario.startswith('mx_'):
            try:
                result = asyncio.run(exercise())
                assert outcome_prediction != 'NO_BIND_NO_B1', (scenario, outcome_prediction)
                MATRIX_OUTCOMES.append((scenario, 'COMMIT'))
            except (TimeoutError, RuntimeError) as error:
                if not native_gate and split_backend and scenario == 'mx_90_0_-10_-10':
                    raise AssertionError('Heartbeat fixture phase 90 phải commit') from error
                if not native_gate and scenario == 'mx_0_0_-10_-10':
                    if split_backend:
                        raise AssertionError('Lịch giả đã chọn phải commit theo ordering fixture') from error
                    assert type(error) is RuntimeError
                    assert str(error) == 'R08 latest backend state is not a fresh healthy zero'
                allowed = ('C++ ReceiptGate', 'SAFE_STOP application before pending step',
                           'exact post-cutoff SAFE_STOP application in POLICY bind window',
                           'first post-ACK admission publication',
                           'exact POLICY receipt or pinned publisher cutoff evidence',
                           'POLICY step missing facts before deadline',
                           'post-cutoff native SAFE_STOP ingress with POLICY bind window',
                           'R08 latest backend state is not a fresh healthy zero')
                assert any(str(error).startswith(prefix) for prefix in allowed), str(error)
                assert not (tmp_path/'b1_transition_committed.jsonl').exists()
                assert not b1.lifecycle.snapshot.step_in_progress
                assert not io.control.owned_calls and fake_binding['token'] is None
                assert not cleanup_errors and not pending_rpc
                if split_backend:
                    assert not pending_final and not pending_native and not pending_backend and not pending_receipts and not pending_rejections
                    print('TEARDOWN_RESIDUAL_RECEIPTS', scenario, cleanup_residual_receipts)
                assert f.ingress.pending_ack is None
                assert f.ingress.admission_state == LocalTrainingSafetyInput.ADMISSION_INHIBITED
                assert adapter.policy_hold is True
                if outcome_prediction == 'NO_BIND_NO_B1':
                    events = [json.loads(line) for line in
                              (tmp_path / 'worker-events.jsonl').read_text().splitlines()]
                    assert not any(row['event'] == 'CONTROL_REQUEST'
                                   and row['facts'].get('operation') == Control.Request.OP_BIND_PENDING_STEP
                                   for row in events)
                    assert not (tmp_path / 'b1_transition_committed.jsonl').exists()
                MATRIX_OUTCOMES.append((scenario, type(error).__name__ + ':' + str(error)))
                print('M1_MATRIX', scenario, type(error).__name__, str(error))
                return
        elif scenario in ('normal', 'duplicate_policy_receipt', 'writer_100ms', 'early_bind_normal', 'ack_delay_one_tick', 'application_delay_one_tick', 'queue_writer_0ms', 'queue_writer_5ms', 'queue_writer_25ms', 'queue_writer_100ms'):
            result = asyncio.run(exercise())
        else:
            with pytest.raises((RuntimeError, TimeoutError, ValueError)) as raised:
                asyncio.run(exercise())
            print('fixture failure', scenario, type(raised.value).__name__, str(raised.value))
            if scenario == 'queue_writer_full':
                assert 'capacity exceeded' in str(raised.value)
            elif scenario == 'queue_writer_error':
                assert 'queued worker evidence writer failed' in str(raised.value)
                assert isinstance(raised.value.__cause__, OSError)
            elif scenario in ('writer_5ms', 'writer_25ms', 'receipt_delay_one_tick', 'early_bind_zero_superseded'):
                assert isinstance(raised.value, TimeoutError)
                assert 'POLICY step missing facts before deadline' in str(raised.value)
            elif scenario == 'missing_application':
                assert isinstance(raised.value, TimeoutError)
                assert 'POLICY step missing facts before deadline' in str(raised.value)
            elif scenario == 'wrong_ack_identity':
                assert 'backend ACK identity/schema mismatch' in str(raised.value)
            elif scenario in ('wrong_receipt_uuid', 'wrong_source_sequence'):
                assert 'receipt B1 transition identity' in str(raised.value)
            elif scenario == 'conflicting_policy_receipt':
                assert 'receipt same publication key changed bytes' in str(raised.value)
            elif scenario == 'wrong_backend_session':
                assert 'backend source identity/schema mismatch' in str(raised.value)
            elif scenario == 'wrong_receipt_source':
                assert 'receipt source identity/twist invalid' in str(raised.value)
            else:
                assert 'receipt publication source/order/context mismatch' in str(raised.value)
    finally:
        if scenario in ('queue_writer_full', 'queue_writer_error'):
            io.subscriptions, io.executor, io.pump_task, io.calls = [], None, None, []
            io._r07b_cleanup_control = None
            io._stop_worker_executor_thread = lambda **kwargs: True
            io.close_context = lambda: context_closed.append(True) or []
            original_emit = io.emit
            def capture_stop_emit(name, facts):
                if name == 'WORKER_CLEANUP':
                    stop_records.append(copy.deepcopy(facts))
                return original_emit(name, facts)
            io.emit = capture_stop_emit
            try:
                asyncio.run(io.stop(deadline_ns=io.now()+1_000_000_000))
            except RuntimeError as error:
                stop_errors.append(error)
        if queue_writer is not None and writer_wait_start and not writer_release.is_set() and scenario not in ('queue_writer_full', 'queue_writer_error'):
            delay_ms = int(scenario.removeprefix('queue_writer_').removesuffix('ms'))
            target = writer_wait_start[0] + ((delay_ms + 9) // 10) * 10_000_000
            if f.clock.steady < target:
                f.advance(target - f.clock.steady)
            writer_release_times.append(f.clock.steady)
        writer_release.set()
        if queue_writer is None:
            worker_evidence.close()
        else:
            try:
                queue_writer.close(deadline_ns=time.monotonic_ns() + 5_000_000_000)
            except RuntimeError as error:
                close_errors.append(error)
                if scenario not in ('queue_writer_full', 'queue_writer_error'):
                    raise
        final_evidence.close()
        if trace_history:
            (tmp_path / 'fixture-history-trace.json').write_text(json.dumps(
                {'rows': history_trace, 'dropped': history_dropped[0]}, indent=2))
            if native_gate and split_backend and scenario == 'mx_0_0_-10_0':
                assert history_dropped[0] == 0
                recorded = [json.loads(line) for line in (tmp_path / 'worker-events.jsonl').read_text().splitlines()]
                timeout = next(row['facts'] for row in recorded
                               if row['event'] == 'POLICY_STEP_BIND_WINDOW_ALIGNMENT_TIMED_OUT')
                assert any(row[0] == 'history' for row in history_trace)
                assert any(row[0] == 'native_after' for row in history_trace)
                assert not _history_snapshot_candidates(
                    history_trace, target_cutoff_ns=timeout['target_cutoff_ns'],
                    baseline_sequence=timeout['baseline_publish_sequence'])
        if trace_direct:
            (tmp_path / 'fixture-direct-trace.json').write_text(json.dumps(
                {'rows': direct_trace, 'dropped': direct_dropped[0]}, indent=2))
            if native_gate and split_backend and scenario == 'mx_0_0_-10_0':
                assert direct_dropped[0] == 0
                recorded = [json.loads(line) for line in (tmp_path / 'worker-events.jsonl').read_text().splitlines()]
                timeout = next(row['facts'] for row in recorded
                               if row['event'] == 'POLICY_STEP_BIND_WINDOW_ALIGNMENT_TIMED_OUT')
                assert any(row[0] == 'native_after' for row in direct_trace)
                assert not _direct_snapshot_candidates(
                    direct_trace, target_cutoff_ns=timeout['target_cutoff_ns'],
                    baseline_sequence=timeout['baseline_publish_sequence'])
        if trace_timeout:
            (tmp_path / 'fixture-clock-trace.json').write_text(json.dumps(fixture_trace, indent=2))
            if native_gate and split_backend and scenario == 'mx_0_0_-10_0':
                recorded = [json.loads(line) for line in (tmp_path / 'worker-events.jsonl').read_text().splitlines()]
                forced = next(row['facts'] for row in recorded
                              if row['event'] == 'POLICY_BIND_ALIGNMENT_FORCED_REAL_SAFE_STOP_TICK')
                _check_one_timeout_clock_trace(fixture_trace, forced)
                timeout = next(row['facts'] for row in recorded
                               if row['event'] == 'POLICY_STEP_BIND_WINDOW_ALIGNMENT_TIMED_OUT')
                native_rows = [json.loads(line) for line in native_path.read_text().splitlines()]
                assert not _observed_pause_candidates(
                    fixture_trace, native_rows, target_cutoff_ns=timeout['target_cutoff_ns'],
                    baseline_sequence=timeout['baseline_publish_sequence'])
        if native_gate:
            native_rows = [json.loads(line) for line in native_path.read_text().splitlines()]
            _check_native_ingress_after_enqueue(native_rows, native_gate.trace)
            if (split_backend and ack_delay_ticks == 1
                    and not _lattice_witness_possible(phase, delay, final_off)):
                recorded = [json.loads(line) for line in (tmp_path / 'worker-events.jsonl').read_text().splitlines()]
                assert not any(row['event'] == 'POLICY_STEP_BIND_WINDOW_ALIGNED_AFTER_SCAN_CUTOFF'
                               for row in recorded)
            (tmp_path/'native-gate-trace.json').write_text(json.dumps(native_gate.trace, indent=2))
            native_gate.close()
    if scenario in ('queue_writer_full', 'queue_writer_error'):
        assert close_errors and stop_errors and context_closed == [True]
        assert 'queued worker evidence writer failed' in str(stop_errors[0])
        assert len(stop_records) == 1
        assert any(error.startswith('inhibit:') for error in stop_records[0]['errors'])
        assert f.ingress.pending_ack is None
        assert f.ingress.admission_state == LocalTrainingSafetyInput.ADMISSION_INHIBITED
        assert not (tmp_path/'b1_transition_committed.jsonl').exists()
        submitted_ops = [deserialize_message(raw, Control.Request).operation for raw in client.raw]
        assert Control.Request.OP_INHIBIT not in submitted_ops
        assert not inhibit_times and fake_binding['token'] is None
        assert not b1.lifecycle.snapshot.step_in_progress and not io.control.owned_calls
        print('queue failure submitted operations', scenario, submitted_ops)
        for error in cleanup_errors:
            print(''.join(traceback.format_exception(error)))
        print('queue failure state', scenario, 'step_in_progress', b1.lifecycle.snapshot.step_in_progress,
              'owned_calls', len(io.control.owned_calls), 'fake_token', fake_binding['token'],
              'inhibit_acks', len(inhibit_times))
        print('production stop reached close_context; WORKER_CLEANUP facts:', stop_records[0])
        print('production stop final emit failed:', str(stop_errors[0]))
        print('queue failure cleanup errors', scenario, [str(error) for error in cleanup_errors],
              [str(error) for error in close_errors])
        return
    assert not cleanup_errors and not close_errors
    if split_backend:
        assert not pending_final and not pending_native and not pending_backend and not pending_receipts and not pending_rejections and not pending_rpc
    if scenario == 'early_bind_zero_superseded':
        assert len(retries) == 1 and request_times
    if scenario == 'early_bind_cancel_late_ack':
        assert len(late_futures) == 1 and late_futures[0].ready
        assert len(late_futures[0].callbacks) == 1
        assert request_times[0] < inhibit_times[0] <= late_completion_times[0]
        assert late_completion_times[0] - request_times[0] < 100_000_000
        assert f.ingress.pending_ack is None
        assert f.ingress.admission_state == LocalTrainingSafetyInput.ADMISSION_INHIBITED
        assert not any(receipt.source == receipt.SOURCE_POLICY for receipt in published_receipts)
        assert not (tmp_path/'policy_adapter_issued.jsonl').exists()
    if not scenario.startswith('mx_') and scenario not in ('normal', 'duplicate_policy_receipt', 'writer_100ms', 'early_bind_normal', 'ack_delay_one_tick', 'application_delay_one_tick', 'queue_writer_0ms', 'queue_writer_5ms', 'queue_writer_25ms', 'queue_writer_100ms'):
        if scenario == 'receipt_delay_one_tick':
            policy_receipt = next(item for item in published_receipts if item.source == item.SOURCE_POLICY)
            sequence = policy_receipt.final_publish_sequence
            assert delayed_receive_times[sequence] - receipt_times[sequence] == 10_000_001
            assert application_times[sequence] >= delayed_receive_times[sequence]
            assert not deferred_delivery
        assert not (tmp_path/'b1_transition_committed.jsonl').exists()
        assert not b1.lifecycle.snapshot.step_in_progress
        assert not io.control.owned_calls and fake_binding['token'] is None
        return
    if scenario.startswith('queue_writer_'):
        assert writer_entered.is_set() and writer_release.is_set()
        delay_ms = int(scenario.removeprefix('queue_writer_').removesuffix('ms'))
        expected_wait_ns = ((delay_ms + 9) // 10) * 10_000_000
        assert len(writer_release_times) == 1
        assert writer_release_times[0] >= writer_wait_start[0] + expected_wait_ns
        assert len(decision_while_writer_blocked) == 1
        print('writer_fixture', scenario, 'wait_ns', writer_release_times[0] - writer_wait_start[0],
              'producer_events', len(producer_during_wait),
              'decision_before_release', decision_while_writer_blocked[0])
        if scenario != 'queue_writer_0ms':
            assert producer_during_wait
    books = {}
    for name in ('policy_adapter_issued','policy_final_published',
                 'policy_backend_applied','b1_transition_committed'):
        books[name] = [json.loads(line) for line in (tmp_path/(name+'.jsonl')).read_text().splitlines()]
    transition_id, publisher, sequence = _check_fixture_books(
        books, run_id=run_id, invocation=invocation,
        expected_receipt_key=result.issued_receipt_id)
    assert transition_id == result.transition_identity.transition_id
    if native_gate:
        assert any(row[0] == 'consume' and row[2] == 3 and row[3] == sequence
                   for row in native_gate.trace)
    rows = [json.loads(line) for line in (tmp_path/'worker-events.jsonl').read_text().splitlines()]
    if native_gate:
        selected = [row for row in rows if row['event'] == 'POLICY_STEP_BIND_WINDOW_ALIGNED_AFTER_SCAN_CUTOFF']
        assert selected
        for row in selected:
            _check_selected_native_witness(row['facts'], native_gate.trace)
    if not native_gate and split_backend and scenario == 'mx_0_0_-10_-10':
        events = [row['event'] for row in rows]
        assert events.index('EXACT_ZERO_APPLICATION_JOINED_WITH_PENDING_BIND') < next(
            i for i, row in enumerate(rows)
            if row['event'] == 'PHYSICS_PAIR' and row['facts'].get('iteration') == 19)
    if scenario == 'duplicate_policy_receipt':
        received_keys = [row['facts']['receipt_key'] for row in rows
                         if row['event'] == 'RECEIPT_RECEIVED']
        for receipt in published_receipts:
            if receipt.source == receipt.SOURCE_POLICY:
                key = f'{receipt.final_publisher_instance_id}:{receipt.final_publish_sequence}'
                assert received_keys.count(key) == 1
    request_row = next(row for row in rows if row['event'] == 'CONTROL_REQUEST')
    ack_row = next(row for row in rows if row['event'] == 'ACK_OBSERVED')
    assert request_row['facts']['operation'] == Control.Request.OP_BIND_PENDING_STEP
    assert request_row['facts']['started_ns'] == request_times[0]
    assert request_times[0] < ack_row['facts']['observed_ns']
    if native_gate and split_backend and ack_delay_ticks == 2:
        assert ack_row['facts']['observed_ns'] - request_times[0] >= 20_000_000
        assert any(row['event'] == 'PHYSICS_PAIR'
                   and request_times[0] < row['collected_ns'] < ack_row['facts']['observed_ns']
                   for row in rows)
    if scenario == 'ack_delay_one_tick':
        assert ack_row['facts']['observed_ns'] - request_times[0] == 20_000_000
    assert request_row['collected_ns'] < ack_row['collected_ns']
    assert admission_times and ack_row['facts']['observed_ns'] <= admission_times[0]
    assert publisher == 55
    if scenario.startswith('queue_writer_'):
        assert transition_id == 'b15d7778-4cab-5b88-9365-fe06844ed33b'
        assert sequence == 18
        controls_seen = [(row['event'], row['facts'].get('operation')) for row in rows
                         if row['event'] in ('CONTROL_REQUEST', 'ACK_OBSERVED')]
        assert controls_seen == [('CONTROL_REQUEST', Control.Request.OP_BIND_PENDING_STEP),
                                 ('ACK_OBSERVED', None),
                                 ('CONTROL_REQUEST', Control.Request.OP_INHIBIT),
                                 ('ACK_OBSERVED', None)]
    assert any(receipt.final_publish_sequence == sequence and receipt.transition_id == transition_id
               for receipt in published_receipts)
    assert admission_times[0] <= receipt_times[sequence]
    assert application_times[sequence] - receipt_times[sequence] >= max(10_000_000, delay * 10_000_000)
    assert not io.control.owned_calls
    if split_backend and scenario in ('mx_0_0_-10_-10', 'mx_90_0_-10_-10'):
        if scenario == 'mx_90_0_-10_-10':
            assert heartbeat_times
        assert result.issued_receipt_id == f'{publisher}:{sequence}'
        assert not pending_backend and not pending_final and not pending_native and not pending_rpc
        assert not cleanup_errors
    wrong_uuid = copy.deepcopy(books)
    next(row for row in wrong_uuid['policy_backend_applied']
         if row['facts']['publish_sequence'] == sequence)['facts']['transition_id'] = 'wrong-uuid'
    with pytest.raises(AssertionError):
        _check_fixture_books(wrong_uuid, run_id=run_id, invocation=invocation,
                             expected_receipt_key=result.issued_receipt_id)
    wrong_receipt = copy.deepcopy(books)
    wrong_receipt['b1_transition_committed'][0]['facts']['receipt_key'] = '55:999999'
    with pytest.raises(AssertionError):
        _check_fixture_books(wrong_receipt, run_id=run_id, invocation=invocation,
                             expected_receipt_key=result.issued_receipt_id)

    missing_application_book = copy.deepcopy(books)
    missing_application_book['policy_backend_applied'] = [
        row for row in missing_application_book['policy_backend_applied']
        if row['facts']['publish_sequence'] != sequence
    ]
    with pytest.raises((AssertionError, StopIteration)):
        _check_fixture_books(missing_application_book, run_id=run_id, invocation=invocation,
                             expected_receipt_key=result.issued_receipt_id)


def test_m1_matrix_outcomes():
    import collections
    assert len(MATRIX_OUTCOMES) == 270
    counts = collections.Counter(result.split(':', 1)[0] for _, result in MATRIX_OUTCOMES)
    assert counts['COMMIT'] > 0
    print('M1_MATRIX_TOTAL', dict(counts))
