"""Fixture SYNTHETIC. Các vị trí CDR và đáp án biên được đặt độc lập."""
from pathlib import Path
import io
import math
import struct
import sys
import traceback
import random
import tempfile
import yaml
from copy import deepcopy
sys.path.insert(0,str(Path(__file__).absolute().parent))
import contracts as ct
from wire import decode, value
from compare import compare, rne, quality
from session import Window, envelope, identity, replay, reconstruct

OUT = Path(sys.argv[1]).absolute()
FIX = OUT/'SYNTHETIC'
SID = '2d06709a-5208-4d7d-9e0f-b10504b80458'
origin,m,c,s = ct.canonical()
files = ct.fixtures()
orig,drv = ct.dump(origin),ct.dump(ct.schema(origin,files))
for name,body in dict(files,**{'original.json':orig,'derived.json':drv}).items():
    (FIX/name).write_bytes(body)
pin = ct.validate(FIX,orig,drv)
(OUT/'identity.json').write_bytes(ct.dump(identity(SID,12,pin)))

def reject(fn,*args,exc=ValueError):
    try:
        fn(*args)
    except exc:
        return
    raise AssertionError(fn.__name__)

def T01():
    reject(ct.dependency,None,exc=ct.Blocked)
    reject(ct.dependency,'2.10.5',exc=ct.Blocked)
    print('PASS T01 thiếu hoặc sai phiên bản bị chặn, 18 hash, binding, closure')
    try:
        ct.validate_v3(m,c,s)
    except ct.Blocked as e:
        print('BLOCKED T01',e,'SKIP validate V3 đúng/sai và ScenarioArtifactLoader/hash')
        return 'BLOCKED'
    reject(ct.validate_v3,m,dict(c,unknown=1),s)
    bad = deepcopy(c)
    bad['provenance']['config_hash']='0'*64
    reject(ct.validate_v3,m,bad,s)
    reject(ct.validate_v3,m,c,dict(s,unknown=1))

def mutate(name,raw):
    with tempfile.TemporaryDirectory() as t:
        p = Path(t)
        edited = dict(files,**{name:raw})
        for k,v in edited.items():
            (p/k).write_bytes(v)
        reject(ct.validate,p,orig,ct.dump(ct.schema(origin,edited)),exc=(ValueError,yaml.YAMLError))

def T02():
    reject(ct.validate,FIX,ct.dump(dict(origin,unknown=0)),drv)
    reject(ct.validate,FIX,orig,drv+b'X')
    reject(identity,SID,12,'f'*64)
    d = ct.parse(drv)
    d['files']['scan.yaml']='0'*64
    reject(ct.validate,FIX,orig,ct.dump(d))
    reject(ct.validate,FIX,orig,ct.dump(dict(ct.parse(drv),unknown=True)))
    reject(ct.parse,b'{"x":{"a":1,"a":2}}')
    mutate('original.xml',ct.ORIGINAL.replace(b'model://',b'file:///'))
    mutate('derived.xml',ct.DERIVED.replace(b'Sensors',b'Other'))
    for n in ('../a','/dev/null','a/../x','./x'):
        reject(ct.read,FIX,n)
    with tempfile.TemporaryDirectory() as t:
        x=Path(t)
        (x/'f').write_bytes(b'x')
        (x/'y').symlink_to('f')
        (x/'z').symlink_to('.')
        reject(ct.read,x,'y')
        reject(ct.read,x,'z/f')
        (x/'h').hardlink_to(x/'f')
        reject(ct.read,x,'h')
    for extra in (b'  unknown: 0\n',b'  ros_topic_name: /scan\n'):
        mutate('scan.yaml',files['scan.yaml']+extra)
    mutate('scan.yaml',files['scan.yaml'].replace(b'GZ_TO_ROS',b'BIDIRECTIONAL'))

