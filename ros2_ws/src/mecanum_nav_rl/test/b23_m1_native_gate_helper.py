"""Bridge offline thử nghiệm tới ReceiptGate C++; không là plugin Gazebo."""
import ctypes as C
import os
from pathlib import Path

class NativeGate:
    def __init__(self):
        default = Path(__file__).resolve().parents[4] / '_b23/m1/receipt-gate-bridge.so'
        self.lib = C.CDLL(os.environ.get('M1_GATE_LIBRARY', str(default)))
        lib = self.lib
        try:
            version = lib.m1_gate_abi_version
        except AttributeError as error:
            raise RuntimeError('Bridge ABI cũ; build lại C ABI test theo report M1') from error
        version.restype = C.c_int
        if version() != 2:
            raise RuntimeError('Bridge ABI không khớp; build lại C ABI test theo report M1')
        lib.m1_gate_create.restype = C.c_void_p
        lib.m1_gate_destroy.argtypes = [C.c_void_p]
        lib.m1_gate_enqueue.argtypes = [C.c_void_p, C.c_char_p, C.c_char_p, C.c_char_p,
            C.c_uint8, C.c_uint64, C.c_uint64, C.c_uint64, C.c_uint64,
            C.c_uint32, C.c_uint32, C.c_uint32, C.c_int64, C.c_int64, C.c_uint64,
            C.c_char_p, C.c_double, C.c_double, C.c_double, C.c_double, C.c_double, C.c_double]
        lib.m1_gate_enqueue.restype = C.c_int
        lib.m1_gate_consume.argtypes = [C.c_void_p, C.c_int64, C.c_int64, C.POINTER(C.c_uint64)]
        lib.m1_gate_consume.restype = C.c_int
        lib.m1_gate_bind.argtypes = [C.c_void_p, C.c_uint64, C.c_char_p, C.c_int64, C.c_int64, C.c_int64]
        lib.m1_gate_bind.restype = C.c_int
        lib.m1_gate_admit.argtypes = [C.c_void_p, C.POINTER(C.c_uint8), C.c_int64, C.c_int64]
        lib.m1_gate_admit.restype = C.c_int
        lib.m1_gate_inhibit.argtypes = [C.c_void_p]
        for name in ('m1_gate_faulted', 'm1_gate_empty', 'm1_gate_pending'):
            getattr(lib, name).argtypes = [C.c_void_p]
            getattr(lib, name).restype = C.c_int
        lib.m1_gate_watchdog.argtypes = [C.c_void_p, C.c_int64]
        lib.m1_gate_watchdog.restype = C.c_int
        lib.m1_gate_reason.argtypes = [C.c_void_p]
        lib.m1_gate_reason.restype = C.c_char_p
        self.ptr = lib.m1_gate_create()
        assert self.ptr
        self.trace = []
    def close(self):
        if self.ptr:
            self.lib.m1_gate_destroy(self.ptr)
            self.ptr = None
    def enqueue(self, msg, now, *, session='b23-test', config='a' * 64):
        # Receipt ROS không chứa session/config; fixture truyền riêng hai giá trị này.
        stamp = msg.header.stamp.sec * 1_000_000_000 + msg.header.stamp.nanosec
        t = msg.final_command
        okay = self.lib.m1_gate_enqueue(self.ptr, session.encode(), config.encode(),
            msg.header.frame_id.encode(), msg.source, msg.source_instance_id, msg.sequence,
            msg.final_publisher_instance_id, msg.final_publish_sequence, msg.episode_generation,
            msg.reset_epoch, msg.runtime_generation, stamp, now, msg.step_index,
            msg.transition_id.encode(), t.linear.x, t.linear.y, t.linear.z,
            t.angular.x, t.angular.y, t.angular.z)
        self.trace.append(('enqueue', now, msg.final_publish_sequence, msg.source, msg.sequence, okay,
                           msg.final_publisher_instance_id, stamp))
        return okay
    def consume(self, ros, steady):
        key = C.c_uint64()
        disposition = self.lib.m1_gate_consume(self.ptr, ros, steady, C.byref(key))
        self.trace.append(('consume', steady, disposition, key.value))
        return disposition, key.value
    def bind(self, step, transition, barrier, ros, steady):
        okay = self.lib.m1_gate_bind(self.ptr, step, transition.encode(), barrier, ros, steady)
        self.trace.append(('bind', steady, step, okay))
        return okay
    def admit(self, token, ros, steady):
        assert len(token) == 16
        raw = (C.c_uint8 * 16).from_buffer_copy(token)
        okay = self.lib.m1_gate_admit(self.ptr, raw, ros, steady)
        self.trace.append(('admit', steady, ros, token.hex(), okay))
        return okay
    def reason(self):
        return self.lib.m1_gate_reason(self.ptr).decode()
    def inhibit(self, steady):
        self.lib.m1_gate_inhibit(self.ptr)
        self.trace.append(('inhibit', steady, self.lib.m1_gate_faulted(self.ptr),
                           self.lib.m1_gate_empty(self.ptr), self.lib.m1_gate_pending(self.ptr)))
        assert self.lib.m1_gate_faulted(self.ptr)
        assert self.lib.m1_gate_empty(self.ptr)
