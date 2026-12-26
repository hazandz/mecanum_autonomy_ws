"""Đăng ký tệp trung gian sau khi bên đọc trực tiếp đã đóng, kiểm byte và đồng bộ trước khi dọn."""
import sys,json,hashlib,gzip,os,stat,time
from pathlib import Path as P
root=P(os.environ['D'])
blobs=root/'candidate/evidence/objects'
blobs.mkdir(exist_ok=True)
def identity(p):
 s=p.lstat()
 assert stat.S_ISREG(s.st_mode) and s.st_nlink==1 and s.st_uid==os.getuid() and p.resolve()==p
 return [str(p),s.st_uid,s.st_dev,s.st_ino,s.st_ctime_ns,s.st_size,s.st_blocks*512]
def digest(p):
 with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def sync(p):
 fd=os.open(p,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
 try:os.fsync(fd)
 finally:os.close(fd)
def compact(base):
 assert base.resolve()==base and base.is_relative_to(root/'SYNTHETIC')
 for p in sorted(base.rglob('*')):
  if p.name not in ('raw.ndjson','events.json','callbacks.ndjson','comparison.ndjson') or p.stat().st_size<100000:continue
  info=identity(p)
  assert not any(os.readlink(fd)==str(p) for fd in P('/proc/self/fd').iterdir() if fd.exists())
  key=digest(p)
  blob=blobs/(key+'.gz')
  s=os.statvfs(root)
  assert s.f_bavail*s.f_frsize>2**30+info[5]+16*2**20
  with (root/'candidate/log/cleanup.jsonl').open('a') as log:
   def record(op):
    print(json.dumps([time.monotonic_ns(),op,info,key]),file=log,flush=True)
    os.fsync(log.fileno())
   record('đăng ký')
   if not blob.exists():
    with blob.open('xb') as f:
     with gzip.GzipFile(filename='',mode='wb',fileobj=f,compresslevel=4,mtime=0) as g,p.open('rb') as src:
      while data:=src.read(262144):g.write(data)
     f.flush();os.fsync(f.fileno())
    sync(blobs)
   identity(blob)
   with gzip.open(blob) as g,p.open('rb') as src:
    while data:=src.read(65536):assert data==g.read(len(data))
    assert not g.read(1) and g.tell()==info[5]
   note=dict(original=str(p.relative_to(root)),sha256=key,bytes=info[5],gzip_sha256=digest(blob))
   ref=P(str(p)+'.ref.json')
   with ref.open('x') as f:
    json.dump(note,f);f.flush();os.fsync(f.fileno())
   sync(ref.parent)
   assert json.loads(ref.read_bytes())==note and digest(p)==key and identity(p)==info
   p.unlink()
   sync(ref.parent)
   record('đã chuyển')
if __name__=='__main__':compact(P(sys.argv[1]))