def T03():
    assert ct.validate(FIX,orig,drv)==pin
    from xml.etree import ElementTree as ET
    before,after = map(ET.fromstring,(files['original.xml'],files['derived.xml']))
    removed = [p.attrib['name'] for p in before.findall('plugin')[1:]]
    assert removed==['mecanum_sim_backend::BackendSystem','gz::sim::systems::UserCommands']
    assert [ET.tostring(z) for z in before[:3]]==[ET.tostring(z) for z in after[:3]]
    assert len(after)==4 and after[3].attrib=={'access':'read-only','topic':'/b2/scan'}
    for a,b in [(b'500',b'499'),(b'read-only',b'write'),(b'lidar_frame',b'base_link'),
                (b'</fixture>',b'<plugin name="X"/></fixture>'),(b'model://',b'file://')]:
        mutate('derived.xml',ct.DERIVED.replace(a,b))
    mutate('derived.xml',ct.ORIGINAL)

def raw(n,side):
    return (FIX/f'{n}.{side}').read_bytes()

def window(sink=None):
    return Window(SID,12,pin,sink or io.BytesIO(),ticks=lambda:0)

def event(w,n,side):
    mono = 90_000_000_000+n*120_000_000
    return envelope(w.pin,side,'sample' if n else 'anchor',10**9+n*100_000_000,mono,mono+21)

def push(w,n,order='GR'):
    for side in order:
        w.receive(event(w,n,side),raw(n,side))

def negative(w,word=None):
    report = w.finish()
    assert not report['window_consistent'] and not report['complete'] and not report['common_loss_excluded']
    if word:
        assert word in str(report['errors']),report['errors']
    with (OUT/'failures.ndjson').open('ab') as f:
        f.write(ct.dump(dict(report,expected=word,writes=w.writes,close_index=w.close_index,retained=[
            dict(index=j['index'],sha=j.get('sha256'),persisted=j['persisted'],
                 meta=j['meta'],raw_hex=j.get('raw',b'').hex() if not j['persisted'] or
                 j['index'] in report['incident_indices'] else None) for j in w.journal]))+b'\n')
    return report

def T04():
    with (OUT/'callbacks.ndjson').open('xb') as f:
        w = window(f)
        for i in range(111):
            push(w,i,'GR' if i%2 else 'RG')
        r = w.finish()
    (OUT/'summary.json').write_bytes(ct.dump(r))
    assert r['window_consistent'],r['errors'][:6]
    assert (r['warmup'],r['main'],r['ray_checks'],r['persisted'])==(10,100,55000,222)
    assert r['angular_authority'] is None and not r['canonical_v3_verified']
    assert r['anchor']==10**9 and len(w.results)==110 and 0 not in w.results
    with (OUT/'decoded.ndjson').open('xb') as f:
        for j in w.journal:
            f.write(ct.dump({k:v for k,v in j.items() if k!='raw'})+b'\n')
    with (OUT/'comparison.ndjson').open('xb') as f:
        for i,result in w.results.items():
            assert result['stamp']==10**9+10**8*i and result['preserved']
            assert len(result['rays'])==500 and result['rays'][499][0]==499
            assert all(x[1][1]==x[1][2] and x[2][1]==x[2][2] for x in result['rays'])
            f.write(ct.dump(dict(result,index=i,stage='warmup' if i<=10 else 'main'))+b'\n')
    assert w.results[1]['quality']==[{'no_return':500}]*2
    trace=w.trace()
    (OUT/'nominal.trace.json').write_bytes(trace)
    with (OUT/'callbacks.ndjson').open('rb') as f:
        assert reconstruct(f,window(),trace,ct.sha(trace))==dict(r,original_verified=True)
    with (OUT/'callbacks.ndjson').open('rb') as f:
        content=replay(f,window())
        assert content['raw_content_consistent'] and not content['window_consistent']
    row = ct.parse((OUT/'callbacks.ndjson').read_bytes().splitlines()[0])
    row['sha256']='0'*64
    assert 'raw/hash' in str(replay([ct.dump(row)],window())['errors'])
    print('PASS T04',r['ray_checks'],r['persisted'],'GR/RG')

def replace(b,offset,fmt,x):
    a = bytearray(b)
    struct.pack_into(fmt,a,offset,x)
    return bytes(a)

