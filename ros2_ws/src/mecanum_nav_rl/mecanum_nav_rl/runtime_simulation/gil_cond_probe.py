"""Probe chẩn đoán GIL có giới hạn, chỉ được bật bằng packet R01a đã pin."""
from __future__ import annotations

import ctypes
import hashlib
import json
import os
import struct
import time
from pathlib import Path

SOURCE_RELATIVE = 'ros2_ws/src/mecanum_nav_rl/mecanum_nav_rl/runtime_simulation/gil_cond_probe.c'
HEADER = struct.Struct('=8I3Q')
SLOT_HEADER = struct.Struct('=iIII')
ROW_SIZE = 64
SLOTS = 4
CAPACITY = 8192


def validate_probe_binding(path, *, repo, python_binary):
    """Kiểm nguồn, ELF, thư viện và mọi header đã ghi trong provenance."""
    binding_path = Path(path).resolve(strict=True)
    binding = json.loads(binding_path.read_bytes())
    if binding.get('schema') != 'b23_gil_cond_binding/v1':
        raise ValueError('invalid GIL probe binding schema')
    files = binding.get('input_sha256')
    if not isinstance(files, dict) or not files:
        raise ValueError('GIL probe binding lacks inputs')
    source = str((Path(repo)/SOURCE_RELATIVE).resolve(strict=True))
    python = str(Path(python_binary).resolve(strict=True))
    library = str(Path(binding['library']).resolve(strict=True))
    if ':' in library or any(char.isspace() for char in library):
        raise ValueError('GIL probe library path cannot be encoded safely in LD_PRELOAD')
    compiler = str(Path(binding['compiler']).resolve(strict=True))
    if (binding.get('source') != source or binding.get('python_elf') != python
            or binding.get('library') != library):
        raise ValueError('GIL probe source/Python does not match candidate')
    expected_argv = [compiler, '-shared', '-fPIC', '-O2', '-Wall', '-Wextra', '-Werror',
        '-I/usr/include/python3.12', '-o', library, source, '-ldl', '-pthread']
    if (binding.get('compiler') != compiler or binding.get('compile_argv') != expected_argv
            or not isinstance(binding.get('compiler_version'), str) or not binding['compiler_version']):
        raise ValueError('GIL probe compile provenance missing')
    if binding.get('window_ns') != 3_000_000_000 or binding.get('slots') != SLOTS or binding.get('capacity') != CAPACITY:
        raise ValueError('GIL probe limits mismatch')
    if not all(name in files for name in (source, python, library, compiler, binding.get('libc', ''))):
        raise ValueError('GIL probe required input missing')
    headers = [name for name in files if name.startswith('/usr/include/python3.12/')]
    if not any(name.endswith('/internal/pycore_interp.h') for name in headers):
        raise ValueError('GIL probe Python headers missing')
    for filename, digest in files.items():
        if str(Path(filename).resolve(strict=True)) != filename:
            raise ValueError('GIL probe input path not canonical')
        if hashlib.sha256(Path(filename).read_bytes()).hexdigest() != digest:
            raise ValueError('GIL probe input changed: '+filename)
    return binding, binding_path


class GilCondProbe:
    """Quản lý C observer, chỉ export khi worker đã join hai executor."""
    def __init__(self, *, library):
        library = str(Path(library).resolve(strict=True))
        mappings = Path('/proc/self/maps').read_text().splitlines()
        if not any(line.endswith(' '+library) for line in mappings):
            raise RuntimeError('GIL probe library not preloaded in worker')
        self.api = ctypes.PyDLL(library)
        self.api.b23_probe_configure.restype = ctypes.c_int
        self.api.b23_probe_enable_thread.restype = ctypes.c_int
        self.api.b23_probe_start.restype = ctypes.c_int
        self.api.b23_probe_write.argtypes = [ctypes.c_char_p]
        self.api.b23_probe_write.restype = ctypes.c_int
        self.api.b23_probe_gil_cond.restype = ctypes.c_void_p
        self.api.b23_probe_switch_cond.restype = ctypes.c_void_p
        if self.api.b23_probe_configure() != 0:
            raise RuntimeError('GIL probe configuration failed')
        self.gil_cond = self.api.b23_probe_gil_cond()
        self.switch_cond = self.api.b23_probe_switch_cond()
        if not self.gil_cond or not self.switch_cond or self.gil_cond == self.switch_cond:
            raise RuntimeError('GIL probe condition identity invalid')
        self.actual_stop_ns = None
        self.register_thread()

    def register_thread(self):
        if self.api.b23_probe_enable_thread() != 0:
            raise RuntimeError('GIL probe thread registration failed')

    def start(self):
        if self.api.b23_probe_start() != 0:
            raise RuntimeError('GIL probe start failed')

    def stop(self):
        self.api.b23_probe_disarm()
        if self.actual_stop_ns is None:
            self.actual_stop_ns = time.monotonic_ns()

    def export(self, path, *, expected_tids):
        path = Path(path)
        self.stop()
        if self.api.b23_probe_write(os.fsencode(path)) != 0:
            raise RuntimeError('GIL probe export failed')
        raw = path.read_bytes()
        report = {'sha256':hashlib.sha256(raw).hexdigest(), 'size':len(raw),
            'actual_stop_monotonic_ns':self.actual_stop_ns,
            'gil_cond':self.gil_cond, 'switch_cond':self.switch_cond}
        if len(raw) != HEADER.size + SLOTS*(SLOT_HEADER.size + CAPACITY*ROW_SIZE):
            return {**report, 'error':'artifact_size_mismatch'}
        magic, version, inflight, unregistered, metadata_errors, incomplete, slots, capacity, start, end, deadline = HEADER.unpack_from(raw)
        if (magic, version, slots, capacity) != (0x42323347, 1, SLOTS, CAPACITY):
            return {**report, 'error':'artifact_abi_mismatch'}
        if not start or not start <= end <= deadline or deadline-start != 3_000_000_000:
            return {**report, 'error':'window_invalid'}
        registered, dropped = [], 0
        for i in range(SLOTS):
            offset = HEADER.size + i*(SLOT_HEADER.size + CAPACITY*ROW_SIZE)
            tid, count, lost, present = SLOT_HEADER.unpack_from(raw, offset)
            if present:
                registered.append(tid)
                dropped += lost
                if count > CAPACITY:
                    return {**report, 'error':'slot_count_invalid'}
        missing = sorted(set(expected_tids)-set(registered))
        return {**report,
            'window':{'start_ns':start, 'end_ns':end, 'deadline_ns':deadline},
            'registered_tids':registered,
            'inflight':inflight, 'unregistered':unregistered, 'metadata_errors':metadata_errors,
            'incomplete':incomplete, 'dropped':dropped, 'missing_tids':missing,
            'error':('incomplete' if inflight or unregistered or metadata_errors or incomplete or dropped or missing else None)}
