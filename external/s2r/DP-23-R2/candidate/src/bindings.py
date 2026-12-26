"""Đối chiếu ảnh thực thi, môi trường và bảng thư viện. Không tự sinh quyền."""
from pathlib import Path
import os,sys,stat,hashlib
from contracts import parse,sha,dump
from wire import require
import assets
LINK=assets.C/'link.json'
LINK_DIGEST='886ac8828efe3f008b044102a7e089224f6431aa7c4399b2a730c418b4f8e319'
def check(path,want):
 p=Path(path)
 s=p.lstat()
 require(stat.S_ISREG(s.st_mode) and p.resolve()==p and s.st_uid in (0,os.getuid()) and
         not s.st_mode&0o022 and (s.st_uid==0 or s.st_nlink==1),'binding/path')
 with p.open('rb') as f:
  require(os.path.samestat(s,os.fstat(f.fileno())) and hashlib.file_digest(f,'sha256').hexdigest()==want
          and p.lstat().st_ctime_ns==s.st_ctime_ns,'binding/hash')

def startup(raw,authorized_hash,live):
 # Phê duyệt startup là dữ liệu từ quyết định riêng trước freeze.
 # Digest phiên và freeze do Owner ghim ở ngoài, không nhúng vào manifest.
 actual=parse(raw)['startup']
 require(actual==dict(headless=True,paused=False,owners=1,approved=live) and
         actual['approved'] is live and (not live and authorized_hash is None or live and authorized_hash==sha(raw)),'startup/locked')

def expected_env(home,domain,partition):
 return dict(LC_ALL="C.UTF-8",GIT_OPTIONAL_LOCKS="0",HOME=str(home),TMPDIR=str(home),XDG_CACHE_HOME=str(home),ROS_DOMAIN_ID=str(domain),
    ROS_AUTOMATIC_DISCOVERY_RANGE='LOCALHOST',GZ_PARTITION=partition,GZ_IP='127.0.0.1',
    AMENT_PREFIX_PATH=str(assets.R),GZ_SIM_RESOURCE_PATH=os.pathsep.join(map(str,[assets.D,assets.D/assets.ct.ROBOT/'models'])),
    GZ_SIM_SYSTEM_PLUGIN_PATH=str(assets.C/'native'))

def required(role):
 raw=LINK.read_bytes()
 require(sha(raw)==LINK_DIGEST,'library/catalogue')
 table=parse(raw)
 for p,h in table['config'].items():check(p,h)
 require(role in table['roles'],'library/role')
 paths=set()
 for k in table['roles'][role]:
  group=table['roots'][k]
  require(str(Path(k).resolve(strict=True)) in group,'library/root')
  paths.update(group)
 require(table['loader'] in paths and all(table['elf'][p]['version'] for p in paths),'library/metadata')
 return {p:table['files'][p] for p in sorted(paths)}

def compare(row,role,pid,exe,env,want):
 require(row['role']==role and row['pid']==pid and row['exe']==exe,'owner/image')
 require(row['env']==sha(dump(env)),'owner/env')
 require(row['verified']==want and bool(want),'owner/libraries')
 require(row['manifest']==sha(assets.MAN.read_bytes()),'owner/manifest')

def effective(role,home,domain,part):
 env=expected_env(home,domain,part)
 require(dict(os.environ)==env,'owner/env')
 wanted=required(role)
 inventory=mapped()
 verify_maps(wanted,inventory)
 return dict(role=role,pid=os.getpid(),exe=sha(Path('/proc/self/exe').read_bytes()),
  env=sha(dump(dict(os.environ))),verified=wanted,manifest=sha(assets.MAN.read_bytes()))

def mapped():
 inventory={}
 for line in Path('/proc/self/maps').read_text().splitlines():
  cols=line.split(None,5)
  if 'x' not in cols[1]:continue
  if len(cols)==6 and cols[5] in ('[vdso]','[vsyscall]'):continue
  require(len(cols)==6 and cols[5].startswith('/') and 'w' not in cols[1],'library/unknown')
  path=cols[5]
  s=Path(path).stat()
  require(int(cols[4])==s.st_ino and tuple(int(i,16) for i in cols[3].split(':'))==
    (os.major(s.st_dev),os.minor(s.st_dev)),'owner/maps')
  inventory[path]=s
 return inventory

def verify_maps(wanted,inventory):
 require(set(wanted)<=set(inventory),'library/unverified')
 # Không chấp nhận DSO ngoài binding, kể cả plugin nạp muộn.
 require(set(inventory)<=set(wanted),'library/unknown')
 for p,h in wanted.items():
  check(p,h)
  require(os.path.samestat(inventory[p],Path(p).stat()),'library/replaced')
