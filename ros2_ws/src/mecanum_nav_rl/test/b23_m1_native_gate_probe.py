"""Probe offline tường minh: policy_step Python cùng ReceiptGate C++ thật.

Build bridge vào _b23/m1 trước khi gọi pytest trên file này. Transport,
physics, ACK và observation0 vẫn thuộc fixture; không phải Gazebo runtime.
"""
import importlib.util
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location(
    "m1_policy_chain", Path(__file__).with_name("test_b23_m1_policy_chain.py"))
chain = importlib.util.module_from_spec(spec)
spec.loader.exec_module(chain)


@pytest.mark.parametrize('scenario', ['native_gate_normal', 'native_gate_early', 'native_gate_bad_token', 'native_gate_missing_application', 'native_gate_duplicate', 'native_gate_conflict', 'native_gate_wrong_source_sequence', 'native_gate_cancel_late_ack', 'native_gate_zero_superseded'])
def test_native_gate_policy_chain(tmp_path, monkeypatch, scenario):
    chain.test_m1_real_policy_step_one_virtual_schedule(tmp_path, monkeypatch, scenario)
