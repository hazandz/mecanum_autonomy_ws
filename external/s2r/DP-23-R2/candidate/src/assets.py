"""Chỉ dẫn xuất từ tập byte đã khóa. Không cài hay nạp plugin."""
from pathlib import Path
import difflib,os,sys,stat,re,yaml
import xml.etree.ElementTree as ET
C=Path(__file__).resolve().parents[1]
REF=Path('/__S2R_A__/DP-23/candidate')
sys.path.insert(0,str(REF/'r1/src'))
import contracts as ct
from wire import require
STARTUP_HASH=None
R=Path('/opt/ros/jazzy')
D=REF/'derived'
MAN=C/'manifest.json'
W=ct.ROBOT+'worlds/b2_training_arena.sdf'
M=ct.ROBOT+'models/mecanum_b2/model.sdf'
def shape(root):
 return (root.tag,root.attrib,(root.text or '').strip(),[shape(x) for x in root])
def asset_map():
 origin,m,c,s=ct.canonical()
 ct.validate_v3(m,c,s)
 src={k:ct.read(ct.INPUT,k) for k in origin['files']}
 out={k:v for k,v in src.items() if '/meshes/' in k or k==M[:-3]+'config'}
 for key,tag,old,new,pat in [
  (W,'world','gz::sim::systems::UserCommands',b'',rb'    <plugin filename="gz-sim-user-commands-system"[^>]+/>\n'),
  (M,'model','mecanum_sim_backend::BackendSystem',b'    <plugin filename="libprobe.so" name="Probe"/>\n',rb'    <plugin filename="mecanum_sim_backend_system".*?</plugin>\n')]:
  expected=ET.fromstring(src[key])
  node=expected.find(tag)
  target,=node.findall("plugin[@name='"+old+"']")
  node.remove(target)
  if new:node.append(ET.fromstring(new))
  value,count=re.subn(pat,new,src[key],flags=re.S)
  require(count==1 and shape(ET.fromstring(value))==shape(expected),'XML')
  out[key]=value
 bridge=out[ct.BRIDGE]=src[ct.BRIDGE].split(b'- ros_topic_name: /mecanum/')[0]
 rows=yaml.load(bridge,Loader=ct.Strict)
 require(rows==yaml.load(src[ct.BRIDGE],Loader=ct.Strict)[:2] and
  [(x['gz_topic_name'],x['ros_topic_name'],x['direction'],x['qos_profile']) for x in rows]==
  [('/clock','/clock','GZ_TO_ROS','CLOCK'),('/b2/scan','/scan','GZ_TO_ROS','SENSOR_DATA')],'bridge')
 w=ET.fromstring(out[W]).find('world')
 a=ET.fromstring(out[M]).find('model')
 require(w.get('name')=='b2_training_arena' and w.findtext('include/uri')=='model://mecanum_b2'
  and w.findtext('physics/max_step_size')=='0.01' and w.findtext('plugin/render_engine')=='ogre2'
  and a.findtext('static')=='false' and a.get('name')=='mecanum_b2','scene')
 require(set(x.text for x in a.iter('uri'))=={'model://'+k for k in out if '/meshes/' in k},'uri')
 require(ET.fromstring(out[M[:-3]+'config']).findtext('sdf')=='model.sdf','model')
 deps={}
 def add(p,root=R):
  f=p.resolve(strict=True)
  require(f.is_relative_to(root) and f.is_file() and not f.stat().st_mode&0o022 and
   f.stat().st_uid==(0 if root==R else os.getuid()),'path '+str(p))
  deps[str(p)]=[str(f),ct.sha(f.read_bytes())]
 for x in w.findall('plugin'):
  add(R/'opt/gz_sim_vendor/lib/gz-sim-8/plugins'/('lib'+x.get('filename')+'.so'))
 for path in ['gz_sim_vendor/lib/libgz-sim8.so.8.11.0','gz_msgs_vendor/lib/libgz-msgs10.so.10.3.2',
              'gz_rendering_vendor/lib/libgz-rendering8-ogre2.so','sdformat_vendor/lib/libsdformat14.so.14.9.0',
              'gz_transport_vendor/lib/libgz-transport13.so']:
  add(R/'opt'/path)
 bridge_exe=R/'lib/ros_gz_bridge/parameter_bridge'
 require(os.access(bridge_exe,os.X_OK),'exec')
 add(bridge_exe)
 for n,v in [('sensor_msgs','5.3.8'),('ros_gz_bridge','1.0.22')]:
  p=R/'share'/n/'package.xml'
  add(p)
  require(ET.parse(p).findtext('version')==v,n)
 add(R/'lib/libros_gz_bridge.so')
 for n in ('probe','ingress','host'):add(C/'native'/('lib'+n+'.so'),C)
 manifest=dict(schema='dp15.derived/1',scene=ct.A,status='DIAGNOSTIC_ONLY',source=origin,
  files={k:ct.sha(v) for k,v in out.items()},dependencies=deps,seed=20261029,randomization=False,
  resource_roots=[str(D),str(D/ct.ROBOT/'models')],plugin_root=str(C/'native'),
  startup=dict(headless=True,paused=False,owners=1,approved=STARTUP_HASH is not None))
 return src,out,ct.dump(manifest)
def verify():
 src,out,data=asset_map()
 if STARTUP_HASH is not None:require(ct.sha(data)==STARTUP_HASH,'startup/hash')
 require(ct.read(C,'manifest.json')==data and not MAN.stat().st_mode&0o077,'derived/binding')
 want=dict(out,**{'manifest.json':ct.read(D,'manifest.json')})
 require(ct.sha(want['manifest.json'])=='df7a01e34d473b3617cb84d8f38d5535a549da070953e0aeeafc07225ffb6d5d','reference')
 files=set()
 for p in D.rglob('*'):
  s=p.lstat()
  require(p.resolve()==p and s.st_uid==os.getuid() and not s.st_mode&0o077,'ownership')
  if stat.S_ISDIR(s.st_mode):continue
  require(stat.S_ISREG(s.st_mode) and s.st_nlink==1,'inode')
  files.add(str(p.relative_to(D)))
 require(files==set(want) and all(ct.read(D,k)==v for k,v in want.items()),'inventory')
 return ct.sha(data)
if __name__=='__main__':
 with MAN.open('xb') as f:
  f.write(asset_map()[2])
  f.flush()
  os.fsync(f.fileno())
 print(verify())
