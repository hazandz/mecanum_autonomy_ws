"""Kiểm biên thật trước học và đối chiếu parity không dùng dữ liệu chấm."""
import sys
sys.path[:0] = ['.', 'candidate']
from dataclasses import replace
from paired_run import *
from history153 import Pair, Receipt
from verify_next import check_trace


def reject(fn):
    try:
        fn()
    except (ValueError, AssertionError, RuntimeError, OSError):
        return
    raise AssertionError('Không từ chối')


def params(n):
    width = 153 if n.startswith('H') else 81
    cfg = config(0, 'CONTROL')
    cfg.update(name=n, width=width, schema=SCHEMA[width], wall=.000375, radial=.0001375,
               seed=54127010+int(n[-1]), critic_from=parent, critic=None)
    return cfg


def negative():
    a, b = [Matched(params(n)) for n in ('C1', 'H1')]
    reject(lambda: a.load_state_dict(b.state_dict()))
    reject(lambda: b.load_state_dict(a.state_dict()))
    reject(lambda: a.infer(np.zeros(153,'f')))
    reject(lambda: b.infer(np.zeros(81,'f')))
    reject(lambda: reader.infer(np.zeros(153,'f')))
    reject(lambda: b.infer(np.zeros(153,'d')))
    reject(lambda: b.infer(np.full(153,np.nan,'f')))
    e = Learning([scene(894210000+j,j,True) for j in range(2)],153,'kiểm')
    e.opt = SimpleNamespace(**params('H1'))
    e.opt.mode = 'dense'
    x,_ = e.reset()
    e.before(x)
    assert np.array_equal(x[:72],x[81:]) and e.pair.proof['repeat']
    old = copy.deepcopy(e.pair)
    s0 = e.packets[0]
    y,_,_,_,i = e.step(b.infer(x))
    e.before(y)
    assert np.array_equal(x[:72],y[81:]) and not e.pair.proof['repeat']
    assert np.array_equal(y[78:81],np.array(limiter.norm(i['limiter']),'f'))
    scan, rec = e.packets[0], e.pair.head[0]
    assert rec.ns == 100_000_000
    for k,v in dict(generation=2,epoch=2,episode='khác',frame='map',source='GT',
                    ns=99_999_999,raw='sai',sectors='sai').items():
        reject(lambda: old.accept(y[:81],scan,10,replace(rec,**{k:v})))
    for s in [None,s0,replace(scan,source='GT'),replace(scan,ns=0),replace(scan,epoch=2),
              replace(scan,data=(0.,)*360),replace(scan,data=()),replace(scan,data=(math.nan,)*360)]:
        reject(lambda: old.accept(y[:81],s,10,rec))
    reject(lambda: old.accept(x[:81],s0,0,old.head[0],True))
    reject(lambda: e.pair.accept(y[:81],scan,10,rec))
    reject(lambda: e.pair.accept(x[:81],s0,0,old.head[0]))
    missing = Pair(old.identity[0],1,153)
    reject(lambda: missing.accept(y[:81],scan,10,rec))
    skip = replace(scan,ns=200000000,tick=20)
    reject(lambda: old.accept(y[:81],skip,20,old.issue(y[:81],skip,20)))
    bad = y.copy()
    bad[81] = 1 - bad[81]
    reject(lambda: e.before(bad))
    old.head = old.head[0], bytes(288)
    reject(lambda: old.accept(y[:81],scan,10,rec))
    prior = e.pair
    z,_ = e.reset()
    assert e.pair.identity != prior.identity and np.array_equal(z[:72],z[81:])
    reject(lambda: e.before(y))
    # Mất scan kế tiếp sau bước vật lý phải hủy trước khi Session nhận transition.
    emit = e.record
    e.record = lambda o,s,t: emit(o,None,t)
    reject(lambda: e.step(b.infer(z)))
    assert e.pair.proof['repeat']
    for width in (81,153):
        env = Learning([],width,'buffer')
        buf = l.buffer(env,3)
        rows = []
        for j,(term,trunc) in enumerate([(True,False),(False,True),(False,False)]):
            o = z[:width].tolist()
            row = dict(term=term,trunc=trunc,v=0.,vn=2.,reward=1.,obs=o,next=o,
                       terminal_observation=o,reason='horizon' if trunc else None,z=[0.]*3,lp=0.)
            l.transition(buf,row,True)
            rows.append(row)
        l.check_gae(buf,rows)
        assert np.allclose([r['adv'] for r in rows],[1,2.99,2.99])
        assert buf.observations.shape == (3,1,width)
    print('Đạt kiểm âm, Q23, reset, dropout, buffer, bootstrap, GAE và nạp chéo')


def parity(probes):
    a,b = [Matched(params(n)) for n in ('C1','H1')]
    assert all(T.equal(v,b.state_dict()[k]) for k,v in a.state_dict().items())
    assert not T.count_nonzero(b.history_policy_net) and not T.count_nonzero(b.history_value)
    @T.no_grad()
    def compare_one(x,y):
        assert x.tobytes()==y[:81].tobytes()
        d,v = a.compute(T.tensor(x[None]))
        f,w = b.compute(T.tensor(y[None]))
        for i,j in [(d.mean,f.mean),(v,w),(d.stddev,f.stddev)]:
            assert i.numpy().tobytes()==j.numpy().tobytes()
        assert reader.infer(x).tobytes()==b.infer(y).tobytes()
    vectors = get('tailFK.vectors.json')['vectors']
    for i,r in enumerate(vectors):
        x = np.array(r['obs'],'f')
        compare_one(x,np.r_[x,np.array(vectors[i-1]['obs'][:72],'f')])
    print('Parity bit 114 vector, actor/critic và sigma')
    for j,c in enumerate(probes):
        results = []
        for k,p in enumerate([reader,a,b]):
            p.scope = f'par{j}-{k}'
            lock('out/'+p.scope+'.start',[h(serial(c)),time.time()])
            signal.alarm(600)
            m,traces = measure(c,p)
            signal.alarm(0)
            put('out/'+p.scope+'.zlib',zlib.compress(serial([m,traces])))
            obs,ticks,post,_ = traces
            slim = [[[o[:81],u] for o,u in obs],ticks,[[t,o[:81],u,r] for t,o,u,r in post]]
            check_trace(m,c,slim)
            results.append(serial([m,slim]))
            if k==2:
                for o in [x[0] for x in obs]+[x[1] for x in post]:
                    compare_one(np.array(o[:81],'f'),np.array(o,'f'))
        assert len(set(results))==1
        print(c['kind'],m['steps'],m['post'],m['reason'],h(results[0]))


if __name__=='__main__':
    negative()
