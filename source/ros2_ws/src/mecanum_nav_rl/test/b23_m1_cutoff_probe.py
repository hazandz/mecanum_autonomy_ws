"""Quan sát bounded seam B1 cutoff trên ba lịch holdout M1."""
import importlib.util
import json
from pathlib import Path

import pytest
from mecanum_nav_rl.runtime_simulation.local_training_coordinator import B1SnapshotPending, LocalTrainingB1Adapter
from mecanum_nav_rl.runtime_simulation.local_training_ingress import stamp_ns
from mecanum_nav_rl_interfaces.msg import SimulationContactState
from rclpy.serialization import deserialize_message

spec = importlib.util.spec_from_file_location(
    'm1_direct_holdout_probe', Path(__file__).with_name('b23_m1_direct_holdout_probe.py'))
holdout = importlib.util.module_from_spec(spec)
spec.loader.exec_module(holdout)


@pytest.mark.parametrize('phase', [5, 15, 25])
def test_b1_cutoff_sample(tmp_path, monkeypatch, phase):
    original = LocalTrainingB1Adapter._prove_application
    observations, seen = [], set()
    count = [0]
    dropped = [0]
    def inspect(self, receipt, cutoff_ns):
        count[0] += 1
        raw = self.ingress._application_bytes.get(receipt.final_publish_sequence)
        applied = None if raw is None else stamp_ns(
            deserialize_message(raw, SimulationContactState).applied_sim_stamp)
        try:
            result = original(self, receipt, cutoff_ns)
        except B1SnapshotPending:
            outcome = 'pending'
            raise
        except Exception:
            outcome = 'error'
            raise
        else:
            outcome = 'proven'
            return result
        finally:
            key = (str(receipt.source), receipt.final_publish_sequence,
                   receipt.publish_stamp_ns, cutoff_ns, applied, outcome)
            if key not in seen:
                if len(observations) < 32:
                    seen.add(key)
                    observations.append(key)
                else:
                    dropped[0] += 1
    monkeypatch.setattr(LocalTrainingB1Adapter, '_prove_application', inspect)
    holdout.test_zero_delay_holdout_direct_callback(tmp_path, monkeypatch, phase)
    (tmp_path / 'm1-cutoff-sample.json').write_text(json.dumps(
        {'phase': phase, 'attempts': count[0], 'dropped_observations': dropped[0],
         'observations': observations}, indent=2))
    assert observations and dropped[0] == 0
    # Assertion hậu kiểm các mốc đã quan sát, không là oracle dự báo.
    if phase == 15:
        assert any(row[0] == 'ReceiptSource.POLICY' and row[2:] == (
            1_185_000_000, 1_205_000_000, 1_195_000_000, 'proven') for row in observations)
    else:
        assert any(row[0] == 'ReceiptSource.POLICY' and row[2:] == (
            1_205_000_000, 1_205_000_000, 1_215_000_000, 'pending') for row in observations)
