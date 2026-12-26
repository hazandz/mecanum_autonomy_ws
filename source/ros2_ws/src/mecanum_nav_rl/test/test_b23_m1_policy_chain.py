"""M1: một lịch policy_step production với transport và đồng hồ giả.

Các record trong thư mục pytest là dữ liệu kiểm thử, không là evidence runtime.
"""
import asyncio
import copy
import importlib.util
import json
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


@pytest.mark.parametrize('scenario', ['normal', 'missing_application', 'wrong_ack_identity',
                                      'wrong_receipt_uuid', 'wrong_receipt_publisher',
                                      'wrong_receipt_lifecycle', 'wrong_receipt_source',
                                      'wrong_backend_session', 'wrong_final_sequence', 'reordered_policy_receipts',
                                      'ros_clock_frozen', 'steady_clock_frozen', 'ros_clock_rollback', 'admission_delay_one_tick', 'wrong_native_token', 'missing_policy_receipt', 'duplicate_policy_receipt', 'conflicting_policy_receipt',
                                      'wrong_source_sequence', 'queue_writer_full', 'queue_writer_error', 'queue_writer_0ms', 'queue_writer_5ms',
                                      'queue_writer_25ms', 'queue_writer_100ms', 'early_bind_normal', 'early_bind_cancel_late_ack', 'early_bind_zero_superseded', 'ack_delay_one_tick', 'application_delay_one_tick',
                                      'receipt_delay_one_tick', 'writer_5ms', 'writer_25ms', 'writer_100ms'])
