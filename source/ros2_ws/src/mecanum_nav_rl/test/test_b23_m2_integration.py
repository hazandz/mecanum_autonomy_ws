"""Không ROS graph. Đồng hồ, ACK, publisher, đo và backend status đều giả."""
import asyncio
import ctypes as ct
from dataclasses import replace
import json
from types import SimpleNamespace as NS

import pytest

from mecanum_nav_rl.runtime_simulation import b23_runner as runner
from mecanum_nav_rl.simulation.local_training_reset import LocalTrainingResetAdapter, ResetMeasurement
import test_b23_m1_policy_chain as chain


@pytest.mark.parametrize('route', ['reset', 'revoke'])
def test_continuous(tmp_path, monkeypatch, route):
    seen = []

    def after(adapter, f, b1, gate, transition, published, safe_seq, scan, ing):
        assert not (transition.termination.terminated or transition.termination.truncated)
        assert transition.command_history[1] != 0.
        assert b1.lifecycle.snapshot.last_committed_command_receipt
        assert not b1.lifecycle.snapshot.step_in_progress
        lib = gate.lib
        lib.m2_gate_revoke.argtypes = [ct.c_void_p]
        lib.m2_gate_revoke.restype = None
        lib.m2_gate_fence.argtypes = [ct.c_void_p, ct.c_uint64]
        lib.m2_gate_reset.argtypes = [ct.c_void_p, ct.c_int64, ct.c_uint64,
                                      ct.c_uint32, ct.c_uint32, ct.c_uint64]
        print('M2 POLICY', transition.issued_receipt_id, transition.command_history)
        key = published[-1].final_publish_sequence
        iteration = f.ingress._last_join_iteration
        assert not lib.m1_gate_empty(gate.ptr)
        assert published[-1].transition_id == transition.transition_identity.transition_id
        if route == 'revoke':
            adapter.set_policy_hold(True)
            f.ingress.inhibit()
            lib.m2_gate_revoke(gate.ptr)
            assert not gate.admit(bytes([7]*16), f.clock.ros, f.clock.steady)
            assert gate.consume(f.clock.ros, f.clock.steady) == (6, 0)
            assert gate.reason() == 'policy_admission_revoked'
            assert not lib.m1_gate_pending(gate.ptr) and f.ingress.pending_ack is None
            seen.append(route)
            return

        def zero(disposition):
            nonlocal key, safe_seq
            key += 1
            safe_seq += 1
            msg = f.receipt(safe_seq)
            msg.final_publish_sequence = key
            msg.episode_generation, msg.reset_epoch = f.life.episode_generation, f.life.reset_epoch
            t = msg.final_command
            assert (t.linear.x, t.linear.y, t.linear.z, t.angular.x, t.angular.y, t.angular.z) == (0.,)*6
            f.ingress.on_receipt(msg)
            assert gate.enqueue(msg, f.clock.steady)
            assert gate.consume(f.clock.ros, f.clock.steady) == (disposition, key), gate.reason()
            print('M2 ZERO', key, safe_seq, msg.episode_generation)

        def tick(applied):
            nonlocal iteration
            f.advance()
            iteration += 1
            measurement = f.gt()
            measurement.twist.twist.linear.x = measurement.twist.twist.linear.y = 0.
            f.ingress.on_ground_truth(measurement)
            status = f.backend(iteration=iteration, sequence=iteration)
            status.episode_generation, status.reset_epoch = f.life.episode_generation, f.life.reset_epoch
            status.actuator_inhibited = True
            if applied:
                status.applied_receipt_valid = True
                status.applied_final_publisher_instance_id = 55
                status.applied_final_publish_sequence = key
                status.applied_physics_iteration = iteration
                status.applied_sim_stamp = ing.stamp(f.clock.ros)
            f.ingress.on_backend(status)
            return measurement.twist.twist

        # Cùng bước POLICY có một publication tiếp theo đã xếp hàng.
        assert gate.consume(f.clock.ros, f.clock.steady) == (3, key)
        tick(True)
        assert lib.m1_gate_empty(gate.ptr)
        adapter.set_policy_hold(True)
        f.ingress.inhibit()
        lib.m2_gate_revoke(gate.ptr)
        zero(3)
        tick(True)
        assert lib.m2_gate_fence(gate.ptr, key)
        samples = []
        for _ in range(21):
            t = tick(False)
            samples.append(ResetMeasurement(iteration, f.clock.ros, .2, 0., .1, 0., 0., 0.,
                (t.linear.x, t.linear.y, t.linear.z), (t.angular.x, t.angular.y, t.angular.z),
                True, False, True, 'b23-test', 'a'*64, 22, 2, f.clock.steady, 1, 3))
        validate = LocalTrainingResetAdapter.validate_standstill_window
        for residual in [dict(linear_xyz_mps=(0., 0., .02)),
                         dict(angular_xyz_radps=(.03, -.04, 0.))]:
            with pytest.raises(ValueError, match='standstill limit exceeded'):
                validate([*samples[:-1], replace(samples[-1], **residual)])
        validate(samples)
        f.life.episode_generation += 1
        f.life.reset_epoch += 1
        f.life.sequence += 1
        f.life.header.stamp = f.life.barrier_stamp = ing.stamp(f.clock.ros)
        assert lib.m2_gate_reset(gate.ptr, f.clock.ros, 2, 3, 3, safe_seq+1)
        f.ingress.bind_lifecycle(f.life)
        f.ingress.reset_noise(2026102901)
        b1.begin_reset()
        assert not b1.lifecycle.snapshot.last_committed_command_receipt
        f.advance()
        zero(2)
        tick(True)
        cutoff = f.clock.ros
        scan.header.stamp = ing.stamp(cutoff)
        f.ingress.on_scan(scan)
        tick(False)
        zero(3)
        _, selected = b1.commit_observation0(cutoff)
        assert selected.receipt.final_publish_sequence == key-1
        assert selected.adjacent_receipt.final_publish_sequence == key
        assert b1.lifecycle.snapshot.identity.episode_generation == 2
        assert b1.lifecycle.snapshot.step_index == 0
        assert f.ingress.pending_ack is None and f.ingress.observation0_ack is None
        print('M2 RESET', b1.lifecycle.snapshot.identity, cutoff, key)
        seen.append(route)

    chain.test_m1_real_policy_step_one_virtual_schedule(
        tmp_path, monkeypatch, 'native_gate_normal', after_policy=after)
    assert seen == [route]


