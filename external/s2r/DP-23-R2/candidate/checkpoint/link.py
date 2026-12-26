"""Đọc ELF. --list không gọi entry hay khởi tạo Node. Tách giả thiết cho dlopen."""
from pathlib import Path as P
import re,sys,subprocess,hashlib,os,json,importlib.util
root=P.cwd()
loader=P('/lib64/ld-linux-x86-64.so.2')
ros=P('/opt/ros/jazzy')
cfg=ros/'share/rmw_implementation/cmake/export_rmw_implementationExport.cmake'
assert 'DEFAULT_RMW_IMPLEMENTATION=rmw_fastrtps_cpp' in cfg.read_text()
def digest(path):
 with path.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def output(*cmd):return subprocess.check_output(cmd).decode()
def elf(p):
 text=output('readelf','-dW',p)
 notes=output('readelf','-nW',p)
 return dict(tags=re.findall(r'\((NEEDED|RPATH|RUNPATH|SONAME)\).*?\[(.*?)\]',text),
             build_id=re.search(r'Build ID: (\w+)',notes)[1])
host=root/'native/libhost.so'
rp=dict(elf(host)['tags'])['RPATH']
base=[P(sys.executable),*[P(importlib.util.find_spec(k).origin) for k in ('mmap','_json','_ctypes','_hashlib','_queue','yaml._yaml')]]
server=[P(p) for p,h in json.loads(P('manifest.json').read_bytes())['dependencies'].values() if '/plugins/' in p or 'ogre2' in p]
server.append(ros/'opt/gz_physics_vendor/lib/gz-physics-7/engine-plugins/libgz-physics7-dartsim-plugin.so')
rmw=[ros/'lib/librmw_fastrtps_cpp.so']
types=[ros/'lib'/('lib'+k+'__rosidl_typesupport_fastrtps_cpp.so') for k in ('sensor_msgs','rosgraph_msgs')]
roles=dict(interpreter=base,observer=base+[host]+rmw,bridge=base+[host]+rmw+types,
 collector=base+[host,root/'native/libingress.so']+rmw+types,server=base+[host,root/'native/libprobe.so']+server,
 ipc=[root/'simtest/ipc.so'],partition=[root/'partition/name'])
files={};roots={};metadata={};dynamic=[]
for lib in dict.fromkeys(x for v in roles.values() for x in v):
 args=[]
 if lib in server+rmw+types:
  args=['--library-path',rp]
  dynamic.append(str(lib))
 out=output(loader,*args,'--list',lib)
 paths={lib.resolve(strict=True)}
 for line in out.splitlines():
  if 'linux-vdso' in line:continue
  if line.strip()=='statically linked':
   assert not any(tag=='NEEDED' for tag,v in elf(lib)['tags'])
   continue
  path=P(line.split('=>')[-1].strip().split()[0])
  assert path.is_absolute(),line
  paths.add(path.resolve(strict=True))
 roots[str(lib)]=sorted(map(str,paths))
 print(lib,len(paths),flush=True)
 for path in sorted(paths):
  name=str(path)
  if name in files:continue
  s=path.stat()
  assert s.st_uid in (0,os.getuid()) and not s.st_mode&0o022
  files[name]=digest(path)
  metadata[name]=elf(path)
  assert path.stat().st_ctime_ns==s.st_ctime_ns
packages={}
for line in output('dpkg-query','-W','-f=${binary:Package}\t${Version}\n').splitlines():
 name,version=line.split('\t')
 packages[name]=version
for f in P('/var/lib/dpkg/info').glob('*.list'):
 pkg=f.name[:-5]
 if pkg not in packages:continue
 for line in f.read_text(errors='replace').splitlines():
  if line.startswith('/lib/'):line='/usr'+line
  if line in metadata:metadata[line].update(package=pkg,version=packages[pkg])
for path,entry in metadata.items():
 if 'version' not in entry:
  if path==sys.executable:entry.update(version=sys.version,package='DP-14')
  elif '/yaml/' in path:
   import yaml
   entry.update(package='PyYAML',version=yaml.__version__)
  else:entry.update(package='ELF',version='build-id/'+entry['build_id'])
  print('Định danh ngoài dpkg',path,entry['version'])
 for tag,needed in entry['tags']:
  if tag=='NEEDED':
   for deps in roots.values():
    if path in deps:
     assert len([d for d in deps if P(d).name==needed or dict(metadata[d]['tags']).get('SONAME')==needed])==1,(path,needed)
print('Tổng',len(files))
with P('link.json').open('x') as f:
 json.dump(dict(roots=roots,files=files,elf=metadata,roles={k:list(map(str,v)) for k,v in roles.items()},
  loader=str(loader.resolve()),dynamic=dynamic,search=rp,config={str(cfg):digest(cfg)}),f,sort_keys=True)
