"""Không nhận gốc tùy ý. Hai miền ghi riêng. Không khởi tạo vùng Live."""
import os,stat,uuid,fcntl
from pathlib import Path
from wire import require
from contracts import sha
BASE=Path('/__S2R_A__/DP-23-R2')
ZONE=BASE/'SYNTHETIC'

_pins={}
def directory(p):
 require(p.is_absolute() and p.is_relative_to(BASE) and p.resolve(strict=True)==p,'path')
 for item in [p,*p.parents]:
  st=item.lstat()
  require(stat.S_ISDIR(st.st_mode) and st.st_uid in (0,os.getuid()) and not st.st_mode&2,'directory')
  if item.is_relative_to(BASE):
   require(st.st_uid==os.getuid() and stat.S_IMODE(st.st_mode)==0o700,'private')
   require(_pins.setdefault(item,(st.st_dev,st.st_ino))==(st.st_dev,st.st_ino),'directory/replaced')
 return p

def pin(p):
 directory(p)
 return _pins[p]

def session(sid):
 require(str(uuid.UUID(sid))==sid and uuid.UUID(sid).version==4,'session/id')
 return directory(ZONE/'sessions')/sid

def check_file(fd):
 s=os.fstat(fd)
 require(stat.S_ISREG(s.st_mode) and s.st_nlink==1 and s.st_uid==os.getuid()
         and stat.S_IMODE(s.st_mode)==0o600,'private/file')

def folder(p):
 require(p.is_relative_to(ZONE),'zone')
 fd=os.open(directory(p),os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
 try:
  confirm(p,fd)
  return fd
 except BaseException:
  os.close(fd)
  raise

def confirm(p,fd):
 s=os.fstat(fd)
 require(pin(p)==(s.st_dev,s.st_ino) and s.st_uid==os.getuid() and
         stat.S_IMODE(s.st_mode)==0o700,'directory/replaced')

def create(p):
 fd=folder(p.parent)
 try:
  os.mkdir(p.name,0o700,dir_fd=fd)
  s=os.stat(p.name,dir_fd=fd,follow_symlinks=False)
  require(pin(p)==(s.st_dev,s.st_ino),'mkdir/replaced')
  confirm(p.parent,fd)
  os.fsync(fd)
 finally:os.close(fd)

def load(p):
 fd=folder(p.parent)
 try:
  with os.fdopen(os.open(p.name,os.O_RDONLY|os.O_NONBLOCK|os.O_NOFOLLOW,dir_fd=fd),'rb') as f:
   check_file(f.fileno())
   data=f.read()
   require(os.path.samestat(os.fstat(f.fileno()),p.lstat()),'read/replaced')
   confirm(p.parent,fd)
   return data
 finally:os.close(fd)

# Đề xuất giới hạn hồ sơ, còn phải duyệt dung lượng filesystem riêng.
QUOTA=96*1024**2
LIMITS={'raw.ndjson':12,'events.json':16,'trace.json':8,'comparison.ndjson':20,
        'manager.json':8,'supervisor.json':20,'ACK.json':8}
FLOOR=1024**3
M=1024**2
def room(path,amount):
 s=os.statvfs(path)
 require(s.f_bavail*s.f_frsize>=FLOOR+amount,'quota/filesystem')
def budget(used,growth,reserve):
 require(0<=used and 0<=growth and 0<=reserve and used+growth+reserve<=QUOTA,'quota/session')
def charge(path,count):
 # Tuần tự hóa theo thư mục phiên, kể cả khi hai writer cùng mở.
 parent=path.parent
 root=parent.parent if parent.name=='writer' else parent
 fd=folder(root)
 try:
  fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
  block=os.statvfs(root).f_frsize
  growth=((count+block-1)//block)*block
  reserve=0
  if root.parent==ZONE/'sessions':
   used=root.stat().st_blocks*512
   for f in root.rglob('*'):
    s=f.lstat()
    require((stat.S_ISREG(s.st_mode) and s.st_nlink==1 or stat.S_ISDIR(s.st_mode)) and s.st_uid==os.getuid(),'quota/type')
    used+=max(s.st_size,s.st_blocks*512)
   reserve=(32 if parent.name=='writer' else 10 if path.name=='supervisor.json' else 1 if path.name in ('ACK.json','pending.json') else 0)*M
   budget(used,growth,reserve)
  room(root,growth+reserve)
  return fd
 except BaseException:
  os.close(fd)
  raise

class Checked:
 def __init__(self,path,file):
  self.path,self.file=path,file
  self.left=LIMITS.get(path.name,1)*1024**2
 def __getattr__(self,name):return getattr(self.file,name)
 def __enter__(self):return self
 def __exit__(self,*args):self.file.close()
 def verify(self):
  fd=self.file.fileno()
  check_file(fd)
  require(os.readlink('/proc/self/fd/'+str(fd))==str(self.path) and
          os.path.samestat(os.fstat(fd),self.path.lstat()),'writer/replaced')
  parent=self.path.parent
  info=parent.lstat()
  require(_pins[parent]==(info.st_dev,info.st_ino) and stat.S_IMODE(info.st_mode)==0o700,"writer/replaced")
 def write(self,data):
  require(len(data)<=self.left,'quota')
  self.verify()
  lock=charge(self.path,len(data))
  try:
   n=self.file.write(data)
   require(n==len(data),'short write')
  finally:os.close(lock)
  self.left-=n
  self.verify()
  return n

def fresh(p):
 fd=folder(p.parent)
 try:
  f=os.fdopen(os.open(p.name,os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW|os.O_WRONLY,0o600,dir_fd=fd),'wb',buffering=0)
  try:
   confirm(p.parent,fd)
   check_file(f.fileno())
   os.fsync(fd)
   return Checked(p,f)
  except BaseException:
   f.close()
   raise
 finally:os.close(fd)

def save(p,b):
 with fresh(p) as f:
  require(f.write(b)==len(b),'short/write')
  f.flush()
  os.fsync(f.fileno())
  f.verify()
 sync(p.parent)
 require(load(p)==b,'readback/'+p.name)
 return sha(b)

def sync(p):
 fd=folder(p)
 try:os.fsync(fd)
 finally:os.close(fd)

def environment(root):
 return dict(HOME=str(root),TMPDIR=str(root),XDG_CACHE_HOME=str(root),LC_ALL='C.UTF-8',GIT_OPTIONAL_LOCKS='0')

def enter(root,expected):
 require(root.parent==ZONE/'sessions' and pin(root)==expected,'session/path')
 fd=folder(root)
 try:os.fchdir(fd)
 finally:os.close(fd)
 require(Path.cwd()==root and pin(root)==expected,'cwd')
 os.environ.clear()
 os.environ.update(environment(root))

def reserve(sid):
 root=session(sid)
 create(root)
 sync(root.parent)
 return root,pin(root)