S = 10**9


@pytest.mark.parametrize('case', ['clean', 'marker_missing', 'result_missing', 'both_missing',
    'marker_other', 'result_other', 'result_early', 'marker_early', 'marker_bad',
    'result_bad', 'missing_ack', 'late', 'hung', 'total', 'cleanup_throw', 'changed'])
def test_shared_window(tmp_path, monkeypatch, case):
    now = [58*S]
    monkeypatch.setattr(runner, 'time', NS(monotonic_ns=lambda: now[0]))
    total = (59 if case == 'total' else 180)*S
    identity = dict(run_id='r', invocation_id='i')
    m = dict(**identity, started_ns=3*S, deadline_ns=min(total, 63*S))
    r = dict(**identity, cleanup_started_ns=3*S, cleanup_deadline_ns=m['deadline_ns'],
             completed_ns=57*S, inhibit=dict(state='APPLIED', observed_ns=5*S,
                 revision=2, request_sequence=2, submits=1))
    expected = m['deadline_ns']
    if case == 'marker_other':
        m['run_id'] = 'other'
    if case == 'result_other':
        r['invocation_id'] = 'other'
    if case == 'marker_early':
        m.update(started_ns=2*S, deadline_ns=62*S)
        expected = 62*S
    if case == 'result_early':
        r.update(cleanup_started_ns=2*S, cleanup_deadline_ns=62*S)
        expected = 62*S
    if case == 'result_bad':
        r['cleanup_deadline_ns'] += 1
    if case == 'missing_ack':
        r['inhibit'] = None
    marker = tmp_path/'worker-cleanup-start.json'
    if case not in ('marker_missing', 'both_missing'):
        marker.write_text('{' if case == 'marker_bad' else json.dumps(m))
    if case not in ('result_missing', 'both_missing', 'hung'):
        (tmp_path/'worker-result.json').write_text(json.dumps(r))
    window = runner._WorkerCleanupWindow(tmp_path, 'r', 'i', total, S)
    if case == 'both_missing':
        expected = now[0]
    if case in ('changed', 'hung'):
        assert window.wait_end(120*S) == expected
        if case == 'changed':
            marker.write_text(json.dumps(dict(m, started_ns=4*S, deadline_ns=64*S)))
        else:
            now[0] = expected
            with pytest.raises(TimeoutError):
                window.wait_end(120*S)
    seen = []

    async def stop(deadline):
        seen.append(deadline)
        if case == 'cleanup_throw':
            raise OSError('write')
        if case == 'late':
            now[0] = expected+1
        return True

    deadline, clean, errors = asyncio.run(runner._stop_parent(
        NS(cleanup=stop), window, total, now[0]))
    assert seen == [expected/1e9] and deadline == expected
    assert clean == (case in ('clean', 'total'))
    assert bool(errors) != clean


@pytest.mark.parametrize('fault', ['write_result', 'write_marker', 'close_late', 'no_ack'])
def test_worker_stop_even_when_io_fails(tmp_path, monkeypatch, fault):
    clock = [S]
    events = []
    monkeypatch.setattr(runner, 'time', NS(monotonic_ns=lambda: clock[0]))
    descriptor = dict(run_id='r', invocation_id='i', run_root=str(tmp_path),
                      total_deadline_ns=120*S)
    original = runner.write_record_once

    def write(path, data):
        if (fault, path.name) in [('write_result', 'worker-result.json'),
                                  ('write_marker', 'worker-cleanup-start.json')]:
            raise OSError(fault)
        return original(path, data)

    async def stop(deadline_ns):
        events.append(('stop', deadline_ns))
        return True

    def close(deadline_ns):
        events.append(('close', deadline_ns))
        if fault == 'close_late':
            clock[0] = deadline_ns+1

    monkeypatch.setattr(runner, 'write_record_once', write)
    status = dict(state='APPLIED', revision=2, request_sequence=2, submits=1, observed_ns=S)
    io = NS(stop=stop, cleanup_errors=[], cleanup_inhibit=None if fault == 'no_ack' else status)
    finish = runner._finish_worker(descriptor, io, NS(close=close), None, [], dict(completed_ns=S))
    if fault == 'write_result':
        with pytest.raises(OSError, match='write_result'):
            asyncio.run(finish)
        assert not (tmp_path/'worker-result.json').exists()
    else:
        assert asyncio.run(finish) == 1
        result = json.loads((tmp_path/'worker-result.json').read_text())
        assert result['cleanup_errors']
    assert events == [('stop', 61*S), ('close', 61*S)]
