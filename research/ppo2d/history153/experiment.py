"""Chỉ chạy một writer trong thư mục job mới đã xác minh."""
import sys
sys.path[:0] = ['.', 'candidate']
from checks import *

R3 = R.parents[1]/'PPO-NEXTGEN-03'/'b6c510d3db35cde4ba82b2a58a592956'
arms = ('C1','H1','H2','C2')


def seal4():
    assert get('parity_ok.lock') == [sha(k) for k in ('parity.lock','history153.py','paired_run.py','checks.py')]
    assert sum(int(r['steps']) for r in csv.DictReader(open('historical.csv'))) == 70656
    old = [gen.scene(632781000+j,k,0,1) for j,k in enumerate(['near','cross-','static'])]
    for root in (R,R2,R3):
        for f in [root/'dev.lock',root/'holdout.lock',*root.glob('out/*/train.lock'),*root.glob('parity.lock')]:
            old.extend(get(f))
    new = get('parity.lock') + [scene(894210000+j,j,True) for j in range(2)]
    panels = {}
    for label,seed,count in [('dev',861040000,24),('holdout',871040000,48)]:
        cases = [scene(seed+i,i) for i in range(count)]
        new.extend(cases)
        lock(label+'.lock',cases)
        panels[label] = sha(label+'.lock')
    trains = {}
    for j in (1,2):
        cases = [scene(831040000+10000*j+i,i,True) for i in range(192)]
        new.extend(cases)
        for arm in 'CH':
            n = arm+str(j)
            d = P('out')/n
            d.mkdir()
            lock(d/'train.lock',cases)
            trains[n] = sha(d/'train.lock')
    for keys in [('seed',),('start','goal'),('start','goal','blocks','motion')]:
        def ids(cases):
            return {serial([c[k] for k in keys]) for c in cases}
        assert len(ids(new)) == len(new) and not ids(new).intersection(ids(old))
    for width,schema in SCHEMA.items():
        lock(schema+'.json',dict(width=width,version=schema,dtype='float32',sensor=sha('candidate/sensor.py'),
             normalization='min sector / 8m, 72 LiDAR + 3 reference + 3 FK + 3 Q23',
             extra='72 LiDAR t-100 ms, lidar_frame, lặp đầu tại reset' if width==153 else None,
             action=['vx','vy','wz'],period=[100,20,10],runtime=False))
    lock('criteria.lock',dict(panels=panels,trains=trains,old=[len(old),h(serial(old))],
         code={str(f):sha(f) for f in [*sorted(P('.').glob('*.py')),*sorted(P('.').glob('PY2D-*.json'))]},
         parent=ref,gyro=sha(gyro),parity=sha('parity_ok.lock'),limit=1200,bootstrap=270103,
         hold=[.05,.01,.01,.02,3],T5=[.05,.03,.05,1],clear=.10,
         plan='DEV thích nghi 4096 mỗi nhánh. Tăng cùng lúc lên 8192 nếu H tăng đủ động hoặc giảm va động so C ở ít nhất một seed mà không mất đủ tĩnh, hoặc thiếu một loại động trong train. Sau đó dừng.',
         rank='Ưu tiên H giữ cổng R2 tổng và tĩnh so tailFK, rồi nhiều đủ động, ít va động, nhiều đủ tĩnh, trung vị chênh hở lớn, mốc sớm, seed nhỏ. C cùng mốc. Chấm mô tả kể cả khi trượt.',
         gate='So cả C và tailFK. Không mất cặp T5, giữ, đủ, không va mới, Δp10 hở ≥ -5 mm, trung vị Δhở ≥ -2 mm, tỷ số jerk ≤1,02 cho tổng và tĩnh. Đủ động tăng, va động giảm, cả hai McNemar hai phía p<0,05. Không giảm đủ từng nhóm.'))
    for n in arms:
        cfg = params(n)
        cfg.update(criteria=sha('criteria.lock'),sources=sources(),train=trains[n])
        d = P('out')/n
        lock(d/'config.json',cfg)
        log('candidates.csv',dict(name=n,seed=cfg['seed'],config=sha(d/'config.json'),train=trains[n]))
    lock('ready.lock',dict(time=time.time(),criteria=sha('criteria.lock'),
         configs={n:sha(P('out')/n/'config.json') for n in arms}))


def verify():
    ready = get('ready.lock')
    assert ready['criteria']==sha('criteria.lock')
    assert all(sha(k)==v for k,v in get('criteria.lock')['code'].items())
    for n in arms:
        d,cfg = setup(n)
        assert ready['configs'][n]==sha(d/'config.json')


def train4(start,end):
    verify()
    for n in arms:
        s = session(n,start)
        for _ in range((end-start)//1024):
            block(n,s,4)
        # Dựng lại duy nhất episode đang dở từ CP, không sample hay cập nhật.
        restored = session(n,end)
        assert serial(l.rng()) == serial(s.rng) and np.array_equal(restored.current,s.current)
        assert serial(restored.e.pair.proof)==serial(s.e.pair.proof)
        d,cfg = setup(n)
        other = Matched(params(('C' if n[0]=='H' else 'H')+n[1]))
        reject(lambda: restore(other,d/f'CP{end}',get(d/f'ref{end}.json')['pin']))
        reject(lambda: lock(d/'0.start',[]))
        if n.startswith('H'):
            assert T.count_nonzero(s.p.history_policy_net) and T.count_nonzero(s.p.history_value)
        print('Phục hồi chính xác, bác nạp chéo và ID trùng',n,end)
        del s,restored
    evaluate('dev',(['tailFK'] if not start else [])+[f'{n}@{end}' for n in arms])


def scores():
    q = summary('dev')
    refrows = q.pop('tailFK')
    stat = lambda rows:[r for r in rows if r['feasible'] is not None]
    result = {}
    for name,rows in q.items():
        dyn = [r for r in rows if r['feasible'] is None]
        g = gate(refrows,rows)
        result[name] = dict(retain=g['retain'] and gate(stat(refrows),stat(rows))['retain'],
            full=sum(r['full'] for r in dyn),hits=sum(r['collision'] for r in dyn),
            static=sum(r['full'] for r in stat(rows)),clear=g['clear_med'])
    return result


def select4():
    verify()
    q = scores()
    def order(n):
        d = q[n]
        return (not d['retain'],-d['full'],d['hits'],-d['static'],-d['clear'],int(n.split('@')[1]),n)
    best = min((n for n in q if n.startswith('H')),key=order)
    pins = {'tailFK':ref['pin']}
    for name in ['C'+best[1:],best]:
        n,k = name.split('@')
        pins[name] = get(f'out/{n}/ref{k}.json')['pin']
    lock('freeze.lock',dict(models=list(pins),pins=pins,scores=q,time=time.time(),criteria=sha('criteria.lock')))
    evaluate('holdout',list(pins))


if __name__=='__main__':
    if sys.argv[1]=='screen':
        seal4()
        train4(0,4096)
        print(scores())
    elif sys.argv[1]=='extend':
        train4(4096,8192)
        print(scores())
    elif sys.argv[1]=='select':
        select4()
    guard('đóng')
