"""Phân giải sai khác duy nhất trong bản ghi đường đi và hai cảnh báo."""
from pathlib import Path
from importlib.util import spec_from_file_location, module_from_spec
import math,sys,os,json,warnings,hashlib
import numpy as np
import mpmath as mp
root=Path(__file__).parent
sys.path.insert(0,str(root/'round1'))
import proxy,oracle
def original(name):
    spec=spec_from_file_location('old_'+name,root/'before'/(name+'.py'))
    mod=module_from_spec(spec)
    sys.modules[spec.name]=mod
    spec.loader.exec_module(mod)
    return mod
prior=original('oracle')
geometry=original('geometry')
F=Path(os.environ['F'])
a,b=[json.loads((F/f/'results.json').read_text())['paths'] for f in ('prior','run1')]
assert len(a)==len(b)==20 and all(m['actions']<=300 for m in b)
delta=[(i,k) for i,(u,v) in enumerate(zip(a,b)) for k in set(u)|set(v) if u[k]!=v[k]]
print('khác biệt',delta)
assert delta==[(15,'beam_clearance')]
pose=a[15]['last_pose']
mid=json.loads((root/'scenes.json').read_text())['boxes']['mid']
with mp.workdps(100):
    for record,source,box in [(a,prior,geometry.Box),(b,oracle,proxy.Box)]:
        raw=source.laser(pose,mid)[0]
        idx=int(np.argmin(raw))
        reading=proxy.rays(pose,box(*mid))[idx]
        angle=mp.pi*(idx-180)/180
        length=(mp.mpf(mid[0])-mp.mpf(pose[0]))/mp.cos(angle)
        y=mp.mpf(pose[1])+length*mp.sin(angle)
        print('hướng',idx-180,'y ở mặt trước',y,'khoảng cách',length)
        assert mid[2]<=y<=mid[3]
        print('đáp án ghi log',repr(raw[idx]),'sai số',mp.mpf(float(raw[idx]))-length,'ứng viên',reading)
        assert raw[idx]-.23==record[15]['beam_clearance']
    assert float(length)==raw[idx]==reading
    print('chênh hở',b[15]['beam_clearance']-a[15]['beam_clearance'],'ulp khoảng cách',math.ulp(float(length)))
for s in [-1,1]:
    pose=(-.95,s*.12,s*math.ulp(0.))
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        raw=proxy.rays(pose,proxy.Box(*mid))
        print(pose,[(str(w.message),w.filename,w.lineno) for w in caught],raw[180])
    assert raw[180]==4.95
    np.testing.assert_allclose(raw,oracle.laser(pose,mid)[0],atol=2e-12,rtol=0)
for name in ['proxy.py','test_c2.py','test_proxy.py','test_r1.py','config.json','fixtures.json','mock.py']:
    assert (root/'before'/name).read_bytes()==(root/'round1'/name).read_bytes()
for name,start in [('geometry.py','def segment'),('oracle.py','def boxdist')]:
    assert (root/'before'/name).read_text().split(start)[1]==(root/'round1'/name).read_text().split(start)[1]
print('Kiểm phần giữ nguyên và chẩn đoán đạt')
