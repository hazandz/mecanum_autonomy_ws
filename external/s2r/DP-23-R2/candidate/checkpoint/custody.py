from pathlib import Path as P
import hashlib,sys,stat,os,time,json
c=P(__file__).resolve().parents[1]
d=c.parent
def digest(p):
 with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def usage():
 s=os.statvfs(d)
 n=sum(f.lstat().st_blocks*512 for f in [d,*d.rglob('*')])
 t=time.monotonic_ns()
 print('monotonic_ns',t,'block_bytes',n,'free',s.f_bavail*s.f_frsize,'inode',s.f_favail,flush=True)
 assert t<28867343680591 and n<384*2**20 and s.f_bavail*s.f_frsize>2**30+8388608
def save(p,data):
 with p.open('xb') as f:f.write(data);f.flush();os.fsync(f.fileno())
 assert p.read_bytes()==data
 fd=os.open(p.parent,os.O_RDONLY|os.O_DIRECTORY)
 try:os.fsync(fd)
 finally:os.close(fd)
def entries():
 for p in sorted(c.rglob('*')):
  s=p.lstat()
  assert s.st_uid==s.st_gid==os.getuid()==1000 and (stat.S_ISDIR(s.st_mode) or stat.S_ISREG(s.st_mode) and s.st_nlink==1) and not s.st_mode&63,p
  yield p
def sums():
 return ''.join(digest(p)+'  '+str(p.relative_to(c))+'\n' for p in entries() if p.is_file() and p!=c/'SHA256SUMS').encode()
def tree():
 out={}
 for p in [c,*entries()]:
  s=p.lstat()
  assert stat.S_IMODE(s.st_mode) in (0o400,0o500)
  out[str(p.relative_to(c))]=[s.st_ino,s.st_mode,s.st_size,s.st_mtime_ns,s.st_nlink,s.st_uid,s.st_gid]
 return json.dumps(out).encode()
usage()
m=c/'SHA256SUMS'
f=d/'freeze.tree'
if sys.argv[1]=='freeze':
 assert not (d/'LIVE').exists() and not (d/'draft').exists() and not list((d/'tmp').iterdir())
 save(m,sums())
 for p in reversed(list(entries())):
  p.chmod(0o500 if p.is_dir() or p.stat().st_mode&0o100 else 0o400)
 c.chmod(0o500)
 save(f,tree())
 f.chmod(0o400)
assert m.read_bytes()==sums() and tree()==f.read_bytes()
for p in [m,f]:print(p,digest(p),len(m.read_text().splitlines()) if p==m else len(json.loads(f.read_bytes())))
usage()
