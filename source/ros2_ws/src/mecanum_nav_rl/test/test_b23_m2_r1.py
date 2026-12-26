"""Lịch ngoại tuyến B2.3. Không phát tín hiệu hệ điều hành."""
import asyncio
import json
import os
import signal
from types import SimpleNamespace as NS

import pytest

from mecanum_nav_bringup import local_training_process_supervisor as sp
from mecanum_nav_rl.runtime_simulation import b23_runner as runner
from test_local_training_coordinator import setup, response

S = 10**9


@pytest.mark.parametrize('case', ['hung', 'foreign', 'silent', 'expired',
                                   'residue', 'unknown', 'write', 'wrong_ack'])
def test_parent_wait_and_stop(tmp_path, monkeypatch, case):
    clock, sends, joins = [S], [], []
    monkeypatch.setattr(runner, 'time', NS(monotonic_ns=lambda: clock[0]))

    async def exercise():
        now = lambda: clock[0]/S
        window = runner._WorkerCleanupWindow(tmp_path, 'r', 'i', 180*S, S)
        channel = runner._WorkerPulse(dict(parent_identity=dict(pid=os.getpid()),
            cleanup_pipe=window.watch(), run_id='r', invocation_id='i'))
        window.poll()
        clock[0] = 3*S
        if case == 'foreign':
            channel.ids[1] = 'other'
        if case == 'silent':
            channel.timer.cancel()
            os.close(channel.writer)
        else:
            errors = []
            channel.begin(clock[0], errors)
            assert not errors
        if case == 'expired':
            clock[0] = 64*S

        async def stop_group(process, sig):
            assert process is worker and 3 <= now() < 63
            sends.append((sig.name, now()))
            if sig == signal.SIGKILL:
                process.returncode = -9
            return None if case == 'unknown' else True

        async def reap():
            joins.append(now())
            assert worker.returncode == -9
            return worker.returncode

        async def publish(batch, deadline):
            assert joins and now() <= deadline
            if case == 'write':
                raise OSError('ghi lỗi')
            return sp.CleanupEvidenceAck('other' if case == 'wrong_ack' else batch.batch_id, True)

        async def sleep(seconds):
            await asyncio.sleep(0)
            clock[0] += round(seconds*S)

        worker = NS(pid=123, returncode=None, wait=reap)
        supervisor = sp.LocalTrainingProcessSupervisor(plan=NS(environment={}), readiness=None,
            launcher=NS(group_alive=lambda p: p.returncode is None or case == 'residue',
                        stop_group=stop_group),
            evidence_sink=None, cleanup_evidence_publisher=publish,
            monotonic=now, sleep=sleep)
        supervisor.owned.append(sp.ProcessRecord('worker', ('fake',), 123, worker))
        async def progress():
            clock[0] += S
        async def no_restart():
            return None
        with monkeypatch.context() as m:
            m.setattr(runner, 'asyncio', NS(sleep=lambda _: progress()))
            with pytest.raises(ValueError if case == 'foreign' else TimeoutError):
                await runner._parent_wait(lambda: worker.returncode is not None,
                    'worker terminal', window, 120*S, asyncio.Event(), no_restart,
                    supervisor, set())
        started = clock[0]
        deadline, clean, errors = await runner._stop_parent(supervisor, window, 180*S, started)
        window.close()
        assert not clean and errors and not list(tmp_path.iterdir())
        assert deadline == (61 if case in ('foreign', 'silent') else 63)*S
        if case == 'expired':
            assert not sends and not joins and supervisor.owned
            return
        assert started == (3 if case == 'foreign' else 11 if case == 'silent' else 33)*S
        snapshot = supervisor.cleanup_snapshot()
        print('R1', case, started/S, deadline/S, sends, joins, snapshot['cleanup_errors'])
        assert [x[0] for x in sends] == ['SIGINT','SIGTERM','SIGKILL']
        assert sends[-1][1] <= joins[0] < deadline/S
        assert bool(supervisor.owned) == (case == 'residue')
        fact, = snapshot['process_facts']
        assert fact['process_joined'] and fact['raw_exit_status'] == -9
        assert fact['group_absent'] == (case != 'residue')
        assert fact['signal_requests'] == ('SIGINT','SIGTERM','SIGKILL')
        assert fact['signals_sent'] == (() if case == 'unknown' else fact['signal_requests'])
        assert snapshot['overall_status'] == (case in ('hung', 'foreign', 'silent'))
        assert (snapshot['process_residue'] == 'NONE') == (case != 'residue')
        assert now() <= deadline/S
    asyncio.run(exercise())


