from pathlib import Path as P
import hashlib,os,json
c=P(__file__).resolve().parents[1]
a=c.parent.parent
r=a/'DP-23-R1/candidate'
s=c/'evidence'
for name,n,key in [('ipcfinal',28,1),('abfinal',24,2),('whole',21,1),('repeat',12,1),('partition',2,0)]:
 def names(base):
  lines=(base/'log'/(name+'.out')).read_text().splitlines()
  return [line.split()[:key] for line in lines if len(line.split())>key and line.split()[key] in ('PASS','FAIL')]
 old,new=names(r),names(c)
 print(name,len(new),new)
 assert old==new and len(new)==n
for name in ('corrective2','isolation','p02','reg/ab','reg/process-final','reg/target','reg/corrected'):
 def names(base):return sorted(p.name for p in (base/'evidence'/name).glob('*.json'))
 print(name,len(names(c)),names(c))
 assert names(c)==names(r)
assert (r/'log/metrics.out').read_bytes()==(c/'log/metrics.out').read_bytes()
print('Các dòng kết quả metrics khớp R1.')
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
fixtures=s/'reg/final/SYNTHETIC'
ref=a/'DP-23/baseline/final/SYNTHETIC'
rows={f.name:[f.stat().st_size,sha(f)] for f in fixtures.iterdir()}
assert len(rows)==230 and rows=={f.name:[f.stat().st_size,sha(f)] for f in ref.iterdir()}
print('Số fixture và byte',len(rows),sum(v[0] for v in rows.values()),hashlib.sha256(json.dumps(rows,sort_keys=True).encode()).hexdigest())
for k in ('callbacks.ndjson','comparison.ndjson','summary.json'):
 p=ref.parent/k
 print(k,p.stat().st_size,sha(p))
