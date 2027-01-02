"""Chỉ xét tiếp nhánh có tín hiệu thời gian trên các cặp cùng T5."""
import sys
sys.path.insert(0,'.')
from retention import *
assert sha('retention.py')==get('criteria.lock')['runner']
q=summary('dev')
seen=[n for n in rank()[0] if sum(y['t5_s']-x['t5_s'] for x,y in zip(q['tailFK'],q[n]) if x['t5'] and y['t5'])<0]
assert seen==['LOW@512']
n='LOW'
assert len(list(P('out/LOW').glob('*.start')))==2
lock('extension.lock',dict(parent=seen,reason='Tổng ΔT5 âm, trung vị bằng 0, kiểm 1 mốc tiếp theo. WALL không có tín hiệu.',code=sha('continue2.py'),steps=1024))
s=session(n,512);s.rng=l.rng()
assert serial(s.rng)==serial(get(P('out')/n/'CP512/state.json')['rng'])
block(n,s,4);evaluate('dev',[n+'@1536']);rank()