@pytest.mark.parametrize('case', ['ok','lost','wrong','write','submit','expired'])
def test_dispatch_first(tmp_path, monkeypatch, case):
    from concurrent.futures import Future
    session, client, clock, events = setup()
    session._defer_inhibit_request = True
    order = []
    monkeypatch.setattr(runner, 'time', NS(monotonic_ns=clock.now))
    def emit(name, facts):
        order.append(name)
        if case == 'write':
            raise OSError('ghi lỗi')
    def submit(request):
        order.append('dispatch')
        assert request.operation == request.OP_INHIBIT
        if case == 'submit':
            raise OSError('submit')
        future = Future()
        ack = response(request)
        if case == 'wrong':
            ack.request_sequence += 1
        if case != 'lost':
            future.set_result(ack)
        return future
    client.call_async = submit
    session._emit = emit
    io = runner.TrainingWorkerIO.__new__(runner.TrainingWorkerIO)
    io.ingress = NS(inhibit=lambda: order.append('local'), pause_admission_publication=lambda: None)
    io.safety = NS(local_training=NS(set_policy_hold=lambda _: None, set_stream_enabled=lambda _: None))
    io.now, io.emit, io.control, io._r07b_cleanup_control = clock.now, emit, session, None
    io._stop_worker_executor_thread = lambda **kw: order.append('join') or True
    io._r04_fault_state = dict(timers=[NS(join=lambda **kw: order.append('timer'), is_alive=lambda:False)])
    io.subscriptions, io.calls, io.pump_task, io.close_context = [], [], None, lambda: []
    deadline = clock.now() + (0 if case == 'expired' else 20_000_000)
    descriptor = dict(run_id='r', invocation_id='i', total_deadline_ns=deadline, run_root=str(tmp_path))
    rc = asyncio.run(runner._finish_worker(descriptor, io, NS(close=lambda **kw:None), None, [], {}))
    result = json.loads((tmp_path/'worker-result.json').read_bytes())
    assert rc == int(case != 'ok')
    assert bool(result['cleanup_errors']) == (case != 'ok')
    assert result['cleanup_deadline_ns'] == deadline
    if case == 'expired':
        assert 'dispatch' not in order and result['inhibit']['state'] == 'NOT_SUBMITTED'
        return
    assert order[:3] == ['local','dispatch','CONTROL_REQUEST']
    assert order.index('dispatch') < order.index('join') < order.index('timer')
    assert result['inhibit']['submits'] == 1
    assert result['dispatches'] == int(case != 'submit')
    assert (result['inhibit']['state'] == 'APPLIED') == (case in ('ok', 'write'))