def T05():
    for missing in (1,54,110):
        w = window()
        for i in range(111):
            push(w,i,'G' if i==missing else 'RG')
        r = negative(w)
        assert r['missing']=={'R':[10**9+missing*10**8],'G':[]}
        print('PASS T05 thiếu',r['missing'])
    for n,word in ((1,'duplicate'),(2,'order')):
        w=window()
        push(w,0)
        # Độc lập clock và thứ tự stamp.
        for k in (n,1):
            w.receive(dict(event(w,1,'G'),clock_ns=1200000000),raw(k,'G'))
        negative(w,word)
    w=window()
    push(w,0)
    w.receive(event(w,1,'G'),raw(1,'G'))
    w.receive(dict(event(w,1,'R'),clock_ns=1100000000),replace(raw(1,'R'),8,'<I',99999999))
    negative(w,'cadence')
    w=window()
    push(w,0)
    w.receive(dict(event(w,1,'G'),clock_ns=1200000000),raw(2,'G'))
    negative(w,'gap')
    w=window()
    push(w,0)
    for i in range(1,111):
        push(w,i,'G' if i==110 else 'GR')
    assert not w.errors
    assert negative(w)['missing']['R']==[12000000000]
    for key,x,reason in [('clock_ns',999999999,'freshness'),('clock_ns',1500000001,'freshness'),
                          ('witness_mono_ns',89800000021,'witness'),('received_mono_ns',1,'receive age'),
                          ('received_mono_ns',2**63,'domain'),('clock_ns',True,'domain'),
                          ('measurement_epoch',13,'identity'),('session','wrong','identity'),
                          ('type','x','identity'),('version','x','identity'),('topic','x','identity'),
                          ('runtime_generation',1,'identity')]:
        w=window()
        w.receive(dict(event(w,0,'G'),**{key:x}),raw(0,'G'))
        negative(w,reason)
    w=window()
    w.receive(dict(event(w,0,'G'),clock_ns=1199999999,witness_mono_ns=89800000022),raw(0,'G'))
    assert not w.errors
    for age,steady in [(500000000,500000000),(500000001,0),(0,500000001)]:
        w=window()
        push(w,0)
        e=event(w,1,'G')
        e.update(clock_ns=1100000000+age,received_mono_ns=90000000022,
                 checked_mono_ns=90000000022+steady,witness_mono_ns=90000000022+steady)
        # Cửa sổ có witness mới ở từng callback. Tách thử biên steady khỏi khoảng trống witness.
        if steady:
            w=window()
            e=event(w,0,'G')
            e.update(received_mono_ns=e['checked_mono_ns']-steady)
            w.receive(e,raw(0,'G'))
            negative(w,'receive age' if steady>500000000 else 'anchor age')
        else:
            w.receive(e,raw(1,'G'))
            negative(w,'freshness')
    for age in (500000000,500000001):
        w=window()
        push(w,0)
        for i in range(1,7):
            at=90000000021+i*100000000
            w.receive(envelope(w.pin,'G','sample',10**9+i*10**8,at,at),raw(i,'G'))
        t=90100000021+age
        w.receive(envelope(w.pin,'R','sample',1600000000,90600000021,t),raw(1,'R'))
        if age==500000000:
            assert not w.errors and 1 in w.results
        else:
            assert negative(w,'pair age')['not_admitted']['R']==[1100000000]
    for change,reason in [({'clock_ns':10**9},'stall'),({'witness_mono_ns':89999999999},'witness')]:
        w=window()
        push(w,0)
        w.receive(dict(event(w,1,'G'),**change),raw(1,'G'))
        negative(w,reason)
    w=window()
    push(w,0)
    push(w,2)
    stalled=negative(w,'witness gap')
    assert stalled['not_admitted']['G']==[1200000000] and 1200000000 not in stalled['missing']['G']
    for sec in (0,2147483647):
        w=window()
        w.receive(dict(event(w,0,'R'),clock_ns=sec*10**9),replace(raw(0,'R'),4,'<i',sec))
        negative(w,'anchor')
    reject(identity,SID,True,pin)
    w=window()
    push(w,1)
    negative(w,'missing anchor')