def test_m1_real_policy_step_one_virtual_schedule(
        tmp_path, monkeypatch, scenario, bind_age_ns=None, bind_lock_delay_ns=0,
        bind_age_observations=None, case_route=None, after_policy=None, r1=None):
    """Producer giả chỉ vận chuyển fact; Safety, ingress, B1 và joins chạy thật."""
    ing = _load('m1_policy_ingress_fixture', 'test_local_training_ingress.py')
    safety = _load('m1_policy_safety_fixture', 'test_local_training_safety.py')
    runner = _load('m1_policy_worker_fixture', 'test_b23_runner.py')
    controls = _load('m1_policy_control_fixture', 'test_local_training_coordinator.py')
    native_gate = (_load('m1_native_gate_helper', 'b23_m1_native_gate_helper.py').NativeGate()
                   if scenario.startswith('native_gate_') else None)
    queue_case = scenario.removeprefix('native_gate_').removesuffix('_real_close')
    f = ing.source.__wrapped__()
    if scenario in ('native_gate_r09a_step', 'native_gate_r09a_multi'):
        original_gt = f.gt
        def settled_gt(*args, **kwargs):
            sample = original_gt(*args, **kwargs)
            sample.pose.pose.position.x = 0.0
            sample.twist.twist.linear.x = sample.twist.twist.linear.y = 0.0
            return sample
        f.gt = settled_gt
    s = safety.local_adapter.__wrapped__()
    run_id = 'B23_M1_FIXTURE' if (scenario.startswith('early_bind_') or scenario in ('native_gate_early', 'native_gate_cancel_late_ack', 'native_gate_zero_superseded', 'native_gate_direct_fence')) else 'M1-FIXTURE'
    if case_route is not None:
        assert case_route in ('R01a', 'R08', 'R09a')
        run_id = 'B23_M1_FIXTURE'
    invocation = 'fixture-1'
    worker_evidence = RunEvidence(tmp_path, 'worker', run_id=run_id, invocation_id=invocation)
    final_evidence = RunEvidence(tmp_path, 'final', run_id=run_id, invocation_id=invocation)
    writer_entered, writer_release = threading.Event(), threading.Event()
    writer_wait_start, writer_release_times, producer_during_wait = [], [], []
    decision_while_writer_blocked = []
    queue_writer = None
    holder_probe = None
    if queue_case in ('probe_on', 'probe_off'):
        from mecanum_nav_rl.runtime_simulation.b23_runner import BoundedQueueHolderProbe
        if queue_case == 'probe_on':
            holder_probe = BoundedQueueHolderProbe()
            holder_probe.open()
    if queue_case.startswith('queue_writer_') or queue_case in ('probe_on', 'probe_off'):
        class VirtualTimestampSink:
            def record(self, name, facts, *, collected_ns):
                facts = dict(facts)
                virtual_ns = facts.pop('_fixture_virtual_collected_ns')
                if name == 'POLICY_STEP_DEADLINE_ARMED' and queue_case.startswith('queue_writer_'):
                    if queue_case == 'queue_writer_error':
                        raise OSError('fixture writer failure')
                    writer_entered.set()
                    if not writer_release.wait(5):
                        raise TimeoutError('fixture writer release not signaled')
                worker_evidence.record(name, facts, collected_ns=virtual_ns)
            def close(self):
                worker_evidence.close()
        queue_writer = QueuedRunEvidence(VirtualTimestampSink(), capacity=4096, holder_probe=holder_probe)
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
            if name == 'POLICY_STEP_DEADLINE_ARMED' and queue_case.startswith('queue_writer_'):
                writer_wait_start.append(f.clock.steady)
                if queue_case == 'queue_writer_error':
                    queue_writer._queue.join()
                    queue_writer.raise_if_error()
                assert writer_entered.wait(5)
                if queue_case == 'queue_writer_full':
                    queue_writer._queue.maxsize = 1
                    queue_writer.record('M1_FIXTURE_QUEUE_FILL', {'_fixture_virtual_collected_ns': f.clock.steady})
                    queue_writer.record('M1_FIXTURE_QUEUE_OVERFLOW', {'_fixture_virtual_collected_ns': f.clock.steady})
                if queue_case == 'queue_writer_0ms':
                    writer_release_times.append(f.clock.steady)
                    writer_release.set()
    def final_emit(name, facts):
        final_evidence.record(name, facts, collected_ns=f.clock.steady)
    f.ingress.emit = worker_emit
    root = Path(__file__).resolve().parents[4]
    asset = json.loads((root/'artifacts/simulation/roadmap_b_b2/asset_manifest.json').read_text())
    artifact = ScenarioArtifactLoader(expected_gazebo_world_name=asset['world_id'],
        expected_world_file_sha256=asset['world_file_sha256']).load(
            (root / 'ros2_ws/src/mecanum_nav_rl/scenarios/local_training' /
         ('B2_GOAL_SETTLE_V1.json' if scenario in ('native_gate_r09a_step', 'native_gate_r09a_multi')
          else 'B2_SOAK_V1.json')).read_text())
    transform = NS(transform=NS(translation=NS(x=-.031765, y=0., z=.14),
                                rotation=NS(x=0., y=0., z=0., w=1.)))
    b1 = LocalTrainingB1Adapter(f.ingress, artifact, asset, scan_transform=lambda:transform,
                                emit=worker_emit)
    injected_noisy_skew = []
    if scenario == 'native_gate_noisy_stamp_skew':
        from dataclasses import replace
        original_noise_accept = f.ingress.noise_port.accept_ground_truth
        def skew_noise(sample):
            result = original_noise_accept(sample)
            if b1.lifecycle.snapshot.step_in_progress and not injected_noisy_skew:
                injected_noisy_skew.append((sample.stamp_ns, result.snapshot.timestamp_ns + 1))
                result = replace(result, snapshot=replace(
                    result.snapshot, timestamp_ns=result.snapshot.timestamp_ns + 1))
            return result
        f.ingress.noise_port.accept_ground_truth = skew_noise
    if r1:
        assert case_route == 'R01a' and scenario == 'native_gate_early'
        f.ingress._r01a_reset_pair_window_enabled = True
        f.ingress.inhibit(zero_only=True)
    b1.begin_reset()
    anchor_one = f.receipt(1)
    f.ingress.on_receipt(anchor_one)
    if native_gate:
        assert native_gate.enqueue(anchor_one, f.clock.steady)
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
    if not r1:
        f.ingress.on_backend(f.backend(iteration=2, sequence=2))
    anchor_two = f.receipt(2)
    f.ingress.on_receipt(anchor_two)
    if native_gate:
        assert native_gate.enqueue(anchor_two, f.clock.steady)
        assert native_gate.consume(f.clock.ros, f.clock.steady) == (3, 2)
    if r1:
        r1.application(f, ing, 2, 2)
        selected = b1.preview_observation0_selection(reset_cutoff)
    else:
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
    if scenario == 'ros_clock_rollback':
        io.last_clock_ns = f.clock.ros
        io._r07b_rollback_observed = None
        io._r07b_rollback_pending_before_ns = None
    io.deadline_ns = f.clock.steady + (5_000_000_000 if scenario == 'native_gate_r09a_multi'
                                      else 2_000_000_000)
    native_path = tmp_path/'native-events.jsonl'
    native_path.touch()
    io.descriptor = {'run_root':str(tmp_path), 'run_id':run_id, 'invocation_id':invocation,
        'session_id':'b23-test', 'config_hash':'a'*64, 'backend_instance_id':22,
        'coordinator_ingress_instance_id':11, 'server_leader_pid':999,
        'native_events_path':str(native_path)}
    if (scenario.startswith('early_bind_') or scenario in ('native_gate_early', 'native_gate_cancel_late_ack', 'native_gate_zero_superseded', 'native_gate_direct_fence')):
        packet_path = tmp_path/'fixture-packet.json'
        packet_path.write_text(json.dumps({'run_id': run_id, 'case': 'R01a'}))
        io.descriptor['packet_path'] = str(packet_path)
    if case_route is not None:
        packet_path = tmp_path / 'fixture-packet.json'
        packet_path.write_text(json.dumps({'run_id': run_id, 'case': case_route}))
        io.descriptor['packet_path'] = str(packet_path)
    io.document = {'training':{'local_training':{'max_vx_mps':.25,
        'max_vy_mps':.2, 'max_wz_radps':.8}}}
    io.policy_source_id, io.safe_stop_source_id = 33, 44
    io._final_events_offset, io._final_events_partial = 0, b''
    io._final_policy_deferral_events, io._final_policy_publication_events = [], []
    io._native_offset, io._native_partial, io._native_input_watermark = 0, b'', 0
    io._accepted_policy_event_keys = set()
    io._r01a_smoke = scenario not in ('native_gate_r08_step', 'native_gate_r09a_step', 'native_gate_r09a_multi')
    if case_route is not None:
        io._r01a_smoke = case_route == 'R01a'
        io.ingress._r01a_reset_pair_window_enabled = io._r01a_smoke
    io._event_sink, io._emit_lock, io.events = worker_emit, threading.RLock(), []
    io.emit = io._emit
    io.final = FinalPublicationView(55)
    io.final.ingress = f.ingress
    pending_receipts, published_receipts, request_times = [], [], []
    dropped_native_receipts = []
    deferred_delivery = []
    injected_physics_gap = []
    injected_unhealthy_contact = []
    injected_contact_pulse = []
    dropped_scans = []
    next_scan = [(f.clock.ros // 100_000_000 + 1) * 100_000_000]
    next_lifecycle = [f.clock.ros + 200_000_000]
    admission_times, receipt_times, application_times = [], {}, {}
    delayed_receive_times = {}
    fake_binding = {'token':None, 'bind_started_ns':None, 'transition_id':None, 'admitted':False}
    delayed_native_policy = []
    native_policy_delay_times = []
    fake_native_rejections = []
    deferred_native_inputs, native_admission_delays = [], []
    reordered_receipts, reordered_pairs = [], []
    def native_row(kind, fields):
        row = {'kind':kind, 'fields':fields, 'run_id':run_id,
               'invocation_id':invocation, 'server_leader_pid':999}
        with native_path.open('a') as stream:
            stream.write(json.dumps(row)+'\n')
    def safety_input(msg):
        assert msg.session_id == 'b23-test' and msg.config_hash == 'a'*64
        assert msg.ingress_instance_id == 11
        native_accept = True
        if msg.admission_state == msg.ADMISSION_POLICY_OPEN:
            assert fake_binding['token'] is not None
            assert bytes(msg.admission_token) == fake_binding['token']
            native_token = bytes([8] * 16) if scenario in ('wrong_native_token', 'native_gate_bad_token') else bytes(msg.admission_token)
            source_ros = msg.header.stamp.sec * 1_000_000_000 + msg.header.stamp.nanosec
            if scenario == 'native_gate_admission_delay_one_tick':
                deferred_native_inputs.append((f.clock.steady + 10_000_000, copy.deepcopy(msg), f.clock.steady))
                native_accept = False
            else:
                native_accept = (bool(native_gate.admit(native_token, source_ros, f.clock.steady))
                                 if native_gate else native_token == fake_binding['token'])
                if native_accept and scenario == 'admission_delay_one_tick':
                    deferred_native_inputs.append((f.clock.steady + 10_000_000, copy.deepcopy(msg), f.clock.steady))
                    native_accept = False
                elif native_accept:
                    fake_binding['admitted'] = True
                    admission_times.append(f.clock.steady)
                else:
                    fake_native_rejections.append(('admission_token_mismatch', msg.sample_sequence))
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
        if native_gate:
            gate_receipt = copy.deepcopy(receipt)
            if receipt.source == receipt.SOURCE_POLICY:
                if scenario == 'native_gate_wrong_source_sequence':
                    gate_receipt.sequence += 1
                elif scenario == 'native_gate_wrong_lifecycle':
                    gate_receipt.reset_epoch += 1
                elif scenario == 'native_gate_wrong_publisher':
                    gate_receipt.final_publisher_instance_id += 1
                elif scenario == 'native_gate_wrong_transition':
                    gate_receipt.transition_id = 'incorrect-transition'
                elif scenario == 'native_gate_wrong_source_instance':
                    gate_receipt.source_instance_id += 1
            gate_session = ('wrong-session' if scenario == 'native_gate_wrong_session'
                            and receipt.source == receipt.SOURCE_POLICY else 'b23-test')
            gate_config = ('b' * 64 if scenario == 'native_gate_wrong_config'
                           and receipt.source == receipt.SOURCE_POLICY else 'a' * 64)
            if (scenario == 'native_gate_policy_native_delay_one_tick'
                    and receipt.source == receipt.SOURCE_POLICY and not native_policy_delay_times):
                delayed_native_policy.append((gate_receipt, f.clock.steady))
                native_policy_delay_times.append((receipt.final_publish_sequence, f.clock.steady))
            elif (scenario == 'native_gate_lost_receipt' and receipt.source == receipt.SOURCE_POLICY
                    and not dropped_native_receipts):
                dropped_native_receipts.append(receipt.final_publish_sequence)
            else:
                assert native_gate.enqueue(gate_receipt, f.clock.steady,
                                           session=gate_session, config=gate_config), native_gate.reason()
            if (scenario in ('native_gate_duplicate', 'native_gate_conflict') and receipt.source == receipt.SOURCE_POLICY
                    and not any(row[0] == 'duplicate_injected' for row in native_gate.trace)):
                duplicate = copy.deepcopy(receipt)
                if scenario == 'native_gate_conflict':
                    duplicate.final_command.linear.x += 0.001
                assert native_gate.enqueue(duplicate, f.clock.steady)
                native_gate.trace.append(('duplicate_injected', f.clock.steady,
                                          receipt.final_publish_sequence))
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
            elif scenario == 'wrong_final_sequence':
                delivered.final_publish_sequence = 1
            elif scenario == 'reordered_policy_receipts':
                if not reordered_receipts:
                    reordered_receipts.append(delivered)
                    return
                earlier = reordered_receipts.pop()
                reordered_pairs.append((earlier.final_publish_sequence, delivered.final_publish_sequence))
                f.ingress.on_receipt(delivered, received_ns=f.clock.steady)
                f.ingress.on_receipt(earlier, received_ns=f.clock.steady)
        if scenario in ('receipt_delay_one_tick', 'native_gate_receipt_delay_one_tick') and receipt.source == receipt.SOURCE_POLICY:
            deferred_delivery.append(delivered)
        elif scenario == 'missing_policy_receipt' and receipt.source == receipt.SOURCE_POLICY:
            pending_receipts.append((copy.deepcopy(receipt), f.clock.steady))
        else:
            f.ingress.on_receipt(delivered, received_ns=f.clock.steady)
            if receipt.source == receipt.SOURCE_POLICY and scenario in ('duplicate_policy_receipt', 'conflicting_policy_receipt'):
                duplicate = copy.deepcopy(delivered)
                if scenario == 'conflicting_policy_receipt':
                    duplicate.transition_id = 'conflicting-transition'
                f.ingress.on_receipt(duplicate, received_ns=f.clock.steady)
            if not native_gate:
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
    s.node._accepted_pub.publish = lambda msg: final_module.FinalTwistPublisherNode._on_accepted(final_node, msg)
    fake_writer_acks = []
    if scenario == 'native_gate_r09a_multi':
        def fake_writer_ack(timeout):
            fake_writer_acks.append(f.clock.steady)
            return True
        s.node._accepted_pub.wait_for_all_acked = fake_writer_ack
    adapter.emit = io.emit
    def respond(req, _count):
        assert req.schema_version == req.SCHEMA_VERSION
        assert req.session_id == 'b23-test' and req.config_hash == 'a'*64
        assert req.expected_backend_instance_id == 22 and req.coordinator_ingress_instance_id == 11
        if r1 and req.operation == req.OP_CONFIRM_OBSERVATION0:
            return r1.reply(req, f, b1, ing)
        assert req.operation in (req.OP_BIND_PENDING_STEP, req.OP_INHIBIT)
        if req.operation == req.OP_BIND_PENDING_STEP:
            assert req.pending_step_index == req.pending_source_sequence
            assert scenario == 'native_gate_r09a_multi' or req.pending_step_index == 1
            assert req.pending_transition_id == b1.lifecycle.snapshot.active_transition_identity.transition_id
            request_times.append(f.clock.steady)
            fake_binding['bind_started_ns'] = f.clock.steady
            fake_binding['transition_id'] = req.pending_transition_id
        ack_delay = 20_000_000 if (scenario == 'ack_delay_one_tick' and req.operation == req.OP_BIND_PENDING_STEP) else 10_000_000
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
                barrier_ns = req.action_barrier_stamp.sec * 1_000_000_000 + req.action_barrier_stamp.nanosec
                assert native_gate.bind(req.pending_step_index, req.pending_transition_id,
                                        barrier_ns, f.clock.ros, f.clock.steady)
            out.pending_admission_token = [7]*16
            fake_binding['token'] = bytes(out.pending_admission_token)
        else:
            if native_gate:
                native_gate.inhibit(f.clock.steady)
                if scenario == 'native_gate_wrong_source_sequence':
                    assert not native_gate.enqueue(published_receipts[-1], f.clock.steady)
                    assert native_gate.reason() == 'policy_issuance_binding_mismatch'
                if scenario == 'native_gate_bad_token':
                    assert native_gate.reason() == 'policy_admission_wait_expired'
                    assert not native_gate.admit(bytes([7] * 16), f.clock.ros, f.clock.steady)
                    assert native_gate.consume(f.clock.ros, f.clock.steady)[0] == 6
                    assert native_gate.reason() == 'policy_admission_wait_expired'
            fake_binding['token'] = None
            fake_binding['admitted'] = False
            inhibit_times.append(f.clock.steady)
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
    client = DeferredClient(respond) if scenario in ('early_bind_cancel_late_ack', 'native_gate_cancel_late_ack') else controls.Client(respond)
    outer_task = []
    io.control = BackendControlSession(LocalTrainingBackendControlPort(client),
        BackendSessionIdentity('b23-test','a'*64,'b'*64,11,22),
        emit=lambda name, facts: worker_emit(
            'RESET1_' + name if r1 and not r1.first_done else name, facts),
        now_ns=io.now, pause=lambda seconds:pause(seconds))
    io.policy_publisher = NS(publish=adapter.on_command)
    async def pause(seconds):
        if scenario in ('early_bind_cancel_late_ack', 'native_gate_cancel_late_ack') and late_futures and not outer_task[0].cancelled():
            outer_task[0].cancel()
            await asyncio.sleep(0)
        step_ns = max(10_000_000, round(seconds*1e9))
        if scenario == 'ros_clock_frozen':
            f.clock.steady += step_ns
        elif scenario == 'steady_clock_frozen':
            f.clock.ros += step_ns
        elif scenario == 'ros_clock_rollback':
            f.clock.ros -= step_ns
            f.clock.steady += step_ns
        else:
            f.advance(step_ns)
        s.clock.ros, s.clock.steady = f.clock.ros, f.clock.steady
        if scenario in ('ros_clock_frozen', 'steady_clock_frozen', 'ros_clock_rollback'):
            await asyncio.sleep(0)
            return
        if writer_wait_start and not writer_release.is_set() and queue_case not in ('queue_writer_full', 'queue_writer_error'):
            delay_ms = int(queue_case.removeprefix('queue_writer_').removesuffix('ms'))
            if f.clock.steady - writer_wait_start[0] >= delay_ms * 1_000_000:
                writer_release_times.append(f.clock.steady)
                writer_release.set()
        due_inputs = [(msg, enqueued) for due, msg, enqueued in deferred_native_inputs if due <= f.clock.steady]
        deferred_native_inputs[:] = [(due, msg, enqueued) for due, msg, enqueued in deferred_native_inputs if due > f.clock.steady]
        for msg, enqueued in due_inputs:
            native_admission_delays.append(f.clock.steady - enqueued)
            if fake_binding['token'] is not None and bytes(msg.admission_token) == fake_binding['token']:
                if native_gate:
                    source_ros = msg.header.stamp.sec * 1_000_000_000 + msg.header.stamp.nanosec
                    assert native_gate.admit(bytes(msg.admission_token), source_ros, f.clock.steady)
                fake_binding['admitted'] = True
                admission_times.append(f.clock.steady)
                native_row('B23_SAFETY_INPUT_OBSERVED', {'session':'b23-test',
                    'backend':'22','ingress':'11','sample':str(msg.sample_sequence)})
        life = copy.deepcopy(f.life)
        life.header.stamp = ing.stamp(f.clock.ros)
        adapter.on_lifecycle(life)
        if scenario == 'native_gate_r09a_multi' and f.clock.ros >= next_lifecycle[0]:
            next_lifecycle[0] += 200_000_000
            f.ingress.bind_lifecycle(life)
            final_module.FinalTwistPublisherNode._on_lifecycle(final_node, life)
        if deferred_delivery:
            f.advance(1)
            s.clock.ros, s.clock.steady = f.clock.ros, f.clock.steady
            delayed_receipt = deferred_delivery.pop(0)
            f.ingress.on_receipt(delayed_receipt, received_ns=f.clock.steady)
            delayed_receive_times[delayed_receipt.final_publish_sequence] = f.clock.steady
            if not native_gate:
                pending_receipts.append((delayed_receipt, f.clock.steady))
            f.advance(1)
            s.clock.ros, s.clock.steady = f.clock.ros, f.clock.steady
        iteration = f.ingress._last_join_iteration + 1
        if (scenario == 'native_gate_physics_gap' and b1.lifecycle.snapshot.step_in_progress
                and not injected_physics_gap):
            iteration += 1
            injected_physics_gap.append(iteration)
        f.ingress.on_ground_truth(f.gt())
        status = f.backend(iteration=iteration, sequence=iteration)
        if (scenario == 'native_gate_contact_unhealthy' and b1.lifecycle.snapshot.step_in_progress
                and not injected_unhealthy_contact):
            status.contact_source_healthy = False
            injected_unhealthy_contact.append((iteration, f.clock.steady, serialize_message(status)))
        if (scenario == 'native_gate_contact_pulse' and b1.lifecycle.snapshot.step_in_progress
                and not injected_contact_pulse):
            status.contact_active = True
            injected_contact_pulse.append((iteration, f.clock.steady))
        if native_gate:
            if delayed_native_policy:
                delayed, published_ns = delayed_native_policy.pop(0)
                assert f.clock.steady - published_ns == 10_000_000
                assert native_gate.enqueue(delayed, f.clock.steady), native_gate.reason()
            if native_gate.lib.m1_gate_watchdog(native_gate.ptr, f.clock.steady):
                raise RuntimeError('C++ ReceiptGate watchdog expired')
            disposition, native_key = native_gate.consume(f.clock.ros, f.clock.steady)
            if disposition == 6:
                raise RuntimeError('C++ ReceiptGate fault: ' + native_gate.reason())
            drop_policy_application = (scenario == 'native_gate_missing_application'
                                       and any(receipt.final_publish_sequence == native_key
                                               and receipt.source == receipt.SOURCE_POLICY
                                               for receipt in published_receipts))
            if disposition in (2, 3) and not drop_policy_application:
                status.applied_receipt_valid = True
                status.applied_final_publisher_instance_id = 55
                status.applied_final_publish_sequence = native_key
                status.applied_physics_iteration = iteration
                status.applied_sim_stamp = ing.stamp(f.clock.ros)
                application_times[native_key] = f.clock.steady
        else:
            if (pending_receipts and not (scenario == 'application_delay_one_tick'
                    and pending_receipts[0][0].source == pending_receipts[0][0].SOURCE_POLICY
                    and f.clock.steady - pending_receipts[0][1] < 20_000_000)):
                receipt, received_ns = pending_receipts.pop(0)
                if (receipt.source == receipt.SOURCE_SAFE_STOP
                        and fake_binding['bind_started_ns'] is not None
                        and received_ns > fake_binding['bind_started_ns']):
                    fake_binding['token'] = None
                    fake_binding['admitted'] = False
                if receipt.source == receipt.SOURCE_POLICY:
                    assert fake_binding['token'] is not None
                    assert receipt.transition_id == fake_binding['transition_id']
                    assert receipt.source_instance_id == 33 and receipt.sequence == 1
                can_apply = (receipt.source != receipt.SOURCE_POLICY or fake_binding['admitted'])
                if can_apply and not (scenario == 'missing_application' and receipt.source == receipt.SOURCE_POLICY):
                    status.applied_receipt_valid = True
                    status.applied_final_publisher_instance_id = receipt.final_publisher_instance_id
                    status.applied_final_publish_sequence = receipt.final_publish_sequence
                    status.applied_physics_iteration = iteration
                    status.applied_sim_stamp = ing.stamp(f.clock.ros)
                    application_times[receipt.final_publish_sequence] = f.clock.steady
                    if scenario == 'wrong_backend_session' and receipt.source == receipt.SOURCE_POLICY:
                        status.session_id = 'wrong-session'
        f.ingress.on_backend(status)
        adapter.on_backend(status)
        if f.clock.ros >= next_scan[0]:
            next_scan[0] += 100_000_000
            fresh_scan = copy.deepcopy(scan)
            fresh_scan.header.stamp = ing.stamp(f.clock.ros)
            if scenario == 'native_gate_missing_scan' and b1.lifecycle.snapshot.step_in_progress:
                dropped_scans.append(f.clock.ros)
            else:
                f.ingress.on_scan(fresh_scan)
                adapter.on_scan(fresh_scan)
        adapter.tick()
        await asyncio.sleep(0)
    io.pause = pause
    retries = []
    direct_fence = []
    if bind_age_ns is not None:
        original_align = io.align_policy_step_launch_window
        async def align_with_age(*args, **kwargs):
            callback = kwargs.get('after_native_ingress')
            if callback is None:
                return await original_align(*args, **kwargs)
            async def after_native_ingress(aligned):
                if direct_fence:
                    return await callback(aligned)
                receive_ns = int(aligned['native_ingress']['fields']['receive_ns'])
                target_ns = receive_ns + bind_age_ns
                assert target_ns >= f.clock.steady
                f.clock.steady = target_ns
                before = len(request_times)
                original_lock = adapter.lock
                class ClockAdvancingLock:
                    def __enter__(self):
                        original_lock.acquire()
                        f.clock.steady += bind_lock_delay_ns
                        return self
                    def __exit__(self, exc_type, exc_value, tb):
                        original_lock.release()
                if bind_lock_delay_ns:
                    adapter.lock = ClockAdvancingLock()
                try:
                    result = await callback(aligned)
                finally:
                    adapter.lock = original_lock
                retried = result.get('retry_alignment', False)
                binds = len(request_times) - before
                direct_fence.append((receive_ns, target_ns, binds, retried))
                if bind_age_observations is not None:
                    bind_age_observations.append(direct_fence[-1])
                assert retried is (bind_age_ns + bind_lock_delay_ns > 20_000_000)
                assert binds == (0 if retried else 1)
                if retried and bind_age_observations is None:
                    raise RuntimeError('M1 fixture stops after first stale boundary')
                return result
            kwargs['after_native_ingress'] = after_native_ingress
            return await original_align(*args, **kwargs)
        io.align_policy_step_launch_window = align_with_age
    if scenario == 'native_gate_direct_fence':
        original_align = io.align_policy_step_launch_window
        async def align_with_fence_observation(*args, **kwargs):
            if 'after_native_ingress' not in kwargs:
                return await original_align(*args, **kwargs)
            callback = kwargs['after_native_ingress']
            async def after_native_ingress(aligned):
                assert aligned['receipt'] is None and aligned['native_direct_output']
                expected = (aligned['final_publish_sequence'], aligned['source_sequence'],
                            aligned['publish_stamp_ns'])
                before_requests = len(request_times)
                before_bind = sum(row[0] == 'bind' and row[3] for row in native_gate.trace)
                witness = await callback(aligned)
                assert len(request_times) == before_requests + 1
                assert sum(row[0] == 'bind' and row[3] for row in native_gate.trace) == before_bind + 1
                assert aligned['native_receive_ns'] <= request_times[-1]
                selected = witness['selected_receipt']
                actual = (selected.final_publish_sequence, selected.source_sequence,
                          selected.publish_stamp_ns)
                assert aligned['receipt'] is selected
                direct_fence.append((expected, actual))
                return witness
            kwargs['after_native_ingress'] = after_native_ingress
            return await original_align(*args, **kwargs)
        io.align_policy_step_launch_window = align_with_fence_observation
    if scenario in ('early_bind_zero_superseded', 'native_gate_zero_superseded'):
        original_align = io.align_policy_step_launch_window
        async def align_with_one_intervening_tick(*args, **kwargs):
            callback = kwargs['after_native_ingress']
            async def after_native_ingress(aligned):
                if not retries:
                    if scenario == 'native_gate_zero_superseded':
                        assert aligned['receipt'] is None and aligned['native_direct_output']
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
    clock_at_policy_start, clock_at_failure = [], []
    r09_transitions = []
    async def exercise():
        outer_task.append(asyncio.current_task())
        primary_error = None
        clock_at_policy_start.append((f.clock.ros, f.clock.steady))
        try:
            if scenario == 'native_gate_r09a_multi':
                from mecanum_nav_rl.runtime_simulation.b23_runner import verify_r09a_goal_settle
                for _ in range(30):
                    transition = await io.policy_step(b1, (0., 0., 0.))
                    r09_transitions.append(transition)
                    assert transition.command_history == (0.0, 0.0, 0.0)
                    if transition.termination.terminated:
                        assert verify_r09a_goal_settle(transition)['goal_settled']
                        return transition
                    assert not transition.termination.truncated
                raise TimeoutError('R09 fixture did not settle after 30 steps')
            if r1:
                await r1.confirm(io, f, b1, reset_cutoff, 1)
            transition = await io.policy_step(b1, (.4, 0., 0.) if r1 else (0., 0., 0.) if scenario == 'native_gate_r09a_step'
                                        else (0., .4, 0.))
            if r1:
                r1.safety_clock = s.clock
                await r1.second(io, adapter, f, b1, native_gate, transition,
                                published_receipts, last_safe_source_sequence[0], scan, ing)
            if after_policy:
                after_policy(adapter, f, b1, native_gate, transition, published_receipts,
                             last_safe_source_sequence[0], scan, ing)
            return transition
        except BaseException as error:
            primary_error = error
            clock_at_failure.append((f.clock.ros, f.clock.steady))
            raise
        finally:
            if queue_writer is not None:
                decision_while_writer_blocked.append(not writer_release.is_set())
            try:
                adapter.set_policy_hold(True)
                f.ingress.inhibit()
                if b1.lifecycle.snapshot.step_in_progress:
                    b1.lifecycle.abort_step('M1 fixture cleanup')
                await io.control.inhibit(deadline_ns=io.now()+1_000_000_000)
                if scenario in ('admission_delay_one_tick', 'native_gate_admission_delay_one_tick'):
                    for due, msg, _enqueued in deferred_native_inputs:
                        assert due <= f.clock.steady
                        assert fake_binding['token'] is None
                        if native_gate:
                            source_ros = msg.header.stamp.sec * 1_000_000_000 + msg.header.stamp.nanosec
                            assert not native_gate.admit(bytes(msg.admission_token), source_ros, f.clock.steady)
                        fake_native_rejections.append(('late_after_inhibit', msg.sample_sequence))
                    deferred_native_inputs.clear()
                for future in late_futures:
                    future.complete()
                io.control.cancel_pending_calls()
            except BaseException as cleanup_error:
                cleanup_errors.append(cleanup_error)
                if primary_error is None:
                    raise
    try:
        if scenario in ('early_bind_cancel_late_ack', 'native_gate_cancel_late_ack'):
            with pytest.raises(asyncio.CancelledError):
                asyncio.run(exercise())
        elif scenario in ('native_gate_admission_delay_one_tick', 'native_gate_probe_on', 'native_gate_probe_off', 'native_gate_queue_writer_0ms', 'native_gate_queue_writer_5ms',
                              'native_gate_queue_writer_25ms', 'native_gate_queue_writer_100ms',
                              'native_gate_r09a_multi', 'native_gate_r09a_step', 'native_gate_r08_step', 'native_gate_duplicate', 'native_gate_r02_ledger_lookup', 'native_gate_direct_fence', 'native_gate_policy_native_delay_one_tick', 'native_gate_normal', 'native_gate_early', 'normal', 'admission_delay_one_tick', 'duplicate_policy_receipt', 'writer_100ms', 'early_bind_normal', 'ack_delay_one_tick', 'application_delay_one_tick', 'queue_writer_0ms', 'queue_writer_5ms', 'queue_writer_25ms', 'queue_writer_100ms'):
            result = asyncio.run(exercise())
        else:
            with pytest.raises((RuntimeError, TimeoutError, ValueError)) as raised:
                asyncio.run(exercise())
            print('fixture failure', scenario, type(raised.value).__name__, str(raised.value))
            if scenario == 'native_gate_noisy_stamp_skew':
                assert type(raised.value) is ValueError
                assert str(raised.value) == 'future timestamps are invalid'
            elif scenario == 'native_gate_missing_scan':
                assert type(raised.value) is TimeoutError
                assert str(raised.value) == 'POLICY step missing facts before deadline: None'
            elif scenario in ('native_gate_contact_unhealthy', 'native_gate_contact_pulse'):
                assert type(raised.value) is TimeoutError
                assert str(raised.value) == 'exact POLICY receipt or pinned publisher cutoff evidence: deadline expired'
            elif scenario == 'native_gate_physics_gap':
                assert str(raised.value) == 'physics iteration missing or gap at exact oracle/status join'
            elif scenario == 'native_gate_lost_receipt':
                assert str(raised.value) == 'C++ ReceiptGate fault: final_publication_sequence_gap'
            elif scenario in ('native_gate_wrong_session', 'native_gate_wrong_lifecycle',
                            'native_gate_wrong_publisher', 'native_gate_wrong_config',
                            'native_gate_wrong_transition', 'native_gate_wrong_source_instance'):
                reasons = {'native_gate_wrong_session': 'session_or_config_mismatch',
                           'native_gate_wrong_lifecycle': 'lifecycle_mismatch',
                           'native_gate_wrong_publisher': 'final_publisher_instance_mismatch',
                           'native_gate_wrong_config': 'session_or_config_mismatch',
                           'native_gate_wrong_transition': 'policy_issuance_binding_mismatch',
                           'native_gate_wrong_source_instance': 'policy_issuance_binding_mismatch'}
                assert str(raised.value) == 'C++ ReceiptGate fault: ' + reasons[scenario]
            elif scenario == 'native_gate_wrong_source_sequence':
                assert str(raised.value) == 'C++ ReceiptGate fault: policy_issuance_binding_mismatch'
            elif scenario == 'native_gate_conflict':
                assert str(raised.value) == 'C++ ReceiptGate fault: publication_key_content_conflict'
            elif scenario == 'native_gate_missing_application':
                assert isinstance(raised.value, TimeoutError)
                assert 'POLICY step missing facts before deadline' in str(raised.value)
            elif scenario == 'native_gate_bad_token':
                assert str(raised.value) == 'C++ ReceiptGate fault: policy_admission_wait_expired'
            elif queue_case == 'queue_writer_full':
                assert 'capacity exceeded' in str(raised.value)
            elif queue_case == 'queue_writer_error':
                assert 'queued worker evidence writer failed' in str(raised.value)
                assert isinstance(raised.value.__cause__, OSError)
            elif scenario in ('writer_5ms', 'writer_25ms', 'receipt_delay_one_tick', 'native_gate_receipt_delay_one_tick', 'early_bind_zero_superseded', 'native_gate_zero_superseded'):
                assert isinstance(raised.value, TimeoutError)
                assert 'POLICY step missing facts before deadline' in str(raised.value)
            elif scenario == 'ros_clock_frozen':
                assert isinstance(raised.value, TimeoutError)
                assert str(raised.value) == 'fresh inhibited safety-input native drain: deadline expired'
                assert clock_at_failure[0][0] == clock_at_policy_start[0][0]
                assert clock_at_failure[0][1] > clock_at_policy_start[0][1]
            elif scenario == 'ros_clock_rollback':
                assert type(raised.value) is RuntimeError
                assert str(raised.value) == 'ROS clock rolled backward'
                assert clock_at_failure[0][0] < clock_at_policy_start[0][0]
                assert clock_at_failure[0][1] > clock_at_policy_start[0][1]
            elif scenario == 'steady_clock_frozen':
                assert type(raised.value) is RuntimeError
                assert str(raised.value) == 'worker pause did not advance monotonic clock'
                assert clock_at_failure[0][0] > clock_at_policy_start[0][0]
                assert clock_at_failure[0][1] == clock_at_policy_start[0][1]
            elif scenario == 'wrong_native_token':
                assert isinstance(raised.value, TimeoutError)
                assert fake_native_rejections
            elif scenario == 'missing_policy_receipt':
                assert isinstance(raised.value, TimeoutError)
                assert 'receipt' in str(raised.value).lower()
            elif scenario == 'missing_application':
                assert isinstance(raised.value, TimeoutError)
                assert 'POLICY step missing facts before deadline' in str(raised.value)
            elif scenario == 'wrong_ack_identity':
                assert 'backend ACK identity/schema mismatch' in str(raised.value)
            elif scenario in ('wrong_receipt_uuid', 'wrong_source_sequence'):
                assert 'receipt B1 transition identity' in str(raised.value)
            elif scenario in ('conflicting_policy_receipt', 'wrong_final_sequence'):
                assert 'receipt same publication key changed bytes' in str(raised.value)
            elif scenario == 'reordered_policy_receipts':
                assert 'receipt publication source/order/context mismatch' in str(raised.value)
                assert len(reordered_pairs) == 1 and reordered_pairs[0][0] < reordered_pairs[0][1]
            elif scenario == 'wrong_backend_session':
                assert 'backend source identity/schema mismatch' in str(raised.value)
            elif scenario == 'wrong_receipt_source':
                assert 'receipt source identity/twist invalid' in str(raised.value)
            else:
                assert 'receipt publication source/order/context mismatch' in str(raised.value)
    finally:
        if queue_case in ('queue_writer_full', 'queue_writer_error'):
            io.subscriptions, io.executor, io.pump_task, io.calls = [], None, None, []
            io._r07b_cleanup_control = None
            io._stop_worker_executor_thread = lambda **kwargs: True
            if scenario.endswith('_real_close'):
                io.safety_executor = None
                io.safety_thread = None
                io.nodes = []
                io.context = NS(ok=lambda: True, shutdown=lambda: context_closed.append(True))
                io._close_oracle_catchup_wake = lambda: None
            else:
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
        if queue_writer is not None and writer_wait_start and not writer_release.is_set() and queue_case not in ('queue_writer_full', 'queue_writer_error'):
            delay_ms = int(queue_case.removeprefix('queue_writer_').removesuffix('ms'))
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
                if queue_case not in ('queue_writer_full', 'queue_writer_error'):
                    raise
        final_evidence.close()
        if holder_probe is not None:
            holder_probe.close()
            report = holder_probe.report()
            assert report['records'] and report['dropped'] == 0 and report['metadata_errors'] == 0
            (tmp_path / 'holder-probe.json').write_text(json.dumps(report, indent=2))
        if native_gate:
            if queue_case in ('queue_writer_full', 'queue_writer_error'):
                native_gate.trace.append(('cleanup_gate_state',
                    native_gate.lib.m1_gate_faulted(native_gate.ptr),
                    native_gate.lib.m1_gate_empty(native_gate.ptr),
                    native_gate.lib.m1_gate_pending(native_gate.ptr)))
            (tmp_path/'native-gate-trace.json').write_text(json.dumps(native_gate.trace, indent=2))
            native_gate.close()
    if queue_case in ('queue_writer_full', 'queue_writer_error'):
        if native_gate:
            assert any(row[0] == 'cleanup_gate_state' and row[1:] == (1, 1, 0)
                       for row in native_gate.trace)
        assert close_errors and stop_errors and context_closed == [True]
        assert 'queued worker evidence writer failed' in str(stop_errors[0])
        assert len(stop_records) == 1
        assert not cleanup_errors
        assert stop_records[0]['errors'] == list(io.cleanup_errors)
        assert [error.split(':', 2)[:2] for error in io.cleanup_errors] == [
            ['control_evidence', f'{event}[{number}]'] for number in (1, 2)
            for event in ('CONTROL_REQUEST', 'CONTROL_RESPONSE', 'ACK_OBSERVED')]
        assert all('queued worker evidence writer failed' in error for error in io.cleanup_errors)
        cause = 'capacity exceeded' if queue_case == 'queue_writer_full' else 'fixture writer failure'
        assert all(cause in error for error in io.cleanup_errors)
        assert stop_records[0]['inhibit'] == dict(state='APPLIED', submits=1,
            request_sequence=2, revision=2, observed_ns=inhibit_times[-1])
        assert f.ingress.pending_ack is None
        assert f.ingress.admission_state == LocalTrainingSafetyInput.ADMISSION_INHIBITED
        assert not (tmp_path/'b1_transition_committed.jsonl').exists()
        submitted_ops = [deserialize_message(raw, Control.Request).operation for raw in client.raw]
        # Hai lần gọi riêng có sẵn trong fixture: finally của bước và io.stop().
        assert submitted_ops == [Control.Request.OP_INHIBIT] * 2
        requests = [deserialize_message(raw, Control.Request) for raw in client.raw]
        assert [(req.request_sequence, req.expected_binding_revision)
                for req in requests] == [(1, 0), (2, 1)]
        assert len(inhibit_times) == 2 and fake_binding['token'] is None
        assert not fake_binding['admitted'] and not f.ingress.admission_publication_enabled
        assert io.control.revision == 2
        print('OP_INHIBIT', scenario, [req.request_sequence for req in requests], inhibit_times)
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
    if bind_age_ns is not None:
        receive_ns, target_ns, binds, retried = direct_fence[0]
        assert target_ns - receive_ns == bind_age_ns
        assert retried is (bind_age_ns + bind_lock_delay_ns > 20_000_000)
        assert binds == (0 if retried else 1)
    if scenario in ('early_bind_zero_superseded', 'native_gate_zero_superseded'):
        assert len(retries) == 1 and request_times
    if scenario in ('early_bind_cancel_late_ack', 'native_gate_cancel_late_ack'):
        assert len(late_futures) == 1 and late_futures[0].ready
        assert len(late_futures[0].callbacks) == 1
        assert request_times[0] < inhibit_times[0] <= late_completion_times[0]
        assert late_completion_times[0] - request_times[0] < 100_000_000
        assert f.ingress.pending_ack is None
        assert f.ingress.admission_state == LocalTrainingSafetyInput.ADMISSION_INHIBITED
        assert not any(receipt.source == receipt.SOURCE_POLICY for receipt in published_receipts)
        assert not (tmp_path/'policy_adapter_issued.jsonl').exists()
    if scenario == 'native_gate_zero_superseded':
        assert len(retries) == 1 and request_times
        assert any(row[0] == 'bind' and row[3] for row in native_gate.trace)
    if scenario == 'native_gate_cancel_late_ack':
        assert any(row[0] == 'bind' and row[3] for row in native_gate.trace)
        assert any(row[0] == 'inhibit' and row[2:] == (1, 1, 1) for row in native_gate.trace)
        assert not any(row[0] == 'admit' and row[4] for row in native_gate.trace)
    if scenario == 'native_gate_noisy_stamp_skew':
        assert len(injected_noisy_skew) == 1
        assert injected_noisy_skew[0][1] == injected_noisy_skew[0][0] + 1
        assert any(row[0] == 'bind' and row[3] for row in native_gate.trace)
        assert any(row[0] == 'inhibit' and row[2:] == (1, 1, 1) for row in native_gate.trace)
    if scenario == 'native_gate_missing_scan':
        assert dropped_scans and not any(stamp in f.ingress.scans for stamp in dropped_scans)
        policy_keys = {row[2] for row in native_gate.trace
                       if row[0] == 'enqueue' and row[3] == 1 and row[5]}
        assert any(row[0] == 'consume' and row[2] == 3 and row[3] in policy_keys
                   for row in native_gate.trace)
    if scenario == 'native_gate_contact_pulse':
        assert len(injected_contact_pulse) == 1
        iteration, _injected_ns = injected_contact_pulse[0]
        events = [json.loads(line) for line in (tmp_path / 'worker-events.jsonl').read_text().splitlines()]
        assert any(row['event'] == 'PHYSICS_PAIR' and row['facts']['iteration'] == iteration
                   and row['facts']['contact_active'] for row in events)
    if scenario == 'native_gate_contact_unhealthy':
        assert len(injected_unhealthy_contact) == 1
        iteration, injected_ns, raw_status = injected_unhealthy_contact[0]
        assert not deserialize_message(raw_status, SimulationContactState).contact_source_healthy
        events = [json.loads(line) for line in (tmp_path / 'worker-events.jsonl').read_text().splitlines()]
        assert any(row['event'] == 'PHYSICS_PAIR' and row['facts']['iteration'] == iteration for row in events)
        assert any(row['event'] == 'SAFETY_REJECTED' and row['collected_ns'] >= injected_ns
                   and 'BACKEND_CONTACT_UNHEALTHY' in row['facts']['reasons'] for row in events)
    if scenario == 'native_gate_physics_gap':
        assert len(injected_physics_gap) == 1
        assert f.ingress.fault == 'physics iteration missing or gap at exact oracle/status join'
        assert any(row[0] == 'bind' and row[3] for row in native_gate.trace)
        assert any(row[0] == 'inhibit' and row[2:] == (1, 1, 1) for row in native_gate.trace)
    if scenario == 'native_gate_lost_receipt':
        assert len(dropped_native_receipts) == 1
        lost = dropped_native_receipts[0]
        assert lost in receipt_times
        assert not any(row[0] == 'enqueue' and row[2] == lost for row in native_gate.trace)
        assert any(row[0] == 'enqueue' and row[2] > lost for row in native_gate.trace)
        assert any(row[0] == 'consume' and row[2] == 6 for row in native_gate.trace)
    if scenario in ('native_gate_wrong_session', 'native_gate_wrong_lifecycle',
                    'native_gate_wrong_publisher', 'native_gate_wrong_config',
                    'native_gate_wrong_transition', 'native_gate_wrong_source_instance'):
        assert any(row[0] == 'consume' and row[2] == 6 for row in native_gate.trace)
    if scenario == 'native_gate_wrong_source_sequence':
        assert any(row[0] == 'enqueue' and row[3] == 1 and row[4] == 2 for row in native_gate.trace)
        inhibit_index = next(i for i, row in enumerate(native_gate.trace) if row[0] == 'inhibit')
        assert any(row[0] == 'enqueue' and row[5] == 0
                   for row in native_gate.trace[inhibit_index + 1:])
        assert any(row[0] == 'consume' and row[2] == 6 for row in native_gate.trace)
    if scenario == 'native_gate_conflict':
        assert any(row[0] == 'consume' and row[2] == 6 for row in native_gate.trace)
    if scenario == 'native_gate_missing_application':
        policy_keys = {row[2] for row in native_gate.trace
                       if row[0] == 'enqueue' and row[3] == 1 and row[5]}
        assert any(row[0] == 'consume' and row[2] == 3 and row[3] in policy_keys
                   for row in native_gate.trace)
        assert not any(key in application_times for key in policy_keys)
    if scenario == 'native_gate_bad_token':
        assert any(row[0] == 'admit' and row[3] == '08' * 16 and row[4] == 0
                   for row in native_gate.trace)
        assert any(row[0] == 'inhibit' and row[2:] == (1, 1, 1) for row in native_gate.trace)
    if scenario not in ('native_gate_admission_delay_one_tick', 'native_gate_probe_on', 'native_gate_probe_off', 'native_gate_queue_writer_0ms', 'native_gate_queue_writer_5ms',
                              'native_gate_queue_writer_25ms', 'native_gate_queue_writer_100ms',
                              'native_gate_r09a_multi', 'native_gate_r09a_step', 'native_gate_r08_step', 'native_gate_duplicate', 'native_gate_r02_ledger_lookup', 'native_gate_direct_fence', 'native_gate_policy_native_delay_one_tick', 'native_gate_normal', 'native_gate_early', 'normal', 'admission_delay_one_tick', 'duplicate_policy_receipt', 'writer_100ms', 'early_bind_normal', 'ack_delay_one_tick', 'application_delay_one_tick', 'queue_writer_0ms', 'queue_writer_5ms', 'queue_writer_25ms', 'queue_writer_100ms'):
        if scenario == 'missing_policy_receipt':
            policy_receipt = next(item for item in published_receipts if item.source == item.SOURCE_POLICY)
            assert policy_receipt.final_publish_sequence in application_times
        if scenario in ('receipt_delay_one_tick', 'native_gate_receipt_delay_one_tick'):
            policy_receipt = next(item for item in published_receipts if item.source == item.SOURCE_POLICY)
            sequence = policy_receipt.final_publish_sequence
            assert delayed_receive_times[sequence] - receipt_times[sequence] == 10_000_001
            assert application_times[sequence] >= delayed_receive_times[sequence]
            if native_gate:
                assert any(row[0] == 'enqueue' and row[2] == sequence
                           and row[1] == receipt_times[sequence] for row in native_gate.trace)
                assert any(row[0] == 'consume' and row[2] == 3 and row[3] == sequence
                           for row in native_gate.trace)
            assert not deferred_delivery
        assert not (tmp_path/'b1_transition_committed.jsonl').exists()
        assert not b1.lifecycle.snapshot.step_in_progress
        assert not io.control.owned_calls and fake_binding['token'] is None
        return
    if queue_case.startswith('queue_writer_'):
        assert writer_entered.is_set() and writer_release.is_set()
        delay_ms = int(queue_case.removeprefix('queue_writer_').removesuffix('ms'))
        expected_wait_ns = ((delay_ms + 9) // 10) * 10_000_000
        assert len(writer_release_times) == 1
        assert writer_release_times[0] >= writer_wait_start[0] + expected_wait_ns
        assert len(decision_while_writer_blocked) == 1
        print('writer_fixture', scenario, 'wait_ns', writer_release_times[0] - writer_wait_start[0],
              'producer_events', len(producer_during_wait),
              'decision_before_release', decision_while_writer_blocked[0])
        if queue_case != 'queue_writer_0ms':
            assert producer_during_wait
    if scenario == 'native_gate_r09a_multi':
        names = ('policy_adapter_issued', 'policy_final_published',
                 'policy_backend_applied', 'b1_transition_committed')
        all_books = {name: [json.loads(line) for line in (tmp_path / (name + '.jsonl')).read_text().splitlines()]
                     for name in names}
        assert len(r09_transitions) > 1
        assert len(all_books['policy_adapter_issued']) == len(r09_transitions)
        assert len(all_books['b1_transition_committed']) == len(r09_transitions)
        worker_rows = [json.loads(line) for line in (tmp_path / 'worker-events.jsonl').read_text().splitlines()]
        bind_rows = [row for row in worker_rows if row['event'] == 'CONTROL_REQUEST'
                     and row['facts']['operation'] == Control.Request.OP_BIND_PENDING_STEP]
        ack_rows = [row for row in worker_rows if row['event'] == 'ACK_OBSERVED']
        assert len(bind_rows) == len(r09_transitions)
        for index, transition in enumerate(r09_transitions, 1):
            expected_sequence = int(transition.issued_receipt_id.split(':')[1])
            books = {name: [row for row in all_books[name]
                            if row['facts']['step_index'] == index
                            and (name not in ('policy_final_published', 'policy_backend_applied')
                                 or row['facts']['publish_sequence'] == expected_sequence)]
                     for name in names}
            transition_id, publisher, sequence = _check_fixture_books(
                books, run_id=run_id, invocation=invocation,
                expected_receipt_key=transition.issued_receipt_id)
            assert transition_id == transition.transition_identity.transition_id
            assert publisher == 55
            request = deserialize_message(bytes.fromhex(bind_rows[index - 1]['facts']['request_cdr_hex']), Control.Request)
            assert request.pending_step_index == index and request.pending_transition_id == transition_id
            matching_ack = [row for row in ack_rows if row['facts']['request_sequence'] == request.request_sequence]
            assert len(matching_ack) == 1
            assert bind_rows[index - 1]['collected_ns'] < matching_ack[0]['collected_ns']
            assert matching_ack[0]['collected_ns'] <= books['policy_adapter_issued'][0]['collected_ns']
            assert any(row[0] == 'consume' and row[2] == 3 and row[3] == sequence
                       for row in native_gate.trace)
        assert sum(row[0] == 'bind' and row[3] for row in native_gate.trace) == len(r09_transitions)
        assert any(row[0] == 'inhibit' and row[2:] == (1, 1, 0) for row in native_gate.trace)
        return
    books = {}
    for name in ('policy_adapter_issued','policy_final_published',
                 'policy_backend_applied','b1_transition_committed'):
        books[name] = [json.loads(line) for line in (tmp_path/(name+'.jsonl')).read_text().splitlines()]
    transition_id, publisher, sequence = _check_fixture_books(
        books, run_id=run_id, invocation=invocation,
        expected_receipt_key=result.issued_receipt_id)
    assert transition_id == result.transition_identity.transition_id
    if scenario in ('native_gate_r09a_step', 'native_gate_r09a_multi'):
        from mecanum_nav_rl.runtime_simulation.b23_runner import (
            require_r09_scenario, verify_r09a_goal_settle,
        )
        require_r09_scenario(artifact, 'B2_GOAL_SETTLE_V1')
        assert result.command_history == (0.0, 0.0, 0.0)
        assert not result.termination.terminated
        with pytest.raises(RuntimeError, match='not a healthy zero-command B1 goal settle'):
            verify_r09a_goal_settle(result)
    if scenario == 'native_gate_duplicate':
        duplicate_key = next(row[2] for row in native_gate.trace if row[0] == 'duplicate_injected')
        assert any(row[0] == 'consume' and row[2] == 4 and row[3] == 0
                   for row in native_gate.trace)
        assert sum(row[0] == 'consume' and row[2] == 3 and row[3] == duplicate_key
                   for row in native_gate.trace) == 1
    if native_gate:
        policy_keys = {row[2] for row in native_gate.trace
                       if row[0] == 'enqueue' and row[3] == 1 and row[5]}
        assert sequence in policy_keys
        assert any(row[0] == 'consume' and row[2] == 3 and row[3] == sequence
                   for row in native_gate.trace)
        assert any(row[0] == 'bind' and row[3] for row in native_gate.trace)
        assert any(row[0] == 'admit' and row[4] for row in native_gate.trace)
        assert any(row[0] == 'inhibit' and row[2:] == (1, 1, 0)
                   for row in native_gate.trace)
    rows = [json.loads(line) for line in (tmp_path/'worker-events.jsonl').read_text().splitlines()]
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
    if scenario == 'ack_delay_one_tick':
        assert ack_row['facts']['observed_ns'] - request_times[0] == 20_000_000
    assert request_row['collected_ns'] < ack_row['collected_ns']
    assert admission_times and ack_row['facts']['observed_ns'] <= admission_times[0]
    assert publisher == 55
    if queue_case.startswith('queue_writer_'):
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
    if scenario in ('admission_delay_one_tick', 'native_gate_admission_delay_one_tick'):
        assert native_admission_delays and min(native_admission_delays) >= 10_000_000
        assert not deferred_native_inputs
        assert any(reason == 'late_after_inhibit' for reason, _ in fake_native_rejections)
    if scenario == 'native_gate_policy_native_delay_one_tick':
        assert len(native_policy_delay_times) == 1 and not delayed_native_policy
        delayed_sequence, published_ns = native_policy_delay_times[0]
        assert any(row[0] == 'enqueue' and row[2] == delayed_sequence
                   and row[1] - published_ns == 10_000_000 for row in native_gate.trace)
        assert any(row[0] == 'consume' and row[2] == 3 and row[3] == delayed_sequence
                   for row in native_gate.trace)
    assert admission_times[0] <= receipt_times[sequence]
    assert application_times[sequence] - receipt_times[sequence] >= (
        20_000_000 if scenario == 'application_delay_one_tick' else 10_000_000)
    assert not io.control.owned_calls
    wrong_uuid = copy.deepcopy(books)
    next(row for row in wrong_uuid['policy_backend_applied']
         if row['facts']['publish_sequence'] == sequence)['facts']['transition_id'] = 'wrong-uuid'
    with pytest.raises(AssertionError):
        _check_fixture_books(wrong_uuid, run_id=run_id, invocation=invocation,
                             expected_receipt_key=result.issued_receipt_id)
    wrong_receipt = copy.deepcopy(books)
    other_sequence = next(row['facts']['publish_sequence']
                          for row in books['policy_final_published']
                          if row['facts']['publish_sequence'] != sequence)
    wrong_receipt['b1_transition_committed'][0]['facts']['receipt_key'] = f'55:{other_sequence}'
    with pytest.raises(AssertionError):
        _check_fixture_books(wrong_receipt, run_id=run_id, invocation=invocation,
                             expected_receipt_key=result.issued_receipt_id)

    missing_application_book = copy.deepcopy(books)
    application = next(row for row in missing_application_book['policy_backend_applied']
                       if row['facts']['publish_sequence'] == sequence)
    application['facts']['publish_sequence'] = other_sequence
    assert all(len(missing_application_book[name]) == len(books[name]) for name in books)
    with pytest.raises((AssertionError, StopIteration)):
        _check_fixture_books(missing_application_book, run_id=run_id, invocation=invocation,
                             expected_receipt_key=result.issued_receipt_id)

    if scenario == 'native_gate_direct_fence':
        assert len(direct_fence) == 1 and direct_fence[0][0] == direct_fence[0][1]
    if scenario == 'native_gate_r02_ledger_lookup':
        from mecanum_nav_rl.runtime_simulation.b23_runner import r02_held_policy_receipt_from_ledger
        from mecanum_nav_rl_interfaces.msg import FinalIssuedCommandReceipt

        original_rows = books['policy_final_published']
        selected = next(row for row in original_rows
                        if row['facts']['publish_sequence'] == sequence)
        held = {'kind': 'B23_POLICY_RECEIPT_HELD', 'run_id': run_id,
                'invocation_id': invocation, 'fields': {
                    'publisher': str(publisher), 'sequence': str(sequence),
                    'source_sequence': '1'}}
        lookup_root = tmp_path / 'r02-lookup-copy'
        lookup_root.mkdir()
        io.descriptor['run_root'] = str(lookup_root)
        def write_rows(rows):
            (lookup_root / 'policy_final_published.jsonl').write_text(
                ''.join(json.dumps(row) + '\n' for row in rows))
        def lookup():
            return r02_held_policy_receipt_from_ledger(
                io, held_row=held, step_index=1, transition_id=transition_id)

        write_rows(original_rows)
        receipt = lookup()
        assert receipt.final_publish_sequence == sequence
        assert receipt.transition_id == transition_id
        bad_metadata = copy.deepcopy(original_rows)
        next(row for row in bad_metadata if row['facts']['publish_sequence'] == sequence)[
            'facts']['transition_id'] = 'wrong-uuid'
        write_rows(bad_metadata)
        with pytest.raises(RuntimeError, match='publisher ledger identity mismatch'):
            lookup()
        bad_cdr = copy.deepcopy(original_rows)
        cdr_row = next(row for row in bad_cdr if row['facts']['publish_sequence'] == sequence)
        cdr_receipt = deserialize_message(bytes.fromhex(cdr_row['facts']['receipt_cdr_hex']),
                                          FinalIssuedCommandReceipt)
        cdr_receipt.transition_id = 'wrong-uuid'
        cdr_row['facts']['receipt_cdr_hex'] = serialize_message(cdr_receipt).hex()
        write_rows(bad_cdr)
        with pytest.raises(RuntimeError, match='receipt bytes do not match'):
            lookup()
        write_rows(original_rows + [selected])
        with pytest.raises(RuntimeError, match='no unique publisher ledger record'):
            lookup()
        write_rows(original_rows)
        held['fields']['sequence'] = str(sequence + 1000)
        with pytest.raises(RuntimeError, match='no unique publisher ledger record'):
            lookup()
