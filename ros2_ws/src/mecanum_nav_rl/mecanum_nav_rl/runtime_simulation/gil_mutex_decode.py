"""Giải mã khoảng GIL đã quan sát; phần không chứng minh được là UNKNOWN."""

ELF_SHA256 = '6aadb2fdb67d93edade833a074619e6be6b060d25ef47b0cebb6f0aa952bd410'
TAKE_UNLOCK = 0x5fbc7c
DROP_LOCK = {0x5fc0a5, 0x5fbfcc}
DROP_UNLOCK = {0x5fc0cd, 0x5fbff7}
TAKE_LOCK = {0x5fbb64}
COND_SITES = {0x5fbd33, 0x5fbd8a, 0x5fbde1}


def summarize_mutex_intervals(rows, *, elf_sha, loss, window):
    """Chỉ báo lower bound khi ELF và toàn bộ chuỗi sự kiện đều kiểm được."""
    reason = None
    if not rows:
        reason = 'empty_evidence'
    elif elf_sha != ELF_SHA256:
        reason = 'unsupported_python_elf'
    elif loss:
        reason = 'missing_or_incomplete_records'
    rows = sorted(rows, key=lambda row: row[0])
    if any(a[0] == b[0] for a, b in zip(rows, rows[1:])):
        reason = reason or 'ambiguous_timestamp'
    owner = None
    intervals = []
    initial_unknown = 0
    seen_take = False
    conditions = {}
    for timestamp, caller, _last_holder, actor, cpu_before, cpu_after, tid, operation, locked, ready in rows:
        if (ready != 1 or not window[0] <= timestamp <= window[1] or tid <= 0 or actor <= 0
                or not cpu_before or cpu_after < cpu_before):
            reason = reason or 'invalid_record'
            break
        if operation == 2 and caller == TAKE_UNLOCK and locked == 1:
            if owner is not None:
                reason = reason or 'overlapping_take'
                break
            owner = (actor, tid, timestamp, cpu_before, cpu_after)
            seen_take = True
        elif operation == 1 and caller in DROP_LOCK and locked == 1:
            if owner is None:
                if seen_take or initial_unknown:
                    reason = reason or 'missing_take_transition'
                    break
                initial_unknown += 1
            elif owner[:2] != (actor, tid):
                reason = reason or 'owner_mismatch'
                break
            else:
                if cpu_before < owner[4]:
                    reason = reason or 'cpu_clock_order'
                    break
                intervals.append((actor, tid, owner[2], timestamp,
                                  cpu_before-owner[4], cpu_after-owner[3]))
                owner = None
        elif operation == 2 and caller in DROP_UNLOCK and locked == 0:
            pass
        elif operation == 1 and caller in TAKE_LOCK and locked in (0, 1):
            pass
        elif operation in (3, 4) and caller in COND_SITES and locked in (0, 1):
            key = (actor, tid)
            previous = conditions.get(key)
            if previous == operation:
                reason = reason or 'incomplete_condition_pair'
                break
            conditions[key] = operation
        else:
            reason = reason or 'unsupported_transition'
            break
    if not intervals:
        reason = reason or 'no_complete_intervals'
    return {'status':'UNKNOWN' if reason else 'observed_lower_bounds',
            'reason':reason, 'intervals':[] if reason else intervals,
            'initial_unknown_drops':initial_unknown, 'final_owner_unknown':owner is not None}
