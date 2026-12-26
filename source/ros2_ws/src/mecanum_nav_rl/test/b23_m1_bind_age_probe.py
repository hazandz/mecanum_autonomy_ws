"""Biên freshness closure BIND: cùng steady clock với fixture policy."""
import importlib.util
import json
from pathlib import Path

import pytest
from mecanum_nav_rl_interfaces.srv import LocalTrainingBackendControl as Control


def load_chain():
    path = Path(__file__).with_name('test_b23_m1_policy_chain.py')
    spec = importlib.util.spec_from_file_location('m1_bind_age_chain', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize('age_ns', [19_999_999, 20_000_000, 20_000_001])
def test_bind_closure_native_age_boundary(tmp_path, monkeypatch, age_ns):
    run = load_chain().test_m1_real_policy_step_one_virtual_schedule
    if age_ns > 20_000_000:
        with pytest.raises(RuntimeError, match='M1 fixture stops after first stale boundary'):
            run(tmp_path, monkeypatch, 'native_gate_early', bind_age_ns=age_ns)
    else:
        run(tmp_path, monkeypatch, 'native_gate_early', bind_age_ns=age_ns)


@pytest.mark.parametrize('age_ns', [19_999_999, 20_000_000])
def test_bind_closure_rechecks_after_lock_wait(tmp_path, monkeypatch, age_ns):
    run = load_chain().test_m1_real_policy_step_one_virtual_schedule
    if age_ns == 20_000_000:
        with pytest.raises(RuntimeError, match='M1 fixture stops after first stale boundary'):
            run(tmp_path, monkeypatch, 'native_gate_early', bind_age_ns=age_ns,
                bind_lock_delay_ns=1)
    else:
        run(tmp_path, monkeypatch, 'native_gate_early', bind_age_ns=age_ns,
            bind_lock_delay_ns=1)


def test_bind_stale_retry_runs_to_fixture_outcome(tmp_path, monkeypatch):
    run = load_chain().test_m1_real_policy_step_one_virtual_schedule
    observations = []
    with pytest.raises(TimeoutError, match='joined lifecycle freshness age expired'):
        run(tmp_path, monkeypatch, 'native_gate_early', bind_age_ns=20_000_001,
            bind_age_observations=observations)
    assert len(observations) == 1
    receive_ns, target_ns, binds, retried = observations[0]
    assert target_ns - receive_ns == 20_000_001
    assert retried and binds == 0
    assert not (tmp_path / 'b1_transition_committed.jsonl').exists()
    worker = [json.loads(line) for line in (tmp_path / 'worker-events.jsonl').read_text().splitlines()]
    requests = [row for row in worker if row['event'] == 'CONTROL_REQUEST']
    bind = [row for row in requests if row['facts']['operation'] == Control.Request.OP_BIND_PENDING_STEP]
    inhibit = [row for row in requests if row['facts']['operation'] == Control.Request.OP_INHIBIT]
    assert len(bind) == len(inhibit) == 1
    assert target_ns < bind[0]['collected_ns'] < inhibit[0]['collected_ns']
    trace = json.loads((tmp_path / 'native-gate-trace.json').read_text())
    assert any(row[0] == 'bind' and row[3] for row in trace)
    assert any(row[0] == 'inhibit' and row[2:] == [1, 1, 0] for row in trace)
