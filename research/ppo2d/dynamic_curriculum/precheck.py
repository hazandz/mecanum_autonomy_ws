"""Kiểm dữ liệu đã tiêu và cha CP1792, không đánh giá lại R1/R2."""
import sys
sys.path[:0] = ['.', 'candidate']
from audit2 import audit, R
from evaluate import *
from verify_next import check_trace

R2 = R.parents[1]/'PPO-NEXTGEN-02'/'4a828f0ab4b55b6f8eae46f639bff7b6'
if __name__ == '__main__':
    preflight()
    for old in [R, R2]:
        audit(old, 'historical.csv')
        count = 0
        for d in (old/'out').glob('holdout-*'):
            for i,c in enumerate(get(old/'holdout.lock')):
                m = get(d/f'{i}.json')
                f = d/f'{i}.zlib'
                assert m['trace']==sha(f)
                check_trace(m,c,json.loads(zlib.decompress(f.read_bytes())))
                count += 1
        print(old.name, count)
    print('Tham số critic', prev['config']['opt'])