class ResetRoute:
    """Dùng một ingress, session, B1 và gate C++. Giả lập Physics, đo, RPC."""
    first_done = False

    def __init__(self, case):
        self.case = case
        self.requests = []

    def application(self, f, ing, iteration, key=None):
        state = f.backend(iteration=iteration, sequence=iteration)
        state.episode_generation = f.life.episode_generation
        state.reset_epoch = f.life.reset_epoch
        state.actuator_inhibited = True
        if key:
            state.applied_receipt_valid = True
            state.applied_final_publisher_instance_id = 55
            state.applied_final_publish_sequence = key
            state.applied_physics_iteration = iteration
            state.applied_sim_stamp = ing.stamp(f.clock.ros)
        f.ingress.on_backend(state)

    def reply(self, req, f, b1, ing):
        generation = f.life.episode_generation
        assert b1.lifecycle.snapshot.identity.episode_generation == generation
        assert b1.lifecycle.snapshot.step_index == 0
        facts = b1.lifecycle.snapshot.reset_commit_facts
        assert facts.identity == b1.lifecycle.snapshot.identity
        assert facts.zero_receipt.receipt_id == f'55:{req.selected_zero_final_publish_sequence}'
        assert facts.zero_receipt.source == 'SAFE_STOP'
        previous = facts.previous_issued_command
        assert (previous.vx, previous.vy, previous.wz) == (0., 0., 0.)
        assert b1.lifecycle.snapshot.last_committed_command_receipt is None
        assert f.ingress.observation0_ack is None
        assert req.request_sequence == (1 if generation == 1 else 3)
        assert req.expected_binding_revision == req.request_sequence - 1
        assert req.selected_zero_final_publisher_instance_id == 55
        assert req.adjacent_boundary_final_publisher_instance_id == 55
        assert req.adjacent_boundary_final_publish_sequence == req.selected_zero_final_publish_sequence + 1
        assert req.episode_generation == generation and req.reset_epoch == f.life.reset_epoch
        self.requests.append(req)
        ack = response(req)
        ack.backend_instance_id = 23 if generation == 2 and self.case == 'wrong_ack' else 22
        ack.applied_physics_iteration = f.ingress._last_join_iteration
        ack.applied_sim_stamp = ing.stamp(f.clock.ros)
        return ack

    async def confirm(self, io, f, b1, cutoff, key):
        assert io._r01a_smoke and f.ingress._r01a_reset_pair_window_enabled
        token, pairs = f.ingress._r01a_reset_pair_window
        assert token is f.ingress._physics_retention_token
        assert any(p.stamp_ns == cutoff for p in pairs)
        latest = pairs[-1]
        proof_args = dict(last=latest.iteration-1,
                          scan_received_ns=f.ingress.scans[cutoff].received_steady_ns,
                          now_ns=io.now, check=io.check, deadline_ns=io.deadline_ns)
        assert runner.reset_reuse_cached_pair(f.ingress, (latest, token), **proof_args) is latest
        assert runner.reset_reuse_cached_pair(f.ingress, (latest, object()), **proof_args) is None
        assert f.ingress.observation0_ack is None
        selected = b1.preview_observation0_selection(cutoff)
        assert selected.receipt.final_publish_sequence == key
        assert selected.adjacent_receipt.final_publish_sequence == key+1
        assert selected.receipt.publish_stamp_ns <= cutoff < selected.adjacent_receipt.publish_stamp_ns
        proof = io.native_adjacent_boundary_application(selected, cutoff)
        if self.first_done and self.case in ('missing', 'wrong'):
            assert proof is None
            with pytest.raises(TimeoutError, match='native has not applied'):
                await io.commit_and_confirm_observation0(b1, deadline_ns=io.now()+2_000_000)
            assert len(self.requests) == 1 and f.ingress.observation0_ack is None
            assert b1.lifecycle.snapshot.reset_commit_facts is None
            assert not b1.lifecycle.snapshot.last_committed_command_receipt
            return
        assert proof['stamp_ns'] > cutoff and proof['iteration'] == pairs[-1].iteration
        if self.first_done and self.case == 'wrong_ack':
            from mecanum_nav_rl.runtime_simulation.local_training_coordinator import BackendControlError
            with pytest.raises(BackendControlError, match='identity/schema'):
                await io.commit_and_confirm_observation0(b1, deadline_ns=io.now()+20_000_000)
            assert len(self.requests) == 2 and f.ingress.observation0_ack is None
            assert b1.lifecycle.snapshot.reset_commit_facts is not None
            assert b1.lifecycle.snapshot.last_committed_command_receipt is None
            return
        observation, stamp = await io.commit_and_confirm_observation0(b1, deadline_ns=io.now()+20_000_000)
        assert observation is not None and stamp == cutoff
        ack = f.ingress.observation0_ack
        assert ack.request == self.requests[-1]
        assert ack.request.selected_zero_final_publish_sequence == key
        assert ack.response.binding_revision == ack.request.request_sequence
        assert f.ingress.pending_ack is None
        print('R1 RESET ACK', f.life.episode_generation, key, key+1, cutoff, proof)
        self.first_done = True

    async def second(self, io, adapter, f, b1, gate, transition, published, safe_seq, scan, ing):
        import ctypes as ct
        from rclpy.serialization import deserialize_message, serialize_message
        from mecanum_nav_rl_interfaces.msg import SimulationContactState
        assert self.first_done and len(self.requests) == 1
        assert not transition.termination.terminated and not transition.termination.truncated
        vx, vy, wz = transition.command_history
        assert vx > 0 and vy == wz == 0
        assert b1.lifecycle.snapshot.last_committed_command_receipt
        assert f.ingress.pending_ack.request.request_sequence == 2
        key = published[-1].final_publish_sequence
        iteration = f.ingress._last_join_iteration
        assert published[-1].transition_id == transition.transition_identity.transition_id
        lib = gate.lib
        lib.m2_gate_revoke.argtypes = [ct.c_void_p]
        lib.m2_gate_revoke.restype = None
        lib.m2_gate_fence.argtypes = [ct.c_void_p, ct.c_uint64]
        lib.m2_gate_reset.argtypes = [ct.c_void_p, ct.c_int64, ct.c_uint64,
                                      ct.c_uint32, ct.c_uint32, ct.c_uint64]
        print('R1 POLICY', transition.issued_receipt_id, transition.command_history, key)
        assert not lib.m1_gate_empty(gate.ptr)
        if self.case == 'revoke':
            adapter.set_policy_hold(True)
            f.ingress.inhibit()
            lib.m2_gate_revoke(gate.ptr)
            assert not gate.admit(bytes([7]*16), f.clock.ros, f.clock.steady)
            assert gate.consume(f.clock.ros, f.clock.steady) == (6, 0)
            assert gate.reason() == 'policy_admission_revoked'
            assert f.ingress.pending_ack is None and not lib.m1_gate_pending(gate.ptr)
            return

        def tick(applied=None):
            nonlocal iteration
            f.advance()
            iteration += 1
            self.safety_clock.ros, self.safety_clock.steady = f.clock.ros, f.clock.steady
            gt = f.gt()
            gt.twist.twist.linear.x = gt.twist.twist.linear.y = 0.
            f.ingress.on_ground_truth(gt)
            self.application(f, ing, iteration, applied)

        def zero(disposition):
            nonlocal key, safe_seq
            key += 1
            safe_seq += 1
            receipt = f.receipt(safe_seq)
            receipt.final_publish_sequence = key
            receipt.episode_generation, receipt.reset_epoch = f.life.episode_generation, f.life.reset_epoch
            assert receipt.source == receipt.SOURCE_SAFE_STOP
            assert all(getattr(v, axis) == 0. for v in
                       (receipt.final_command.linear, receipt.final_command.angular) for axis in 'xyz')
            f.ingress.on_receipt(receipt)
            assert gate.enqueue(receipt, f.clock.steady)
            assert gate.consume(f.clock.ros, f.clock.steady) == (disposition, key)
        assert gate.consume(f.clock.ros, f.clock.steady) == (3, key)
        tick(key)
        assert lib.m1_gate_empty(gate.ptr)
        adapter.set_policy_hold(True)
        f.ingress.inhibit(zero_only=True)
        lib.m2_gate_revoke(gate.ptr)
        zero(3)
        tick(key)
        assert lib.m2_gate_fence(gate.ptr, key)
        for _ in range(21):
            tick()
        f.life.episode_generation += 1
        f.life.reset_epoch += 1
        f.life.sequence += 1
        f.life.header.stamp = f.life.barrier_stamp = ing.stamp(f.clock.ros)
        assert lib.m2_gate_reset(gate.ptr, f.clock.ros, 2, 3, 3, safe_seq+1)
        f.ingress.bind_lifecycle(f.life)
        f.ingress.reset_noise(2026102901)
        f.ingress.inhibit(zero_only=True)
        adapter.on_lifecycle(f.life)
        b1.begin_reset()
        assert f.ingress.observation0_ack is None
        f.advance()
        zero(2)
        tick(key)
        cutoff = f.clock.ros
        scan.header.stamp = ing.stamp(cutoff)
        f.ingress.on_scan(scan)
        tick()
        zero(3)
        tick(None if self.case == 'missing' else key)
        if self.case == 'wrong':
            ledger = f.ingress._application_bytes
            bad = deserialize_message(ledger[key], SimulationContactState)
            bad.applied_final_publisher_instance_id += 1
            ledger[key] = serialize_message(bad)
        async def advance(seconds):
            f.advance(round(seconds*S))
        io.pause = advance
        await self.confirm(io, f, b1, cutoff, key-1)
        assert f.ingress.pending_ack is None


