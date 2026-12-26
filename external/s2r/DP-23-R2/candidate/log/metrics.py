from pathlib import Path as P
from hashlib import sha256
import json,gzip,os
def opened(p):
 if p.exists():return p.open('rb')
 meta=json.loads(P(str(p)+'.ref.json').read_bytes())
 blob=P(os.environ['C'])/'evidence/objects'/(meta['sha256']+'.gz')
 assert sha(blob.read_bytes())==meta['gzip_sha256']
 with gzip.open(blob) as f:
  assert sha(f.read())==meta['sha256'] and f.tell()==meta['bytes']
 return gzip.open(blob)
def contents(p):
 with opened(p) as f:return f.read()
def rows(p):
 with opened(p) as h:
  for s in h:yield json.loads(s)
def read(s):return json.loads(P(s).read_bytes())
def sha(b):return sha256(b).hexdigest()
base=P(os.environ['B'])/'baseline/final'
std=base/'SYNTHETIC'
assert len(list(std.iterdir()))==230
for name in ('final','final-session','final-parent','verify-timing2','target-empty','corrected-reject','ipc-evidence/ok','target-reject','target-success'):
 d=P(name)
 data=d/('callbacks.ndjson' if name=='final' else 'raw.ndjson')
 seen=set()
 for j,v in enumerate(rows(data)):
  i=j//2
  a=v['meta']; k=a['source']
  assert v['index']==j and k in ('G','R') and (i,k) not in seen
  seen.add((i,k))
  assert a['role']==('anchor' if i==0 else 'sample') and a['kind']=='SYNTHETIC'
  assert a['clock_ns']==10**9+i*10**8
  b=(std/f'{i}.{k}').read_bytes()
  assert len(b)==v['size'] and sha(b)==v['sha256'] and bytes.fromhex(v['raw'])==b
 assert len(seen)==222
 total=changes=0
 for i,(x,y) in enumerate(zip(rows(d/'comparison.ndjson'),rows(base/'comparison.ndjson'),strict=True),1):
  if name!='final':
   assert x.pop('n')==y.pop('index')==i
   assert y.pop('stage')==('warmup' if i<=10 else 'main')
  assert x==y and x['stamp']==10**9+i*10**8
  for k in ('G','R'):assert x[k]==sha((std/f'{i}.{k}').read_bytes())
  assert not x['mapping_errors'] and len(x['rays'])==500
  changes+=len(x['quality_changed'])
  total+=len(x['rays'])
 assert (i,total,changes)==(110,55000,221)
 print('PASS',name,'222 callback, 1 mốc, 10+100, 55000, 0 sai, 221 đổi lớp')
for name,file in [('final','final/summary.json'),('final-session','final-receipt.json'),('verify-timing2','verify/timing2.json')]:
 v=read(file)
 if name=='final':r=v
 else:
  assert v['ok'] and not v['errors']
  r=v['report']
  assert len(v['receipt']['files'])==4
  for k,h in v['receipt']['files'].items():assert sha(contents(P(name)/k))==h
  ev=json.loads(contents(P(name)/'events.json'))
  assert all(z['rx']==z['envelope']['received_mono_ns'] for z in ev['scans'])
  assert [z[3] for z in ev['log'] if z[0]=='C']==list(range(10**7,1201*10**7,10**7))
 assert r['kind']=='SYNTHETIC' and r['classification']=='DIAGNOSTIC_ONLY'
 assert r['complete'] is r['common_loss_excluded'] is False and r['window_consistent'] is True
 assert r['callbacks']==r['persisted']==222 and r['anchor']==10**9 and (r['warmup'],r['main'],r['ray_checks'])==(10,100,55000)
 print('PASS',name,'báo cáo')
assert sum(1 for x in rows(P('final/failures.ndjson')))==78
log=P('../../candidate/log/full.out').read_text().splitlines()
groups=[f'T{i:02}' for i in range(1,18)]+['F01','F02','F03','integration','incidents','supervisor','F3 R1','F1 F2 mở rộng','tình huống trùng lỗi','Unsubscribe quá hạn','Manager/SessionLink/attach','giới hạn chờ thứ tự']
for g in groups:
 assert 'PASS '+g in log,g
 print('PASS',g)
assert any(l.startswith('PASS timing2 [') for l in log)
assert not any(l.startswith(('FAIL','BLOCKED','SKIP','Traceback')) for l in log)
codes=[l.split()[0] for l in log if l.startswith('exit=')]
print(len(codes),'bước',set(codes))
assert codes==['exit=0']*26
assert len(list(P('target').glob('*.json')))==12
for file in sorted(P('target').glob('*.json')):
 a=read(file)
 assert a['expected_met'] and a==read(P('corrected')/file.name)
 print('PASS',a['name'])
