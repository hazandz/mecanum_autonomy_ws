import os,sys,uuid
from pathlib import Path
sys.path[:0]=[str(Path(__file__).resolve().parent),str(Path(__file__).resolve().parents[1]/'src')]
from processes import Trial,supervise,now,SEC
import storage as s,packet as p
from watchdog import Deadline
from contracts import dump,parse,sha
out=s.ZONE/sys.argv[1]
out.mkdir()
def empty():
 assert now()+300*SEC<int(os.environ['DEADLINE_NS'])
 assert not Path('/proc/self/task',str(os.getpid()),'children').read_text().strip()
for i,n in enumerate((35,30,5,5,15)):
 d=Deadline(0)
 assert d.ends[i]==[35,65,70,75,90][i]*SEC
 if i:d.enter(i,SEC)
 t=d.ends[i]
 assert t==(n+int(i>0))*SEC
 d.check(i,t-1)
 try:d.check(i,t)
 except ValueError:pass
 else:raise AssertionError(i)
 print('hạn',i,n,t)
for case,error in [('foreign','phase/isolation'),('extra','endpoint'),('absent','endpoint'),
 ('subscriber','endpoint'),('stale','phase/fresh'),('lost','phase/fresh'),('switch','endpoint'),('retained','endpoint')]:
 empty()
 r=supervise(Trial(case),8*SEC)
 s.save(out/(case+'.json'),dump(r))
 empty()
 print(case,r['errors'],r['exits'],flush=True)
 assert not r['ACK'] and error in r['errors'] and r['residue']=={} and set(r['owners'].values())==set(r['exits'])
for case in ('missing','truncated','wrong','missing_file','corrupt_file'):
 empty()
 key=str(uuid.uuid4())
 file=s.ZONE/'packets'/(key+'.json')
 h=s.save(file,dump(p.schema(key,p.binding())))
 s.save(file.with_suffix('.sha256'),h.encode())
 real=s.save
 def simulate(path,data):
  if path.name!='manager.json':return real(path,data)
  if case=='missing':return sha(data)
  if case=='truncated':real(path,data[:5]);return sha(data)
  if case=='wrong':
   v=parse(data)
   v['receipt']['session']=str(uuid.uuid4())
   return real(path,dump(v))
  return real(path,data)
 oldfresh=s.fresh
 def partial(path):
  if path.name=='trace.json' and case=='missing_file':raise OSError('test/missing')
  return oldfresh(path)
 s.fresh=partial
 s.save=simulate
 # Giả lập lỗi đọc tại biên xác minh, không thay nội dung đã lưu.
 original=s.load
 def corrupted(path):
  b=original(path)
  return b+b'?' if case=='corrupt_file' and path.name=='comparison.ndjson' and sys._getframe(1).f_code.co_name=='get' else b
 s.load=corrupted
 try:v=p.run(key,h,24,str(s.ZONE/'sessions'),fault='writer')
 finally:s.save,s.fresh,s.load=real,oldfresh,original
 s.save(out/(case+'.json'),dump(v))
 empty()
 assert v['accepted'] is False and v['first']=='writer/io'
 root=s.session(v['session'])
 ack=parse(s.load(root/'ACK.json'))
 assert ack['evidence']['issues'] and parse(s.load(root/'readback.json'))['ack']==sha(s.load(root/'ACK.json'))
 if case=='corrupt_file':assert ack['evidence']['files']['comparison.ndjson']['status']=='mismatch'
 if case in ('missing','wrong','truncated'):assert ack['writer'] is None
 assert ack['inner_residue']=={}
 print(case,ack['evidence']['issues'],flush=True)
