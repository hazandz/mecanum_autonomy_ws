"""Kiểm dừng với service, thời gian và các đầu vào worker giả, không tạo ROS graph."""
import asyncio
from concurrent.futures import Future
import json
from types import SimpleNamespace as NS

import pytest
from rclpy.serialization import deserialize_message, serialize_message

from mecanum_nav_rl.runtime_simulation import b23_runner as runner
from mecanum_nav_rl.runtime_simulation.local_training_coordinator import BackendControlError
from test_local_training_coordinator import Control, response, setup


MARKER = 'worker-cleanup-start.json'
EVENTS = ('CONTROL_REQUEST', 'CONTROL_RESPONSE', 'ACK_OBSERVED')


@pytest.mark.parametrize('failure,reply', [
    (None, 'ok'), (MARKER, 'ok'), ('CONTROL_REQUEST', 'ok'),
    ('CONTROL_RESPONSE', 'ok'), ('ACK_OBSERVED', 'ok'), ('WORKER_CLEANUP', 'ok'),
    ('all', 'ok'), ('all', 'queued'), ('all', 'lost'), ('all', 'late'),
    ('all', 'backend'), ('all', 'sequence'), ('all', 'schema'), ('all', 'revision'),
    ('all', 'token'), ('all', 'rejected'), ('all', 'reason'), ('all', 'submit'),
    ('all', 'expired'), ('all', 'expired_request'), ('all', 'expired_response'),
])
def test_worker_inhibit_result(tmp_path, monkeypatch, failure, reply):
    session, client, clock, events = setup()
    monkeypatch.setattr(runner, 'time', NS(monotonic_ns=clock.now))
    deadline = clock.ns + (0 if reply == 'expired' else 20_000_000)
    closed, shutdown, admission, hold, stream = [], [], [], [], []
    write = runner.write_record_once

    def record(path, facts):
        if path.name == MARKER and failure in ('all', MARKER):
            raise OSError(MARKER)
        return write(path, facts)

    def emit(name, facts):
        events.append(name)
        if (name, reply) in (('CONTROL_REQUEST', 'expired_request'),
                              ('CONTROL_RESPONSE', 'expired_response')):
            clock.ns = deadline
        if failure in ('all', name):
            raise OSError(name)

    def submit(req):
        assert hold == [True] and stream == [False] and admission == ['closed', 'paused']
        assert req.operation == req.OP_INHIBIT and not req.motion_permitted
        assert req.expected_backend_instance_id == 8 and req.request_sequence == 1
        client.raw.append(serialize_message(req))
        if reply == 'submit':
            raise OSError('submit')
        future = Future()
        if reply == 'lost':
            return future
        if reply == 'late':
            clock.ns = deadline
        ack = response(req)
        if reply == 'queued' and len(client.raw) == 1:
            ack = response(req, Control.Response.RESULT_QUEUED)
        elif reply == 'backend':
            ack.backend_instance_id += 1
        elif reply == 'sequence':
            ack.request_sequence += 1
        elif reply == 'schema':
            ack.schema_version += 1
        elif reply == 'revision':
            ack.binding_revision = ack.applied_binding_revision = 2
        elif reply == 'token':
            ack.pending_admission_token = [7] * 16
        elif reply == 'rejected':
            ack.result = ack.RESULT_REJECTED
        elif reply == 'reason':
            ack.reason_code = ack.REASON_BAD_OPERATION
        future.set_result(ack)
        return future

    monkeypatch.setattr(runner, 'write_record_once', record)
    client.call_async = submit
    session._emit = emit
    io = object.__new__(runner.TrainingWorkerIO)
    io.control, io._r07b_cleanup_control = session, None
    io.now, io.emit = clock.now, emit
    io.safety = NS(local_training=NS(set_policy_hold=hold.append, set_stream_enabled=stream.append))
    io.ingress = NS(inhibit=lambda: admission.append('closed'),
                    pause_admission_publication=lambda: admission.append('paused'))
    io.calls, io.subscriptions, io.pump_task = [], [], None
    io._stop_worker_executor_thread = lambda **kw: True
    io.close_context = lambda: shutdown.append(True) or []
    descriptor = dict(run_root=str(tmp_path), total_deadline_ns=deadline,
                      run_id='fixture', invocation_id='offline')
    sink = NS(close=lambda deadline_ns: closed.append(deadline_ns))
    rc = asyncio.run(runner._finish_worker(descriptor, io, sink, None, [], {'fixture': True}))
    result = json.loads((tmp_path / 'worker-result.json').read_text())
    errors, status = result['cleanup_errors'], result['inhibit']
    unsent = reply in ('expired', 'expired_request')
    valid = reply in ('ok', 'queued')
    count = 0 if unsent else 2 if reply == 'queued' else 1
    assert len(client.raw) == status['submits'] == count
    assert len(set(client.raw)) == int(not unsent)
    assert status['request_sequence'] == (None if unsent else 1)
    assert status['state'] == ('NOT_SUBMITTED' if unsent else
                               'APPLIED' if valid else 'SUBMITTED_UNKNOWN')
    assert ('ACK_OBSERVED' in events) == valid
    assert session.revision == int(valid)
    assert list(session._completed_acks) == ([1] if valid else [])
    if valid:
        assert status['observed_ns'] < deadline and status['revision'] == 1
    else:
        assert 'observed_ns' not in status and 'revision' not in status
        reason = {'backend': 'identity/schema', 'sequence': 'identity/schema',
                  'schema': 'identity/schema', 'revision': 'revision/application',
                  'token': 'admission token', 'rejected': 'control rejected',
                  'reason': 'control rejected', 'submit': "OSError('submit')"}.get(reply, 'TimeoutError')
        assert any(e.startswith('inhibit:') and reason in e for e in errors)
    if reply.startswith('expired') or reply in ('lost', 'late'):
        assert clock.ns == deadline and any('TimeoutError' in e for e in errors)
    assert result['cleanup_deadline_ns'] == deadline
    assert shutdown == [True] and closed == [deadline] and not session.owned_calls
    assert (not (tmp_path / MARKER).exists()) == (failure in ('all', MARKER))
    assert bool(errors) == bool(failure) and rc == int(bool(failure))
    if failure == 'all':
        for name in (MARKER, *events):
            assert any(name in error for error in errors)
    elif failure:
        assert len(errors) == 1 and failure in errors[0]
    if failure in EVENTS:
        assert io.cleanup_errors
    print('fixture', failure, reply, status, 'exit_worker', rc, 'errors', errors)


