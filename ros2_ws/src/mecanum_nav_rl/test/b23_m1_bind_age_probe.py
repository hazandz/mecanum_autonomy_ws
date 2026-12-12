"""Biên freshness closure BIND: cùng steady clock với fixture policy."""
import importlib.util
from pathlib import Path

import pytest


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
