"""Nguồn tổng hợp trong bộ nhớ. Không phát bản tin hoặc tạo artifact runtime."""
import hashlib

from mecanum_nav_rl.core.lifecycle_types import EpisodeLifecycleIdentity, policy_transition_identity

from b23_m3_verifier import APPLY, COMMIT, FINAL, ISSUE, MS, STREAMS, canonical


def sha(data):
    return hashlib.sha256(canonical(data)).hexdigest()


def seal(packet):
    """Chốt lại manifest cho mutation logic, khác với bài thử lỗi byte."""
    for name, rows in packet['streams'].items():
        packet['manifest'][name] = dict(
            count=len(rows), closed=True, drops=0, sha256=sha(rows))
    return packet


def sample(*, soak=False, selected_stop=False):
    """Một fixture nhỏ hoặc đúng số bước R08. Giá trị twist là dữ liệu giả."""
    h = dict(run='SYNTHETIC', invocation='mock-1', session='SYNTHETIC',
             config='a'*64, backend=9, publisher=7, policy=3, stop=4,
             world_seed=20261029, noise='B2_NOISE_N0_V1',
             profile='R08' if soak else 'MINI')
    streams = {name: [] for name in STREAMS}
    packet = dict(schema='M3_SYNTHETIC_V1', header=h, streams=streams,
                  cleanup='CONFIRMED', manifest={})

    def add(name, **fields):
        rows = streams[name]
        row = dict(index=len(rows)+1, run=h['run'], invocation=h['invocation'], **fields)
        rows.append(row)
        return row

    commands = ([.05, 0, 0], [-.05, 0, 0], [0, .05, 0], [0, 0, .10],
                [.05, .05, 0], [.05, -.05, .10])
    origin = 3_000_000_000
    base = 1000
    stop_seq = 0
    schedule = [34]*10 + [33]*20 if soak else [2]
    for episode, count in enumerate(schedule):
        life = [episode+1, episode+1, 1]
        add('resets', life=life, confirmed=True, barrier=(base-10)*MS, seed=2026102900+episode)
        for step in range(1, count+1):
            uid = policy_transition_identity(identity=EpisodeLifecycleIdentity(*life),
                session_id=h['session'], source_instance_id=3, source_sequence=step,
                step_index=step).transition_id
            k = dict(uuid=uid, life=life, step=step)
            add(ISSUE, **k, barrier=base*MS, source_id=3, source_seq=step)
            cmd = list(commands[episode % 6]) if not soak or 6 <= step <= 25 else [0, 0, 0]
            visible = []
            offsets = (10, 70, 110, 130) if selected_stop else (10, 70, 130)
            for offset in offsets:
                seq = len(streams['publications'])+1
                key = f'7:{seq}'
                visible.append(key)
                stamp = (base+offset)*MS
                stop = offset >= 110
                stop_seq += int(stop)
                pub = add('publications', key=key, seq=seq, life=life, stamp=stamp,
                          source='SAFE_STOP' if stop else 'POLICY', frame='base_link',
                          uuid='' if stop else uid, step=0 if stop else step,
                          command=[0, 0, 0] if stop else cmd, source_id=4 if stop else 3,
                          source_seq=stop_seq if stop else step)
                if not stop:
                    add(FINAL, **k, key=key, stamp=stamp, command=cmd)
                for name, delay in [('worker', 3), ('native', 2)]:
                    add(name, key=key, received=origin+stamp+delay*MS,
                        digest=sha(pub), result='ACCEPTED')
                if offset == 130:
                    continue  # Biên chỉ chứng minh đã phát.
                app = dict(key=key, iteration=(base+offset+10)//10, stamp=stamp+10*MS)
                add('applications', **app, life=life, backend=9, override=False,
                    received=origin+stamp+11*MS)
                if offset == 70:
                    add(APPLY, **k, **app)
            add(COMMIT, **k, selected=visible[-2], adjacent=visible[-1],
                terminated=False, truncated=False, collection_cutoff=step == count,
                visible=visible, first=seq-len(visible)+1, high=seq,
                cutoff=(base+120)*MS, scan=(base+120)*MS, noisy=(base+120)*MS,
                ros=(base+140)*MS, steady=origin+(base+140)*MS)
            # Một đoạn minh họa mỗi nhóm, không gán twist thật từ lệnh trong verifier.
            if soak and episode < 6 and step == 6:
                for t in range(20, 121, 10):
                    key = visible[int(t >= 80)]
                    new = t in (20, 80)
                    add('physics', order=(base+t)//10, frame='base_link',
                        iteration=(base+t)//10, stamp=(base+t)*MS,
                        life=life, backend=9, key=key, new_key=key if new else None,
                        twist=list(cmd), healthy=True, effective=True,
                        mode='NEW_APPLICATION' if new else 'HELD_VALID_COMMAND')
            base += 160
    return seal(packet)