@pytest.mark.parametrize('fault', ['before', 'ambiguous', 'invalid_revision'])
def test_sequence_after_bind_failure(fault):
    session, client, clock, events = setup()
    deadline = clock.ns + 50_000_000

    def emit(name, facts):
        if name == 'CONTROL_REQUEST' and facts['operation'] != Control.Request.OP_INHIBIT:
            if fault != 'ambiguous':
                raise OSError('before')
        events.append(name)

    def respond(req, n):
        if req.operation != req.OP_INHIBIT:
            raise OSError('ambiguous')
        ack = response(req)
        if fault != 'before':
            ack.binding_revision = ack.applied_binding_revision = 2
        return ack

    session._emit, client.respond = emit, respond
    with pytest.raises(OSError):
        asyncio.run(session.transact(Control.Request.OP_BIND_SESSION, deadline_ns=deadline))
    if fault == 'invalid_revision':
        with pytest.raises(BackendControlError, match='revision'):
            asyncio.run(session.inhibit(deadline_ns=deadline))
        assert session.revision == 0
    else:
        ack = asyncio.run(session.inhibit(deadline_ns=deadline))
        assert ack.response.result == Control.Response.RESULT_APPLIED
        assert session.revision == (2 if fault == 'ambiguous' else 1)
    with pytest.raises(BackendControlError, match='faulted'):
        asyncio.run(session.transact(Control.Request.OP_BIND_PENDING_STEP, deadline_ns=deadline))
    requests = [deserialize_message(raw, Control.Request) for raw in client.raw]
    observed = [(r.operation, r.request_sequence) for r in requests]
    assert observed == ([(1, 1), (4, 2)] if fault == 'ambiguous' else [(4, 1)])
    print('fixture', fault, observed, session.inhibit_status, session.evidence_errors)


def test_no_motion_replay_after_inhibit_evidence_failure():
    session, client, clock, _ = setup()
    deadline = clock.ns + 50_000_000
    bind = asyncio.run(session.transact(Control.Request.OP_BIND_PENDING_STEP, deadline_ns=deadline))

    def failed(name, facts):
        raise OSError(name)

    session._emit = failed
    ack = asyncio.run(session.inhibit(deadline_ns=deadline))
    assert ack.request.request_sequence == 2 and len(session.evidence_errors) == 3
    session._emit = lambda *args: None
    with pytest.raises(BackendControlError, match='faulted'):
        asyncio.run(session.replay(bind, deadline_ns=deadline))
    assert client.raw == [bind.request_bytes, ack.request_bytes]