def pair(n,r=None):
    return compare(decode('G',raw(n,'G')),decode('R',r if r is not None else raw(n,'R')))

def T06():
    for n,step,phase,repeat in [(3,499,'edge',True),(4,500,'edge',False),(5,500,'half',False)]:
        result=pair(n)
        for geo in result['geometry']:
            assert (geo['intervals'],geo['phase'],geo['repeated_endpoint'])==(step,phase,repeat)
            assert geo['direction']=='CCW'
        print('PASS T06',n,result['geometry'][0])
    z = pair(3,replace(raw(3,'R'),36,'<f',-math.tau/499))
    assert not z['profile'] and not z['preserved'] and z['geometry'][1]['direction']=='CW'
    for off in (28,32,36,40,44,48,52):
        changed=replace(raw(3,'R'),off,'<f',.25)
        assert not pair(3,changed)['preserved']
        w=window()
        for i in range(3):
            push(w,i)
        push(w,3,'G')
        w.receive(event(w,3,'R'),changed)
        negative(w,'mapping/profile')

def T07():
    for x,want in [(1+2**-24,0x3f800000),(1+3*2**-24,0x3f800002),
                   (2**-150,0),(3*2**-150,2),(-0.,0x80000000),(2.**128,0x7f800000)]:
        assert rne(int.from_bytes(struct.pack('>d',x),'big'))==want
    rng = random.Random(1307)
    for _ in range(10000):
        u=rng.getrandbits(64)
        x=value(u,64)
        if math.isfinite(x):
            try:
                y=struct.pack('>f',x)
            except OverflowError:
                y=struct.pack('>f',math.copysign(math.inf,x))
            assert rne(u)==int.from_bytes(y,'big')
    z=pair(3)
    rows=z['rays']
    assert rows[30][1][:2]==[0xfff8123456780000,0xffc091a2]
    assert rows[33][3]==['invalid_near','valid'] and rows[34][3]==['no_return','valid']
    assert [rows[449+i][3][0] for i in range(10)]==['invalid']*4+['no_return','invalid_near','valid','valid','no_return','invalid']
    assert rows[450][1][:2]==[1<<63,1<<31]
    for ix,off in [(31,60),(499,2064)]:
        val=rows[ix][1 if off==60 else 2][1]
        z=pair(3,replace(raw(3,'R'),off+4*ix,'<I',val+1))
        assert z['mapping_errors']==[['ranges' if off==60 else 'intensities',ix]]
        assert z['rays'][ix][1 if off==60 else 2][3]==1
    for ix,val in [(450,0),(30,0xffc091a3)]:
        assert not pair(3,replace(raw(3,'R'),60+4*ix,'<I',val))['preserved']
    assert pair(3,raw('big','R'))['preserved']
    assert rows[31][1][4] is not None and rows[31][1][3]==0 and rows[31][1][4]!='0x0.0p+0'
    assert rows[30][1][3] is None and rows[30][1][4] is None
    print('PASS T07 10000 mẫu bit, payload, ±0, biên và ULP')

def T08():
    g,r=raw(3,'G'),raw(3,'R')
    assert len(r)==4064
    assert raw('big','R')[:4]==bytes(4)
    assert r[:4]==bytes.fromhex('00010000')
    assert decode('G',g)['extra']['world_pose'][5][5]==0x3ff0000000000000
    bad_r = [r[:-1],r+b'x',r[:3],b'\0\2'+r[2:],b'\0\0'+r[2:],r.replace(b'lidar_frame',b'wrong_frame'),
             replace(r,27,'B',1),replace(r,8,'<I',10**9),replace(r,4,'<i',-1)]
    bad_r += [replace(r,i,'<I',0xffffffff) for i in (12,56,2060,28)]
    bad_r += [replace(r,40,'<I',0x7fc00001),replace(r,44,'<I',0x7f800000)]
    bad_g = [g[:-1],g[:2],g+b'\x48\x01',g+b'\x80'*11,g+b'\x82\x01\0',g+b'\x72\x01x',
             g.replace(b'\x48\xf4\x03',b'\x48\xf3\x03',1),g.replace(b'\x68\x01',b'\x68\x02',1),
             g.replace(b'lidar_frame',b'wrong_frame'),b'x'*65537]
    # Thay sec = 1 bằng varint 2**31. Nâng đúng chiều dài của hai trường bao.
    assert g[:6]==bytes([10,g[1],10,g[3],8,1])
    bad_g += [bytes([10,g[1]+4,10,g[3]+4,8])+bytes.fromhex('8080808008')+g[6:],
              g+bytes.fromhex('51000000000000f03f')]
    for side,items in [('G',bad_g),('R',bad_r)]:
        for item in items+[raw('empty',side)]:
            reject(decode,side,item)
            w=window()
            w.receive(event(w,0,side),item)
            assert w.journal[0]['sha256']==ct.sha(item)
            if len(item)<=65536:
                assert w.journal[0]['raw']==item
            negative(w)
    print('PASS T08',len(bad_g)+len(bad_r)+2,'ca')

