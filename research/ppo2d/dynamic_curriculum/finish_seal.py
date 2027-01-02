"""Tiếp tục sau lỗi thiếu train.json khi lập danh mục, trước mọi lượt."""
import sys
sys.path.insert(0,'.')
from dynamic import *


def finish():
    assert all(sha(k)==v for k,v in get('criteria.lock')['code'].items())
    assert all(sha(k+'.lock')==v for k,v in get('criteria.lock')['panels'].items())
    assert all(sha('out/'+k+'/train.lock')==v for k,v in get('criteria.lock')['trains'].items())
    assert not list(P('out').rglob('*.start'))
    assert sha('train.json')==sha(R2/'train.json')
    probes = get('parity.lock')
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


if __name__=='__main__':
    lock('resume.lock',dict(src=sha(__file__),criteria=sha('criteria.lock'),missing=sha('train.json'),error=sha('screen.log')))
    finish()
    evaluate('dev',['tailFK'])
    stage(0,4096)
