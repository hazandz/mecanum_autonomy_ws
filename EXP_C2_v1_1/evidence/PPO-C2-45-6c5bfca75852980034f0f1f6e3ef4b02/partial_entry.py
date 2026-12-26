"""Điểm vào cho kiểm toán hồ sơ dừng, không có quỹ đạo."""
import sys,os
sys.path.insert(0,os.environ['W'])
from audit import *
out=dict(pid=os.getpid(),time=time.time_ns(),sample=safe(),decision='INCONCLUSIVE',scope='Chỉ thiết kế, điều kiện và sự cố trước suy luận',pairs=0)
save('audit_started.json',out)
try:
 assert sys.flags.isolated and sys.dont_write_bytecode and __debug__
 assert not set('torch proxy candidate precision clearance metrics geometry stable_baselines3 gymnasium score once').intersection(sys.modules)
 assert len(list(P('/proc/self/task').iterdir()))==1
 for f,pin,memberset in [
  ('freeze.sha256','cb67311f13bfa1cab6a09c2d9f32efb1111f89255b97012252bad9d8df1fbc2f',set(W.iterdir())|{F/k for k in ('before.json','allowlist.json','checks.json')}),
  ('manifest.sha256','4cd82192c4d4e61456b644d69534685124ad2e4f9466c883d7eda50c34a54034',{F/k for k in 'freeze.sha256 load.json stop.json cohort.jsonl episodes.jsonl events.jsonl guard.gz trace.gz extra.gz mpl/fontlist-v3.11.0.json'.split()})]:
  assert digest(F/f)==pin
  for row in (F/f).read_text().splitlines():
   h,name=row.split('  ',1);p=canonical(name)
   assert digest(p)==h
   memberset.remove(p)
  assert not memberset
  out[f]=pin
 load=raw(F/'load.json');stop=raw(F/'stop.json')
 assert load['pid']!=os.getpid() and load['freeze']==out['freeze.sha256']
 assert stop['error']=="NameError(\"name 'checkpoint' is not defined\")"
 assert stop['c']=={'cases':0,'attempt':0,'eval':0} and stop['ticks']==0 and stop['id'] is None
 assert all((F/k).stat().st_size==0 for k in ['cohort.jsonl','events.jsonl','episodes.jsonl'])
 assert all(gzip.decompress((F/k).read_bytes())==b'' for k in ['guard.gz','trace.gz','extra.gz'])
 assert not any((F/k).exists() for k in ['finish.json','preflight.json','last.jsonl','pairs.json','hold.gz','summary.json'])
 timeline=[(F/k).stat().st_mtime_ns for k in 'checks.json freeze.sha256 load.json stop.json manifest.sha256 partial_entry.py audit_started.json'.split()]
 assert timeline==sorted(timeline)
 out.update(zero=True,load=load,stop=stop)
 pins=full()
 assert pins==raw(F/'before.json') and allowed==raw(F/'allowlist.json')
 out['integrity']=pins['all_sha']
 checks=raw(F/'checks.json')
 same(checks['flow'],source_check())
 out['source']=source_check()
 out['prior']=flow()
 assert checks['start'][0]<checks['end'][0]<load['elapsed']<stop['t'] and checks['rejections']==11
 assert len(checks['cases'])==10 and [k[0] for k in checks['cases']]==['B','B','approach','approach','stop','approach','stop','brake','approach','stop']
 cfg,streams=plan()
 assert allowed[str(D/'plan.json')]==checks['plan']
 for v,c,row in zip(cfg['validation'],cfg['cases'],checks['geometry'],strict=True):
  box=v['boxes'][c['scene']];goal=v['goal']
  assert row[0]==c['id'] and row[3]==c['stream']
  close(row[1:3],[min(c['gaps']),float(gap(goal,goal,box)[0])])
  assert min(row[1:3])>=.10
 out['geometry_min']=min(z[2] for z in checks['geometry'])
 out['design']=True
 src=get(E).read_text();runner=(W/'once.py').read_text()
 seq=ast.literal_eval(next(n.value.func.value for n in ast.parse(runner).body if isinstance(n,ast.Assign) and ast.unparse(n.targets[0])=='names')).split()
 blocks=[ast.get_source_segment(src,n) for n in ast.parse(src).body if getattr(n,'name',None) in seq]
 adapted='\n'.join(blocks).replace('env.step(a)','env.step(self.choice)')
 assert sha(adapted.encode())==read(D/'preflight.json')['adapted']
 import dis
 stores=[op.argval for op in dis.get_instructions(compile(adapted,'<R2-C39>','exec')) if op.opname=='STORE_NAME']
 assert 'checkpoint' in stores and runner.splitlines()[90].strip()=='state=checkpoint(ck,h)'
 out.update(static_stores=stores,adapted_sha=sha(adapted.encode()),root_cause='Chưa xác định vì không có ảnh chụp namespace tại điểm lỗi')
 data=[parse(v) for v in (F/'meter.jsonl').read_bytes().splitlines(keepends=True) if v.endswith(b'\n')]
 assert data[0][1]>=1224*M and data[-1][0]>stop['t']
 for v in data+[stop['usage'],safe()]:
  assert v[1]>=1088*M and v[2]>=10000 and v[3]<1500*M and v[9]<64*M
 out['samples']=len(data)
 out['partial_verified']=True
except BaseException:
 out['error']=traceback.format_exc()[-1500:]
 raise
finally:
 out['end']=sample()
 save('result.json',out)
print(out['decision'],out['partial_verified'],out['pid'],out['samples'])