def T09():
    class Broken(io.BytesIO):
        def __init__(self,short):
            super().__init__()
            self.short=short
        def write(self,x):
            if self.short:
                return super().write(x[:4])
            raise OSError(122,'quota')
    for short in (True,False):
        w=window(Broken(short))
        push(w,0)
        assert negative(w,'short' if short else 'quota')['persisted']==0
        assert w.journal[1]['raw']==raw(0,'R')
    w=window()
    w.receive(event(w,0,'G'),raw(0,'G'),False)
    w.drain(90200000021)
    negative(w,'slow')
    for n in (0,1):
        w=window()
        if n:
            push(w,0)
        push(w,n,'R')
        assert len(negative(w)['unpaired'])==1
    w=window()
    for i in range(65):
        w.receive(event(w,i,'G'),raw(i,'G'),False)
    assert len(w.queue)==64
    assert negative(w,'writer/overflow')['overflow']==1 and len(w.journal)==65
    w=window()
    push(w,0)
    for i in range(1,66):
        push(w,i,'G')
    overflow=negative(w,'pair/overflow')
    assert len(overflow['unpaired'])==64 and overflow['not_admitted']['G']==[7500000000]
    reject(w.receive,event(w,1,'R'),raw(1,'R'),exc=RuntimeError)
    assert w.journal[-1]['raw']==raw(1,'R')
    negative(w,'late callback')
    # Một lỗi ghi duy nhất ở callback cuối, đủ mọi cặp, không thể báo đạt.
    class FinalWrite(io.BytesIO):
        count=0
        def write(self,data):
            self.count+=1
            if self.count==222:
                raise OSError(122,'quota')
            return super().write(data)
    w=window(FinalWrite())
    for i in range(111):
        push(w,i)
    report=negative(w,'quota')
    assert report['ray_checks']==55000 and report['persisted']==221
    assert not any(report['missing'].values()) and report['incident_indices']==[221]
    print('PASS T09 đủ cặp, bác lỗi ghi callback 222')
    # Thiếu ngay trước khi đóng, kể cả khi còn callback chờ ghi.
    w=window()
    push(w,0)
    for side in 'RG':
        w.receive(event(w,1,side),raw(1,side),False)
    assert negative(w)['persisted']==4 and 1 in w.results
    w=window()
    for i in range(257):
        w.receive(event(w,0,'G'),raw(0,'G'),False)
    assert len(w.journal)==256 and len(w.queue)==64
    cap=negative(w,'callback/overflow')
    assert cap['callbacks']==257 and cap['journal_dropped']==1 and len(cap['outcomes'])==256

def T13():
    r=ct.parse((OUT/'summary.json').read_bytes())
    assert r['window_consistent'] and not r['complete'] and not r['common_loss_excluded']
    assert r['classification']=='DIAGNOSTIC_ONLY' and r['independent_schedule'] is None
    w=window()
    for i in range(111):
        if i!=57:
            for side in 'GR':
                t=90000000000+i*90000000
                w.receive(envelope(w.pin,side,'sample' if i else 'anchor',10**9+i*10**8,t,t),raw(i,side))
    loss=negative(w,'gap')
    assert loss['observed_common_gap']==[6700000000]
    assert loss['missing']=={'G':[6700000000],'R':[6700000000]}
    (OUT/'common-loss.json').write_bytes(ct.dump(loss))
    print('PASS T13',loss['missing'])

