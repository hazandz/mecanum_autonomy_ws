"""Evidence giới hạn cho khóa ingress khi được bật; không dùng quyết định Safety."""
import sys
import threading
import time


class BoundedIngressLock:
    """Đo RLock trong cửa sổ reset R01a đầu tiên khi packet cho phép.

    Đầu mút nằm trong outer hold. Khoảng thiếu, bị cắt hoặc qua biên là UNKNOWN.
    """
    def __init__(self, *, slot_count=16, rows_per_slot=512):
        self._raw = threading.RLock()
        self._local = threading.local()
        self._slots = [{'tid':None, 'rows':[], 'dropped':0,
            'application_notify_rows':[], 'application_notify_dropped':0} for _ in range(slot_count)]
        self._free = list(range(slot_count))
        self._rows_per_slot = rows_per_slot
        self._window = None
        self._expired = False
        self._unregistered_acquisitions = 0
        self._boundary_acquisitions = 0
        self._nested_unobserved = 0
        self._metadata_errors = False

    def open_window(self, *, limit_ns=3_000_000_000):
        start = time.monotonic_ns()
        self._window = {'start_ns':start, 'deadline_ns':start+limit_ns, 'end_ns':None}

    def close_window(self):
        if self._window is not None and self._window['end_ns'] is None:
            self._window['end_ns'] = min(time.monotonic_ns(), self._window['deadline_ns'])

    def _frame_identity(self, frame):
        try:
            code = frame.f_code
            identity = {'file':code.co_filename.rsplit('/', 1)[-1],
                'function':code.co_name, 'line':frame.f_lineno}
            if code.co_name == '_timed_ingress_lock':
                section = frame.f_locals.get('section')
                if isinstance(section, str):
                    identity['section'] = section[:64]
                sample = frame.f_locals.get('identity')
                if isinstance(sample, dict):
                    for key in ('sample_sequence', 'source_stamp_ns', 'stamp_ns'):
                        value = sample.get(key)
                        if type(value) is int:
                            identity[key] = value
            elif code.co_name == 'on_ground_truth':
                msg = frame.f_locals.get('msg')
                stamp = getattr(getattr(msg, 'header', None), 'stamp', None)
                sec, nsec = getattr(stamp, 'sec', None), getattr(stamp, 'nanosec', None)
                if type(sec) is int and type(nsec) is int:
                    identity['source_stamp_ns'] = sec * 1_000_000_000 + nsec
            return identity
        except Exception:
            self._metadata_errors = True
            return {'function':'UNKNOWN'}

    def _acquire(self, args, kwargs):
        window = self._window
        capture = window is not None and window['end_ns'] is None and not self._expired
        cpu_before = before = None
        if capture:
            try:
                cpu_before = time.thread_time_ns()
                before = time.monotonic_ns()
                capture = before < window['deadline_ns']
                if not capture:
                    self._expired = True
            except Exception:
                self._metadata_errors = True
                capture = False
        result = self._raw.acquire(*args, **kwargs)
        if result:
            depth = None
            try:
                depth = getattr(self._local, 'depth', 0)
                self._local.depth = depth + 1
                if depth == 0:
                    self._local.entry = None
                    if capture:
                        acquired = time.monotonic_ns()
                        if (acquired < window['deadline_ns'] and
                                (window['end_ns'] is None or acquired < window['end_ns'])):
                            slot_index = getattr(self._local, 'slot_index', None)
                            if slot_index is None:
                                try:
                                    slot_index = self._free.pop()
                                    self._local.slot_index = slot_index
                                    self._slots[slot_index]['tid'] = threading.get_native_id()
                                except IndexError:
                                    self._unregistered_acquisitions += 1
                            if slot_index is not None:
                                try:
                                    frame = sys._getframe(2)
                                except Exception:
                                    frame = None
                                self._local.entry = [before, acquired, cpu_before,
                                    time.thread_time_ns(), self._frame_identity(frame), 0]
                        else:
                            self._boundary_acquisitions += 1
                elif getattr(self._local, 'entry', None) is not None:
                    self._local.entry[5] += 1
                elif capture:
                    self._nested_unobserved += 1
            except Exception:
                self._metadata_errors = True
            except BaseException:
                self._metadata_errors = True
                if depth is not None:
                    self._local.depth = depth
                self._raw.release()
                raise
        return result

    def acquire(self, *args, **kwargs):
        return self._acquire(args, kwargs)

    def release(self):
        depth = getattr(self._local, 'depth', 0)
        entry = getattr(self._local, 'entry', None) if depth == 1 else None
        end = cpu_end = None
        try:
            if entry is not None:
                end = time.monotonic_ns()
                cpu_end = time.thread_time_ns()
        except Exception:
            self._metadata_errors = True
        except BaseException:
            self._metadata_errors = True
            raise
        finally:
            self._raw.release()
            try:
                self._local.depth = max(0, depth-1)
                if depth == 1:
                    self._local.entry = None
                    if entry is not None and end is not None:
                        slot = self._slots[self._local.slot_index]
                        if len(slot['rows']) < self._rows_per_slot:
                            slot['rows'].append(tuple(entry)+(end, cpu_end))
                        else:
                            slot['dropped'] += 1
            except Exception:
                self._metadata_errors = True

    def __enter__(self):
        return self._acquire((), {})

    def __exit__(self, *args):
        self.release()

    def begin_application_notify(self):
        """Chỉ đo notification trong outer hold đã được ghi nhận."""
        try:
            window = self._window
            index = getattr(self._local, 'slot_index', None)
            if (window is None or window['end_ns'] is not None or index is None
                    or getattr(self._local, 'entry', None) is None):
                return None
            cpu = time.thread_time_ns()
            now = time.monotonic_ns()
            if now >= window['deadline_ns']:
                return None
            return index, now, cpu
        except Exception:
            self._metadata_errors = True
            return None

    def end_application_notify(self, started, *, publisher_id, sequence, received_ns, success):
        if started is None:
            return
        try:
            index, start, cpu_start = started
            end = time.monotonic_ns()
            cpu_end = time.thread_time_ns()
            window = self._window
            boundary = (window is None or end >= window['deadline_ns']
                or (window['end_ns'] is not None and end >= window['end_ns']))
            slot = self._slots[index]
            if len(slot['application_notify_rows']) >= self._rows_per_slot:
                slot['application_notify_dropped'] += 1
                return
            slot['application_notify_rows'].append({'started_ns':start, 'completed_ns':end,
                'thread_cpu_started_ns':cpu_start, 'thread_cpu_completed_ns':cpu_end,
                'publisher_id':publisher_id, 'sequence':sequence, 'received_ns':received_ns,
                'success':success, 'boundary':boundary})
        except Exception:
            self._metadata_errors = True

    def report(self):
        return {'schema':'b23_ingress_lock_probe/v1', 'window':self._window,
            'slot_count':len(self._slots), 'rows_per_slot':self._rows_per_slot,
            'unregistered_acquisitions':self._unregistered_acquisitions,
            'boundary_acquisitions':self._boundary_acquisitions,
            'nested_unobserved':self._nested_unobserved,
            'metadata_errors_possible':self._metadata_errors,
            'boundary_crossing_or_unrecorded':'UNKNOWN',
            'failed_nonblocking_acquisition':'UNKNOWN',
            'columns':['wait_started_ns','acquired_ns','wait_cpu_started_ns',
                'wait_cpu_acquired_ns','callsite','nested_count','pre_release_ns','pre_release_cpu_ns'],
            'threads':[slot for slot in self._slots if slot['tid'] is not None]}


