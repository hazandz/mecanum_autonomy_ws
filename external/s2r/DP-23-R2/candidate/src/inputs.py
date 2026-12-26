import os,stat,hashlib,sys,json,time
from pathlib import Path
A,C,W=map(lambda k:Path(os.environ[k]),'ACW')
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def check(p):
 s=p.lstat()
 assert s.st_uid==os.getuid() and not s.st_mode&0o022,p
 if stat.S_ISDIR(s.st_mode):return False
 assert stat.S_ISREG(s.st_mode) and s.st_nlink==1,p
 return True
def tree(p):
 assert not check(p)
 for f in sorted(p.iterdir()):
  if f==A/'DP-14/venv/lib64':
   assert f.is_symlink() and f.readlink()==Path('lib') and f.lstat().st_uid==os.getuid()
   yield f,'link:lib'
  elif check(f):yield f,sha(f)
  else:yield from tree(f)
def manifest(root,h):
 p=root/'SHA256SUMS'
 assert check(p) and sha(p)==h
 rows=[line.split('  ',1) for line in p.read_text().splitlines()]
 d={k:v for v,k in rows}
 assert len(d)==len(rows)
 return d
r=A/'DP-13-R1/candidate'
d=A/'DP-10-R1/candidate'
for p in [A,A/'DP-10-R1',d,A/'DP-13-R1',r,A/'DP-14',C.parent,C]: assert not check(p)
pin=manifest(r,'a90987f92c72699c8a48479dbe89876d1f9c3b5df366d1ead16c4889da843a2d')
base=manifest(d,'81a39e48adbd2810b04bd074a2a3e264085f875ab1d935c937bea0dd0ae54b68')
assert len(pin)==821 and pin['changes.patch']=='13540949af92c2a99f4d40d3392622a635884c125c432029bcc27303cdad8981'
assert {str(p.relative_to(r)):h for p,h in tree(r) if p.name!='SHA256SUMS' or p.parent!=r}==pin
snap=dict(tree(A/'DP-14'))
snap.update(tree(A/'DP-13-R1'))
assert snap[r.parent/'AUDIT.md']=='aef4b0a19207d24036d4a324d67b27e9959f3d863f955ade0f1ede1190f6a48c'
assert snap[A/'DP-14/t01.log']=='bc2e5617e1360f495fc1eb620780501a34dd53b1d8ac2151c3adb859cac28215'
snap[d/'SHA256SUMS']=sha(d/'SHA256SUMS')
for k,h in pin.items():
 if k.startswith('baseline/') and k!='baseline/SHA256SUMS':
  name=k[9:]
  p=d/name
  for folder in p.relative_to(d).parents:assert not check(d/folder)
  assert base[name]==h and check(p) and sha(p)==h,k
  snap[p]=h
  if name.startswith(('inputs/','head/')):
   f=W/'ros2_ws/src'/name.split('/',1)[1]
   if name.endswith('/asset_manifest.json'):f=W/'artifacts/simulation/roadmap_b_b2/asset_manifest.json'
   assert f.resolve()==f and check(f) and sha(f)==h,f
   snap[f]=h
def copy(p,q):
 if sys.argv[1]=='pre':
  q.parent.mkdir(parents=True,exist_ok=True)
  with q.open('xb') as out:out.write(p.read_bytes())
 assert check(q) and p.read_bytes()==q.read_bytes()
for k in [*pin,'SHA256SUMS']:
 if not k.startswith('evidence/'):copy(r/k,C/'r1'/k)
copy(A/'DP-14/t01.py',C/'r1/t01_original.py')
data=''.join(h+'  '+str(p)+'\n' for p,h in sorted(snap.items()))
dest=C/'inputs.sha256'
if sys.argv[1]=='pre':
 with dest.open('x') as out:out.write(data)
assert data==dest.read_text()
print('PASS',len(pin),len(snap),sha(dest),time.monotonic())