def fixture(w,backlog):
    for n in range(111):
        for side in ('GR' if n%2 else 'RG'):
            w.receive(event(w,n,side),raw(n,side),drain=len(w.journal)<222-backlog)


def full(r):
    assert (r['callbacks'],r['persisted'],r['warmup'],r['main'],r['ray_checks'])==(222,222,10,100,55000)
    assert r['outcomes']==['paired']*222 and not any(r['missing'].values())
    assert not r['complete'] and not r['common_loss_excluded']


def F01():
    for mode in ('drain','finish','drain_now','finish_now','none'):
        for age in (0,199999999,200000000,200000001):
            w=window()
            tick=0
            w.ticks=lambda:tick
            fixture(w,2)
            assert len(w.queue)==2
            end=w.finish if mode.startswith('finish') else w.drain
            if mode.endswith('_now'):
                end(event(w,110,'G')['received_mono_ns']+age)
            else:
                tick=age
                end(None) if mode=='none' else end()
            r=w.finish()
            full(r)
            assert r['window_consistent']==(age<200000000)
            assert r['errors']==([] if age<200000000 else [[220,'writer/slow'],[221,'writer/slow']])
            print('F01',mode,age,r['window_consistent'],r['errors'])
    for mode in ('receive','drain','finish','backdated','absent','invalid','rollback','flush'):
        tick=1
        class Delayed(io.BytesIO):
            def flush(self):
                nonlocal tick
                if mode=='flush' and len(w.journal)==222:
                    tick+=200000000
        w=Window(SID,12,pin,Delayed(),ticks=lambda:tick)
        if mode!='receive':
            fixture(w,6 if mode in ('drain','finish','backdated') else 1)
        if mode=='receive':
            # Tách callback cuối để xả ngầm 5 callback trước đó.
            for n in range(111):
                for side in ('GR' if n%2 else 'RG'):
                    w.receive(event(w,n,side),raw(n,side),drain=len(w.journal) not in range(216,221))
        elif mode=='drain':
            w.drain()
        elif mode=='backdated':
            w.drain(event(w,108,'G')['received_mono_ns'])
        elif mode=='absent':
            tick=None
        elif mode=='invalid':
            w.drain(True)
        elif mode=='rollback':
            tick=0
        r=w.finish()
        full(r)
        assert not r['window_consistent']
        if mode in ('absent','invalid','rollback','backdated'):
            assert 'writer/time' in str(r['errors'])
        if mode in ('drain','finish','receive','backdated'):
            assert [216,'writer/slow'] in r['errors'] and [217,'writer/slow'] in r['errors']
        if mode=='flush':
            assert r['errors']==[[221,'writer/slow']]
        print('F01',mode,r['errors'])
    for elapsed in (1,200000000):
        tick=0
        w=Window(SID,12,pin,io.BytesIO(),ticks=lambda:tick)
        fixture(w,1)
        tick=elapsed
        r=w.finish(event(w,110,'G')['received_mono_ns'])
        full(r)
        assert r['window_consistent']==(elapsed==1)
        assert r['errors']==([] if elapsed==1 else [[221,'writer/slow']])
        print('F01 now bằng mốc nhận',elapsed,r['errors'])