class BoundedEmitLock(BoundedIngressLock):
    """Đo outer hold của emit RLock trong cửa sổ R01a, không đổi FIFO evidence."""
    def __init__(self):
        super().__init__(slot_count=16, rows_per_slot=2048)

    def __repr__(self):
        return repr(self._raw)

    def _frame_identity(self, frame):
        try:
            event = None
            for _ in range(6):
                if frame is None:
                    break
                name = frame.f_code.co_name
                if name == 'observed_emit_lock':
                    event = frame.f_locals.get('event')
                elif name == '_emit':
                    event = frame.f_locals.get('name', event)
                    facts = frame.f_locals.get('facts')
                    result = {'function':'_emit', 'event':event[:96] if isinstance(event, str) else 'UNKNOWN'}
                    if isinstance(facts, dict):
                        for key in ('iteration', 'stamp_ns', 'sample_sequence', 'source_stamp_ns'):
                            value = facts.get(key)
                            if type(value) is int:
                                result[key] = value
                        if event == 'PHYSICS_PAIR':
                            identity = facts.get('identity')
                            if (isinstance(identity, (list, tuple)) and len(identity) == 3
                                    and all(type(value) is int for value in identity)):
                                result['identity'] = tuple(identity)
                            for key in ('oracle_sha256', 'backend_sha256'):
                                value = facts.get(key)
                                if isinstance(value, str) and len(value) == 64:
                                    result[key] = value
                    return result
                elif name == 'retry_live_policy_cutoff_if_due':
                    return {'function':name, 'event':'DIRECT_EVENT_SNAPSHOT'}
                frame = frame.f_back
            return {'function':'UNKNOWN', 'event':event[:96] if isinstance(event, str) else 'UNKNOWN'}
        except Exception:
            self._metadata_errors = True
            return {'function':'UNKNOWN', 'event':'UNKNOWN'}
