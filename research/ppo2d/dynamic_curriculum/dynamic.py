"""So cặp curriculum trên CP1792. Chỉ dùng trong thư mục mới đã kiểm băm."""
import sys
sys.path[:0] = ['.', 'candidate']
from retention import *
from precheck import R2, check_trace

names = ['MIX', 'FIX']
cycle = 'cross+ block near approach cross- static cross- approach open block cross+ wide'.split()


def scene(seed, index, train=False):
    group, slot = divmod(index, len(cycle))
    kind = cycle[slot]
    # Biến thể stop của core.moving tiến ngang tới tâm rồi đứng lại.
    hard = (group != 0 if train else True) and (group + slot) % 5 != 0
    c = gen.scene(seed, 'cross+' if kind == 'approach' else kind, 0, hard)
    c['kind'] = kind
    if c['motion']:
        m = c['motion']
        r = random.Random(seed + 4811)
        if kind in ('approach', 'block'):
            m[2] = 1 if (group + int(slot < 6)) % 2 else -1
        m[4] = kind == 'approach'
        # Chia dải pha muộn và tốc độ làm hai nửa, luân phiên theo lượt.
        side = (group + int(slot < 6)) % 2
        if hard:
            m[1] = 2.6 + 1.45 * (side + r.random())
        m[3] = .16 + .075 * ((side ^ (group//2 % 2)) + r.random())
    if not train and (slot + group) % 2:
        c['offset_ns'] = random.Random(seed+9021).randrange(1,300000000)
    return c


def fixed(c):
    if not c['motion']:
        return c
    x,_,_,_,_,y = c['motion']
    return dict(c, kind='static', motion=None, blocks=[[x-.16,x+.16,y-.19,y+.19]])


def warm(cfg):
    p = model(cfg)
    p.load_state_dict(reader.state)
    assert l.hashes(p) == prev['model'] and not p.optimizer.state
    return p


tr.model = ev.model = warm


def seal():
    cases = [scene(763150000+j,j,True) for j in range(384)]
    panels = {}
    for label,seed,size in [('dev',773150000,18),('holdout',783150000,48)]:
        lock(label+'.lock',[scene(seed+j,j) for j in range(size)])
        panels[label] = sha(label+'.lock')
    probes = [scene(793150000+i,i) for i in (0,2,5)]
    lock('parity.lock',probes)
    history = [gen.scene(632781000+j,k,0,1) for j,k in enumerate(['near','cross-','static'])]
    for old in [R,R2]:
        for f in [old/'dev.lock',old/'holdout.lock',*sorted(old.glob('out/*/train.lock'))]:
            history.extend(get(f))
    for n in names:
        d = P('out')/n
        d.mkdir()
        train_cases = cases if n=='MIX' else list(map(fixed,cases))
        lock(d/'train.lock',train_cases)
        all_cases = history + probes + train_cases + get('dev.lock') + get('holdout.lock')
        assert len(all_cases)==len({c['seed'] for c in all_cases})
        for keys in [('start','goal'),('start','goal','blocks','motion')]:
            assert len(all_cases)==len({serial([c[k] for k in keys]) for c in all_cases})
    lock('criteria.lock',dict(
        DEV_ONLY=True,panels=panels,limit=1200,T5=[.05,.03,.05,1],post=[.05,.01,.01,.02,3],
        clear=.1,gyro=sha(gyro),parent=parent,history=[len(history),h(serial(history))],
        trains={n:sha(P('out')/n/'train.lock') for n in names},bootstrap=270102,
        code={str(f):sha(f) for f in sorted(P('.').glob('*.py'))},
        plan='DEV 4096 và 12288 mỗi nhánh nếu kỹ thuật ổn, sau đó chỉ nối nếu thiếu nhóm hoặc tín hiệu cải thiện cần kiểm tra xu hướng. Khóa một MIX theo giữ cổng, đủ động cao, va thấp, hở trung vị tốt, bước sớm. Nếu trượt hết vẫn chấm mô tả, không công nhận.',
        gate='Cổng R2 trên tất cả và tĩnh. Không mất cặp T5, giữ, đủ, không va mới, Δp10 hở ≥ -5 mm, trung vị Δhở ≥ -2 mm, tỷ số jerk ≤1,02. Yêu cầu đủ động tăng và va giảm, McNemar hai phía <0,05 cả hai. Không giảm số đủ theo nhóm. Đối chứng FIX cùng mốc trên DEV. Chỉ chấm giữ riêng một lần tailFK và MIX.'))
    for n in names:
        d = P('out')/n
        cfg = config(0,n)
        cfg.update(wall=.0015/4,radial=.00055/4,seed=73150102,critic_from=parent,
                   train=sha(d/'train.lock'),sources=sources(),criteria=sha('criteria.lock'))
        lock(d/'config.json',cfg)
        log('candidates.csv',dict(name=n,config=sha(d/'config.json'),train=cfg['train'],seed=cfg['seed']))
    p = warm(setup('MIX')[1])
    p.eval()
    for v in get('tailFK.vectors.json')['vectors']:
        o = np.array(v['obs'],'f')
        assert p.infer(o).tobytes()==reader.infer(o).tobytes()
    for j,c in enumerate(probes):
        results = []
        for i,policy in enumerate([reader,p]):
            lock(f'out/par{j}-{i}.start',[c,time.time()])
            signal.alarm(600)
            m,t = measured(c,policy)
            signal.alarm(0)
            check_trace(m,c,t)
            results.append(serial([m,t]))
        assert results[0]==results[1]
        put(f'out/par{j}.zlib',zlib.compress(results[0]))
        print('Trùng',c['kind'],m['reason'],m['post'],h(results[0]))
    lock('ready.lock',dict(criteria=sha('criteria.lock'),probes=sha('parity.lock'),time=time.time()))


def screen():
    q = summary('dev')
    a = q.pop('tailFK')
    scores = {}
    for name,b in q.items():
        d = gate(a,b)
        stat = gate(*[[r for r in group if r['feasible'] is not None] for group in (a,b)])
        dyn = [r for r in b if r['feasible'] is None]
        d.update(static_ok=stat['retain'],dyn=sum(r['full'] for r in dyn),hit=sum(r['collision'] for r in dyn))
        scores[name] = d
    print(scores)
    return scores


def stage(start,end):
    assert (end-start)%1024==0 and end>start
    sessions = {}
    for step in range(start,end,1024):
        for n in names:
            if n not in sessions:
                s = sessions[n] = session(n,start)
                if start:
                    s.rng = l.rng()
                    assert serial(s.rng)==serial(get(f'out/{n}/CP{start}/state.json')['rng'])
            block(n,sessions[n],4)
    evaluate('dev',[f'{n}@{end}' for n in names])
    screen()


def select():
    scores = screen()
    def order(name):
        d = scores[name]
        return (not(d['retain'] and d['static_ok']),-d['dyn'],d['hit'],-d['clear_med'],int(name.split('@')[1]))
    best = min([v for v in scores if v.startswith('MIX@')],key=order)
    step = best.split('@')[1]
    pins = {'tailFK':ref['pin'],best:get(f'out/MIX/ref{step}.json')['pin']}
    lock('freeze.lock',dict(models=list(pins),pins=pins,scores=scores,time=time.time(),criteria=sha('criteria.lock')))
    evaluate('holdout',list(pins))


if __name__=='__main__':
    if sys.argv[1]=='seal':
        seal()
    assert sha('criteria.lock')==get('ready.lock')['criteria']
    assert all(sha(k)==v for k,v in get('criteria.lock')['code'].items())
    if sys.argv[1]=='seal':
        evaluate('dev',['tailFK'])
        stage(0,4096)
    elif sys.argv[1]=='stage':
        stage(*map(int,sys.argv[2:]))
    elif sys.argv[1]=='select':
        select()