def F02():
    # Mỗi chỉ số có đúng một kết quả, tách điều này khỏi tập stamp duy nhất.
    for q in ('pair','writer'):
        for size in (63,64,65):
            w=window()
            push(w,0)
            for i in range(1,size+1):
                w.receive(event(w,i,'G'),raw(i,'G'),drain=q=='pair')
            r=w.finish()
            accepted=min(size,64)
            assert r['outcomes']==['paired']*2+['waiting']*accepted+['rejected']*(size-accepted)
            assert len(r['unpaired'])==accepted and len(w.seen['G'])==accepted+1
            assert r['not_admitted']==dict(G=[7500000000] if size==65 else [],R=[])
            assert len(r['missing']['G'])==110-size and not set(r['missing']['G'])&set(r['not_admitted']['G'])
            assert r['overflow']+r['pair_overflow']==size-accepted
            if size==65:
                assert [66,q+'/overflow'] in r['errors'] and w.journal[66]['raw']==raw(65,'G')
                assert 7500000000 not in w.seen['G']
            print('F02',q,size,accepted,r['not_admitted'])
    w=window()
    push(w,0)
    push(w,1)
    push(w,1,'R')
    r=w.finish()
    assert r['outcomes']==['paired']*4+['rejected'] and r['errors']==[[4,'duplicate']]
    assert not any(r['not_admitted'].values())
    for line,side,stamp,index in ((24,'R',1100000000,8),(73,'G',7500000000,66)):
        row=ct.parse((OUT/'failures.ndjson').read_bytes().splitlines()[line-1])
        assert row['not_admitted'][side]==[stamp] and stamp not in row['missing'][side]
        assert row['outcomes'][index]=='rejected' and row['outcomes'].count('rejected')==1
        assert len(row['outcomes'])==row['callbacks']==len(row['retained'])
        assert row['outcomes'].count('waiting')==len(row['unpaired'])
        item=row['retained'][index]
        assert ct.sha(bytes.fromhex(item['raw_hex']))==item['sha']
        assert decode(side,bytes.fromhex(item['raw_hex']))['stamp']==stamp
        print('F02 dòng',line,index,row['errors'],row['not_admitted'])


def F03():
    data=(OUT/'callbacks.ndjson').read_bytes()
    for mode in ('valid','slow','late','backlog'):
        w=window()
        fixture(w,6 if mode=='backlog' else 1)
        if mode=='slow':
            w.drain(event(w,110,'G')['received_mono_ns']+200000000)
        w.finish()
        if mode=='late':
            reject(w.receive,event(w,110,'R'),raw(110,'R'),exc=RuntimeError)
        assert w.sink.getvalue()==data
        r=w.finish()
        trace=w.trace()
        (OUT/(mode+'.trace.json')).write_bytes(trace)
        replayed=reconstruct(io.BytesIO(data),window(),trace,ct.sha(trace))
        assert replayed==dict(r,original_verified=True)
        assert r['window_consistent']==(mode=='valid')
        assert r['errors']=={'valid':[],'slow':[[221,'writer/slow']],
            'late':[[222,'late callback']],'backlog':[[216,'writer/slow'],[217,'writer/slow']]}[mode]
        assert r['persisted']==222 and r['callbacks']==222+(mode=='late')
        print('F03',mode,ct.sha(trace),replayed['errors'])
    for damage in ('missing','order','time','hash','raw','verdict','closure','stale','bytes'):
        evidence=ct.parse(trace)
        if damage=='order':
            evidence['writes'][0][0]=0
        if damage=='time':
            evidence['writes'][216][1]=None
        if damage=='verdict':
            evidence['report']['window_consistent']=True
        if damage=='closure':
            del evidence['close_index']
        b=None if damage=='missing' else ct.dump(evidence)
        h=ct.sha(b or b'')
        if damage=='hash':
            h='0'*64
        if damage=='stale':
            b=(OUT/'valid.trace.json').read_bytes()
            h=ct.sha((OUT/'late.trace.json').read_bytes())
        stream={'raw':data[:-20],'bytes':b' '+data}.get(damage,data)
        result=reconstruct(io.BytesIO(stream),window(),b,h)
        assert not result['window_consistent'] and not result['original_verified']
        if damage=='bytes':
            assert result['replay_error']=='replay/stream/hash'
        print('F03 bác',damage,result['replay_error'])


failed=0
for fn in (T01,T02,T03,T04,T05,T06,T07,T08,T09,T13,F01,F02,F03):
    try:
        result=fn()
        print(result or 'PASS',fn.__name__,flush=True)
    except Exception:
        traceback.print_exc()
        failed+=1
        print('FAIL',fn.__name__,flush=True)
sys.exit(failed)
