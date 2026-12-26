import hashlib,json,os,sys
from pathlib import Path as P
c=P(__file__).resolve().parents[1]
def digest(p):
 with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
report={}
for number,base in enumerate([c/'checkpoint/round1',c],1):
 rows={}
 done=set()
 size=0
 for line in (base/'log/cleanup.jsonl').read_text().splitlines():
  t,op,info,key=json.loads(line)
  if op=='đã chuyển':
   assert info[0] not in done
   done.add(info[0]);size+=info[-2]
 for f in sorted((base/'log').glob('*.time')):
  if f.stem=='summary':continue
  cmd,*samples,end=list(map(json.loads,f.read_text().splitlines()))
  assert type(end)==dict
  out=f.with_suffix('.out')
  rows[f.stem]=dict(log=out.stat().st_size,sha256=digest(out),start=cmd[3],end=end['end'][0],
   peak=end['peak'],free=end['low'],min_inode=min([cmd[-1]]+[r[-1] for r in samples]),code=end['exit'])
 report[number]=dict(batches=rows,cleaned=len(done),raw=size,peak=max(r['peak'] for r in rows.values()),low=min(r['free'] for r in rows.values()))
 print(number,{k:v for k,v in report[number].items() if k!='batches'},[(key,r['code']) for key,r in rows.items() if r['code']])
meta={}
for f in c.rglob('*.ref.json'):
 r=json.loads(f.read_bytes())
 path=c/'evidence/objects'/(r['sha256']+'.gz')
 meta[r['sha256']]=dict(raw=r['bytes'],compressed=path.stat().st_size,gzip_sha256=r['gzip_sha256'])
print('Đối tượng',len(meta),sum(r['compressed'] for r in meta.values()))
with (c/'summary.json').open('x') as f:json.dump(dict(rounds=report,objects=meta),f,indent=1)