@pytest.mark.parametrize('case', ['ok','missing','wrong','wrong_ack','revoke'])
def test_default_r01a(tmp_path, monkeypatch, case):
    import test_b23_m1_policy_chain as chain
    route = ResetRoute(case)
    chain.test_m1_real_policy_step_one_virtual_schedule(tmp_path, monkeypatch,
        'native_gate_early', case_route='R01a', r1=route)
    rows = [json.loads(line)['event'] for line in (tmp_path/'worker-events.jsonl').read_text().splitlines()]
    assert rows.index('PENDING_BIND_STARTED_BEFORE_EXACT_ZERO_APPLICATION') < rows.index(
        'PENDING_ADMISSION_READY_WITH_EXACT_ZERO_APPLICATION')
    assert rows.count('B1_RESET_COMMITTED') == (2 if case in ('ok','wrong_ack') else 1)
    assert rows.count('RESET_ADJACENT_BOUNDARY_NATIVE_APPLIED') == rows.count('B1_RESET_COMMITTED')


@pytest.mark.parametrize('case', ['ok', 'dispatch_missing', 'ack_missing', 'clock_changed'])
def test_pipe_and_files(tmp_path, monkeypatch, case):
    clock = [3*S]
    monkeypatch.setattr(runner, 'time', NS(monotonic_ns=lambda: clock[0]))
    async def exercise():
        total = 180*S
        window = runner._WorkerCleanupWindow(tmp_path, 'r', 'i', total, S)
        descriptor = dict(parent_identity=dict(pid=os.getpid()), cleanup_pipe=window.watch(),
            run_id='r', invocation_id='i', run_root=str(tmp_path), total_deadline_ns=total)
        channel = runner._WorkerPulse(descriptor)
        ends = []
        async def stop(deadline_ns):
            ends.append(deadline_ns)
            window.poll()
            assert window.start == 3*S and not window.records
            clock[0] = 4*S
            return True
        async def cleanup(deadline):
            ends.append(round(deadline*S))
            return True
        status = dict(state='APPLIED', revision=1, request_sequence=1, submits=1, observed_ns=4*S)
        io = NS(stop=stop, cleanup_errors=[], cleanup_dispatches=1, cleanup_inhibit=status)
        assert await runner._finish_worker(descriptor, io, NS(close=lambda **kw: None),
            None, [], dict(completed_ns=2*S), channel=channel) == 0
        if case != 'ok':
            path = tmp_path/'worker-result.json'
            data = json.loads(path.read_bytes())
            if case == 'dispatch_missing':
                data.pop('dispatches')
            elif case == 'ack_missing':
                data.pop('inhibit')
            else:
                data.update(cleanup_started_ns=4*S, cleanup_deadline_ns=64*S)
            path.write_text(json.dumps(data))
        deadline, clean, errors = await runner._stop_parent(NS(cleanup=cleanup), window, total, clock[0])
        window.close()
        assert deadline == 63*S and ends == [deadline, deadline]
        assert clean == (case == 'ok') and bool(errors) != clean
    asyncio.run(exercise())
