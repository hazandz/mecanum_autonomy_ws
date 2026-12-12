import importlib.util
import json
import os
from pathlib import Path
import pytest

path = Path(__file__).with_name('b23_m1_policy_matrix_probe.py')
spec = importlib.util.spec_from_file_location('m1_matrix_proxy_experiment', path)
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)

@pytest.mark.parametrize('delay,final', [(0,0),(0,10),(1,-10),(1,0),(1,10),(2,-10),(2,0),(2,10)])
def test_group(tmp_path, monkeypatch, delay, final):
    assert os.environ.get('M1_BACKEND_SPLIT') == '1'
    assert os.environ.get('M1_NATIVE_GATE') == '1'
    assert os.environ.get('M1_TRACE_TIMEOUT') == '1'
    name = f'mx_0_{delay}_0_{final}'
    m.test_m1_real_policy_step_one_virtual_schedule(tmp_path, monkeypatch, name)
    rows = [json.loads(line) for line in (tmp_path/'worker-events.jsonl').read_text().splitlines()]
    timeout = next(row['facts'] for row in rows if row['event']=='POLICY_STEP_BIND_WINDOW_ALIGNMENT_TIMED_OUT')
    native = [json.loads(line) for line in (tmp_path/'native-events.jsonl').read_text().splitlines()]
    trace = json.loads((tmp_path/'fixture-clock-trace.json').read_text())
    eligible = m._observed_pause_candidates(trace, native, target_cutoff_ns=timeout['target_cutoff_ns'], baseline_sequence=timeout['baseline_publish_sequence'])
    assert m.MATRIX_OUTCOMES[-1][0] == name
    assert m.MATRIX_OUTCOMES[-1][1].startswith(
        'TimeoutError:post-cutoff native SAFE_STOP ingress with POLICY bind window')
    assert not eligible
    print('PROXY_GROUP', name, 'observed_candidates', len(eligible), 'pause', sum(row[0]=='pause_before_yield' for row in trace), 'first', eligible[:1])
