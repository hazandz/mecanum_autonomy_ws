"""Fixture trước cập nhật, không giao tiếp với bộ đệm SB3."""
import hashlib
import json


def digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(",",":"),
                                     allow_nan=False).encode()).hexdigest()


def verify(packet,expected_hash,session,design):
    if digest(packet)!=expected_hash:
        raise ValueError("hash")
    if packet["state"]!="COMPLETE":
        raise ValueError("COMPLETE")
    if packet["session"]!=session:
        raise ValueError("phiên")
    plan = packet["plan"]
    if set(plan)!=set(design):
        raise ValueError("nhóm")
    if any(len(ids)!=design[group] for group,ids in plan.items()):
        raise ValueError("cân bằng")
    expected = [(g,i) for g,ids in plan.items() for i in ids]
    if len(set(i for _,i in expected))!=len(expected) or sorted(expected)!=sorted(packet["results"]):
        raise ValueError("case")


def target(reward,terminal,timeout,final_value,next_value,trace):
    if terminal and timeout:
        raise ValueError("cờ")
    original = float(reward[0])
    trace.append("on_step")
    if timeout:
        reward[0] += .995*final_value
        trace.append("bootstrap")
    trace.append("add")
    y = reward[0] if terminal or timeout else reward[0]+.995*next_value
    return original,y


def cutoff(n,total):
    if n<=0:
        raise ValueError("rỗng")
    return dict(label="COLLECTION_CUTOFF",episode_complete=False,length=n,
                elapsed=n*.1,return_to_date=total,censored=True)


class Cases:
    def __init__(self):
        self.started = 0
        self.pending = False
        self.stage = "S0"

    def reset(self):
        self.pending = True
        return self.stage,self.started

    def action(self):
        if self.pending:
            self.started += 1
            self.pending = False

    def after_segment(self,index):
        if index==10:
            self.stage = "S1"


def fault_fixture(where,trace,commit):
    """Mô phỏng thứ tự hook và hủy toàn bộ đoạn nếu lỗi."""
    pending = []
    trace.append("on_rollout_start")
    for i in (1,2):
        trace.append("step")
        if i==2 and where=="step":
            raise RuntimeError("lỗi giữa đoạn")
        pending.append(target([1.],False,False,2.,2.,trace))
    trace.extend(("GAE","on_rollout_end"))
    if where=="end":
        raise RuntimeError("lỗi sau GAE")
    commit(pending)
