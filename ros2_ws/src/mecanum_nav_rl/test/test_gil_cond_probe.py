"""Kiểm observer GIL trên child Python do test sở hữu, không launch ROS graph."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import struct
import sys

import pytest

from mecanum_nav_rl.runtime_simulation.b23_runner import (
    gil_cond_probe_enabled, owned_role_environment, r01a_gil_cond_capture,
)
from mecanum_nav_rl.runtime_simulation.gil_cond_probe import (
    CAPACITY, SLOTS, SOURCE_RELATIVE, validate_probe_binding,
)
from mecanum_nav_rl.runtime_simulation.gil_mutex_decode import (
    ELF_SHA256, summarize_mutex_intervals,
)


def test_mutex_decoder_preserves_unknown_boundaries_and_rejects_loss():
    rows = [(10, 0x5fbb64, 123, 1, 1, 2, 7, 1, 0, 1),
            (12, 0x5fbc7c, 123, 1, 3, 4, 7, 2, 1, 1),
            (20, 0x5fc0a5, 123, 1, 8, 9, 7, 1, 1, 1),
            (22, 0x5fc0cd, 123, 1, 10, 11, 7, 2, 0, 1)]
    def summary(items, *, loss=False, elf=ELF_SHA256):
        return summarize_mutex_intervals(items, elf_sha=elf, loss=loss, window=(1, 30))
    assert summary(rows)['intervals'] == [(1, 7, 12, 20, 4, 6)]
    assert summary(rows[:2])['intervals'] == []
    assert summary(rows[2:])['intervals'] == []
    assert summary(rows, loss=True)['status'] == 'UNKNOWN'
    assert summary(rows, elf='other')['status'] == 'UNKNOWN'
    assert summary(rows[:2]+[(20, 0x5fc0a5, 123, 2, 8, 9, 7, 1, 1, 1)])['status'] == 'UNKNOWN'
    assert summary(rows[:2]+[(20, 0x5fc0a5, 123, 1, 2, 3, 7, 1, 1, 1)])['status'] == 'UNKNOWN'
    assert summary(rows[:2]+[(20, 0x5fc0a5, 123, 1, 8, 9, 7, 1, 0, 1)])['status'] == 'UNKNOWN'
    assert summary(rows[:2]+[(12, 0x5fbd33, 123, 2, 8, 9, 8, 3, 1, 1)])['status'] == 'UNKNOWN'
    assert summary(rows[:2]+[(15, 0x123, 123, 1, 8, 9, 7, 2, 1, 1)])['status'] == 'UNKNOWN'
    assert summary(rows[:2]+[(20, 0x5fc0a5, 123, 1, 8, 9, 7, 1, 1, 2)])['status'] == 'UNKNOWN'
    assert summary([])['status'] == 'UNKNOWN'
    assert summary(rows+[(25, 0x5fc0a5, 123, 1, 12, 13, 7, 1, 1, 1)])['status'] == 'UNKNOWN'
    assert summary([(10, 0x5fc0a5, 123, 1, 1, 2, 7, 1, 1, 1),
                    (11, 0x5fc0a5, 123, 1, 3, 4, 7, 1, 1, 1)])['status'] == 'UNKNOWN'
    different_lifetimes = rows+[(23, 0x5fbd33, 123, 2, 12, 13, 8, 3, 1, 1),
                                (24, 0x5fbd33, 123, 3, 14, 15, 8, 3, 1, 1)]
    assert summary(different_lifetimes)['status'] == 'observed_lower_bounds'


def test_real_mutex_probe_overflow_keeps_raw_and_reports_capacity(tmp_path):
    source = Path(__file__).resolve().parents[1]/'mecanum_nav_rl/runtime_simulation/gil_cond_probe.c'
    library = tmp_path/'small.so'
    subprocess.run(['gcc', '-shared', '-fPIC', '-O2', '-Wall', '-Wextra', '-Werror',
        '-DMUTEX_CAPACITY=4', '-I/usr/include/python3.12', '-o', str(library),
        str(source), '-ldl', '-pthread'], check=True, timeout=30, capture_output=True)
    script = r'''
import ctypes,sys,threading
p=ctypes.PyDLL(sys.argv[1]); assert p.b23_probe_configure()==0
assert p.b23_probe_start()==0
def work():
    for _ in range(2000): pass
t=threading.Thread(target=work); t.start(); t.join()
p.b23_probe_disarm(); p.b23_probe_write.argtypes=[ctypes.c_char_p]
assert p.b23_probe_write(sys.argv[2].encode())==0
'''
    env = dict(os.environ, LD_PRELOAD=str(library))
    artifact = tmp_path/'small.bin'
    subprocess.run([sys.executable, '-c', script, str(library), str(artifact)],
        env=env, check=True, timeout=30, capture_output=True, text=True)
    raw = artifact.read_bytes()
    offset = 56 + SLOTS*(16 + CAPACITY*64)
    magic, version, capacity, count, dropped, incomplete = struct.unpack_from('=6I', raw, offset)
    assert (magic, version, capacity, count) == (0x42324d58, 1, 4, 4)
    assert dropped > 0 and incomplete == 0


def test_mutex_probe_export_marks_writer_inflight_and_closes_gate(tmp_path):
    source = Path(__file__).resolve().parents[1]/'mecanum_nav_rl/runtime_simulation/gil_cond_probe.c'
    library = tmp_path/'testing.so'
    subprocess.run(['gcc', '-shared', '-fPIC', '-O2', '-Wall', '-Wextra', '-Werror',
        '-DB23_PROBE_TESTING', '-I/usr/include/python3.12', '-o', str(library),
        str(source), '-ldl', '-pthread'], check=True, timeout=30, capture_output=True)
    script = r'''
import ctypes,sys
p=ctypes.PyDLL(sys.argv[1]); assert p.b23_probe_configure()==0
assert p.b23_probe_start()==0 and p.b23_probe_test_mutex_errno()==0
assert p.b23_probe_test_mutex_enter()==0
p.b23_probe_disarm(); assert p.b23_probe_test_mutex_enter()==-1
assert p.b23_probe_test_unlock_error()==1
p.b23_probe_write.argtypes=[ctypes.c_char_p]; assert p.b23_probe_write(sys.argv[2].encode())==0
p.b23_probe_test_mutex_leave()
'''
    artifact = tmp_path/'inflight.bin'
    subprocess.run([sys.executable, '-c', script, str(library), str(artifact)],
        env=dict(os.environ, LD_PRELOAD=str(library)), check=True, timeout=30,
        capture_output=True, text=True)
    offset = 56 + SLOTS*(16 + CAPACITY*64)
    raw = artifact.read_bytes()
    assert struct.unpack_from('=8I3Q', raw)[4] == 1
    assert struct.unpack_from('=6I', raw, offset)[-1] == 1


def test_probe_scope_and_worker_only_environment():
    pin = {'binding_path':'/tmp/binding', 'binding_sha256':'a'*64, 'library':'/tmp/probe.so'}
    packet = {'case':'R01a', 'gil_cond_probe':pin}
    assert gil_cond_probe_enabled(packet)
    assert owned_role_environment({'HOME':'/home/hazan'}, packet, 'worker')['LD_PRELOAD'] == '/tmp/probe.so'
    assert 'LD_PRELOAD' not in owned_role_environment({'HOME':'/home/hazan'}, packet, 'final')
    assert 'LD_PRELOAD' not in owned_role_environment({'HOME':'/home/hazan'}, {'case':'R01a'}, 'worker')
    for invalid in ({**packet, 'case':'R01b'}, {**packet, 'clock_catchup_probe':True},
                    {**packet, 'oracle_lock_attribution':True}, {**packet, 'gil_cond_probe':True}):
        with pytest.raises(ValueError):
            gil_cond_probe_enabled(invalid)
    with pytest.raises(ValueError):
        owned_role_environment({'LD_PRELOAD':'/tmp/existing'}, packet, 'worker')


def test_capture_preserves_primary_exception_and_records_stop_error():
    class Probe:
        def start(self): pass
        def stop(self): raise RuntimeError('probe stop')
    class IO:
        _gil_cond_probe = Probe()
    io = IO()
    with pytest.raises(ValueError, match='original'):
        with r01a_gil_cond_capture(io):
            raise ValueError('original')
    assert 'probe stop' in io._gil_cond_probe_stop_error


def test_binding_pins_candidate_elf_headers_and_tamper(tmp_path):
    repo = tmp_path/'repo'
    source = repo/SOURCE_RELATIVE
    source.parent.mkdir(parents=True)
    source.write_text('source')
    library = tmp_path/'probe.so'
    library.write_bytes(b'probe')
    python = Path(sys.executable).resolve(strict=True)
    libc = Path('/lib/x86_64-linux-gnu/libc.so.6').resolve(strict=True)
    compiler = Path('/usr/bin/gcc').resolve(strict=True)
    header = Path('/usr/include/python3.12/internal/pycore_interp.h').resolve(strict=True)
    inputs = [source.resolve(), library.resolve(), python, libc, header, compiler]
    binding = {'schema':'b23_gil_cond_binding/v2', 'source':str(source.resolve()),
        'library':str(library.resolve()), 'python_elf':str(python), 'libc':str(libc),
        'window_ns':3_000_000_000, 'slots':SLOTS, 'capacity':CAPACITY, 'mutex_capacity':32768,
        'compiler':str(compiler), 'compile_argv':[str(compiler),'-shared','-fPIC','-O2',
            '-Wall','-Wextra','-Werror','-I/usr/include/python3.12','-o',str(library.resolve()),
            str(source.resolve()),'-ldl','-pthread'], 'compiler_version':'fixture',
        'input_sha256':{str(p):hashlib.sha256(p.read_bytes()).hexdigest() for p in inputs}}
    path = tmp_path/'binding.json'
    path.write_text(json.dumps(binding))
    assert validate_probe_binding(path, repo=repo, python_binary=python)[0] == binding
    invalid_library = tmp_path/'probe bad.so'
    invalid_library.write_bytes(b'probe')
    path.write_text(json.dumps({**binding, 'library':str(invalid_library)}))
    with pytest.raises(ValueError, match='LD_PRELOAD'):
        validate_probe_binding(path, repo=repo, python_binary=python)
    path.write_text(json.dumps(binding))
    library.write_bytes(b'changed')
    with pytest.raises(ValueError, match='input changed'):
        validate_probe_binding(path, repo=repo, python_binary=python)


@pytest.mark.parametrize('missing', [False, True])
def test_real_preloaded_probe_registration_window_and_export(tmp_path, missing):
    source = Path(__file__).resolve().parents[1]/'mecanum_nav_rl/runtime_simulation/gil_cond_probe.c'
    library = tmp_path/'probe.so'
    subprocess.run(['gcc','-shared','-fPIC','-O2','-Wall','-Wextra','-Werror',
        '-I/usr/include/python3.12','-o',str(library),str(source),'-ldl','-pthread'],
        check=True, timeout=30, capture_output=True)
    script = r'''
import binascii,json,sys,threading
from mecanum_nav_rl.runtime_simulation.gil_cond_probe import GilCondProbe
sys.setswitchinterval(.001)
probe=GilCondProbe(library=sys.argv[1]); ready=threading.Barrier(3); go=threading.Event(); tids=[]
def quiet():
    probe.register_thread(); tids.append(threading.get_native_id())
q=threading.Thread(target=quiet); q.start(); q.join()
def target():
    probe.register_thread(); tids.append(threading.get_native_id()); ready.wait(); go.wait()
    for _ in range(3): binascii.b2a_base64(b'x'*(8*1024*1024))
a=threading.Thread(target=target); b=threading.Thread(target=target)
a.start(); b.start(); ready.wait(); probe.start(); go.set(); a.join(); b.join(); probe.stop()
expected=[threading.get_native_id(),*tids]
if sys.argv[3]=='1': expected.append(999999999)
report=probe.export(sys.argv[2],expected_tids=expected)
print(json.dumps({'report':report, 'quiet_tid':tids[0]}))
'''
    env = dict(os.environ)
    env['LD_PRELOAD'] = str(library)
    result = subprocess.run([sys.executable,'-c',script,str(library),str(tmp_path/'trace.bin'),str(int(missing))],
        env=env, check=True, timeout=30, capture_output=True, text=True)
    decoded = json.loads(result.stdout)
    report = decoded['report']
    assert report['window']['deadline_ns']-report['window']['start_ns'] == 3_000_000_000
    assert report['actual_stop_monotonic_ns'] >= report['window']['end_ns']
    assert report['sha256'] == hashlib.sha256((tmp_path/'trace.bin').read_bytes()).hexdigest()
    assert len(report['registered_tids']) == 4
    assert report['error'] == ('incomplete' if missing else None)
    assert report['missing_tids'] == ([999999999] if missing else [])
    assert report['mutex']['count'] > 0
    assert report['mutex']['dropped'] == report['mutex']['incomplete'] == 0
    assert report['mutex']['status'] == 'observed_lower_bounds'
    assert report['mutex']['intervals']
    raw = (tmp_path/'trace.bin').read_bytes()
    rows = []
    quiet_seen = False
    for i in range(SLOTS):
        offset = 56 + i*(16 + CAPACITY*64)
        tid, count, dropped, registered = struct.unpack_from('=iIII', raw, offset)
        assert dropped == 0
        if registered:
            if tid == decoded['quiet_tid']:
                assert count == 0
                quiet_seen = True
            for j in range(count):
                start, end, cpu_start, cpu_end, caller, cond, row_tid, result, kind, ready = struct.unpack_from(
                    '=QQQQQQiiii', raw, offset+16+j*64)
                assert ready == 1 and row_tid == tid and caller != 0
                assert report['window']['start_ns'] <= start < report['window']['deadline_ns']
                assert end >= start and cpu_end >= cpu_start and result in (0, 110)
                assert cond == (report['gil_cond'] if kind == 1 else report['switch_cond'])
                assert kind in (1, 2)
                rows.append((tid, kind))
    assert quiet_seen and rows, 'fixture phải phân biệt 0 wait và condition wait thật'


def test_probe_forced_capacity_registration_and_errno(tmp_path):
    source = Path(__file__).resolve().parents[1]/'mecanum_nav_rl/runtime_simulation/gil_cond_probe.c'
    library = tmp_path/'probe-test.so'
    subprocess.run(['gcc','-shared','-fPIC','-O2','-Wall','-Wextra','-Werror',
        '-DB23_PROBE_TESTING','-DSLOTS=1','-DCAPACITY=4','-I/usr/include/python3.12',
        '-o',str(library),str(source),'-ldl','-pthread'],check=True,timeout=30,capture_output=True)
    script = r'''
import ctypes,os,struct,sys,threading
p=ctypes.PyDLL(None);p.b23_probe_write.argtypes=[ctypes.c_char_p]
assert p.b23_probe_configure()==0 and p.b23_probe_enable_thread()==0 and p.b23_probe_start()==0
assert p.b23_probe_test_errno(0)==0
for _ in range(9): assert p.b23_probe_test_errno(1)==0
results=[]
t=threading.Thread(target=lambda:results.append(p.b23_probe_enable_thread()));t.start();t.join()
assert results==[-1]
before=p.b23_probe_test_dropped();p.b23_probe_test_expire();assert p.b23_probe_test_errno(1)==0
assert p.b23_probe_test_dropped()==before
p.b23_probe_disarm();assert p.b23_probe_start()==-1 and p.b23_probe_configure()==-1
assert p.b23_probe_write(os.fsencode(sys.argv[1]))==0
b=open(sys.argv[1],'rb').read();header=struct.unpack_from('=8I3Q',b);slot=struct.unpack_from('=iIII',b,56)
assert header[3]==1 and slot[1]==4 and slot[2]>=5 and slot[3]==1
print('capacity, registration, errno and one-shot verified')
'''
    env = dict(os.environ, LD_PRELOAD=str(library))
    subprocess.run([sys.executable,'-c',script,str(tmp_path/'trace.bin')],env=env,
        check=True,timeout=30,capture_output=True,text=True)


def test_probe_snapshot_never_reads_incomplete_record(tmp_path):
    source = Path(__file__).resolve().parents[1]/'mecanum_nav_rl/runtime_simulation/gil_cond_probe.c'
    library = tmp_path/'probe-test.so'
    subprocess.run(['gcc','-shared','-fPIC','-O2','-Wall','-Wextra','-Werror',
        '-DB23_PROBE_TESTING','-I/usr/include/python3.12','-o',str(library),str(source),'-ldl','-pthread'],
        check=True,timeout=30,capture_output=True)
    script = r'''
import ctypes,os,struct,sys,threading,time
p=ctypes.PyDLL(None);c=ctypes.CDLL(None);p.b23_probe_write.argtypes=[ctypes.c_char_p]
assert p.b23_probe_configure()==0 and p.b23_probe_start()==0
def work():
    assert p.b23_probe_enable_thread()==0
    c.b23_probe_test_hold()
t=threading.Thread(target=work);t.start();deadline=time.monotonic()+1
while p.b23_probe_test_inflight()==0 and time.monotonic()<deadline:time.sleep(.001)
assert p.b23_probe_test_inflight()>0
p.b23_probe_disarm();assert p.b23_probe_write(os.fsencode(sys.argv[1]))==0
t.join(1);assert not t.is_alive()
b=open(sys.argv[1],'rb').read();header=struct.unpack_from('=8I3Q',b)
assert header[2]>0 and header[5]>0 and b[72:136]==bytes(64)
'''
    env = dict(os.environ, LD_PRELOAD=str(library))
    subprocess.run([sys.executable,'-c',script,str(tmp_path/'trace.bin')],env=env,
        check=True,timeout=30,capture_output=True,text=True)


def test_gil_probe_incomplete_cleanup_keeps_original_pump_error(tmp_path):
    import asyncio
    from types import SimpleNamespace
    from mecanum_nav_rl.runtime_simulation.b23_runner import TrainingWorkerIO
    class Gate:
        def set_policy_hold(self, value): pass
        def set_stream_enabled(self, value): pass
    class Ingress:
        def inhibit(self): pass
        def pause_admission_publication(self): pass
    class Control:
        owned_calls = []
        async def inhibit(self, *, deadline_ns): await asyncio.sleep(0)
        def cancel_pending_calls(self): pass
    class Thread:
        native_id = 42
        def is_alive(self): return False
    class Probe:
        def export(self, path, *, expected_tids):
            path.write_bytes(b'partial trace retained')
            return {'error':'incomplete', 'missing_tids':[42], 'sha256':'a'*64}
    async def broken_pump():
        raise RuntimeError('original pump failure')
    async def exercise():
        io = TrainingWorkerIO.__new__(TrainingWorkerIO)
        io._lock_attribution = False
        io._gil_cond_probe = Probe()
        io._gil_cond_main_tid = 1
        io.oracle_executor_thread = Thread()
        io.backend_status_executor_thread = Thread()
        io.safety = SimpleNamespace(local_training=Gate())
        io.ingress = Ingress()
        io.subscriptions = []
        io.pump_task = asyncio.create_task(broken_pump())
        io.calls = []
        io.control = Control()
        io._r07b_cleanup_control = None
        io.now = lambda: 100
        io.close_context = lambda: []
        io._stop_worker_executor_thread = lambda **kwargs: True
        io.emit = lambda *args: None
        io.descriptor = {'run_id':'run','session_id':'session','invocation_id':'inv','run_root':str(tmp_path)}
        assert not await io.stop(deadline_ns=1_000_000_000)
        assert any('original pump failure' in error for error in io.cleanup_errors)
        assert 'gil_cond_probe_incomplete:incomplete' in io.cleanup_errors
    asyncio.run(exercise())
    assert json.loads((tmp_path/'gil-cond-probe.json').read_text())['missing_tids'] == [42]
    assert (tmp_path/'gil-cond-probe.bin').read_bytes() == b'partial trace retained'
