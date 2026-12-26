"""Kiểm từ đầu đến cuối. Mỗi lời gọi dùng một tiến trình chuyên trách."""
import sys,os,time,uuid,select,math
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
import manager as m, packet as p, storage as s
from packet import now,sha,dump,parse,SEC
from supervisor import Port
assert not m.RUNTIME and sys.flags.isolated and sys.dont_write_bytecode
zone=s.ZONE
out=zone/'whole'
out.mkdir()
fake=out/'fake-freeze'
fake.mkdir()
fake.chmod(0o500)
alias=out/'redirect'
alias.symlink_to(fake)
try:s.directory(alias)
except ValueError:pass
else:raise AssertionError('redirect')
dest=str(zone/'sessions')
links=p.binding()
q=math.sqrt(.5)
obs=m.physics([0.]*6+[1.,0.,0.,0.,1.,0.,q,0.,0.,q])
assert all(abs(a-b)<1e-12 for a,b in zip(obs['twist_body'],[0,-1,0,1,0,0]))
assert not any(v for k,v in m.rmw_info([2**64-1]*2+[0,0]).items() if k.endswith('_available'))
st=m.Stability(1,2)
for i in range(21):st.add((1,2),i,i*10**7,[i*.0004]+[0.]*11)
assert st.base[0]==.008 and st.base[-1]==200000000
try:st.add((1,2),21,210000000,[-.005]+[0.]*11)
except ValueError as e:assert str(e)=='drift'
else:raise AssertionError('drift')
trace=[]
Port(True,trace).subreaper()
def empty():
 assert not Path('/proc/self/task',str(os.getpid()),'children').read_text().strip()
def attempt(case,key,h,domains,path=dest,fault=''):
 empty()
 t=now()
 assert t+110*SEC<28867343680591
 children=[]
 a,b=os.pipe()
 for domain in domains:
  pid=os.fork()
  if not pid:
   os.close(b)
   os.read(a,1)
   os.close(a)
   try:result=p.run(key,h,domain,path,fault=fault)
   except Exception as e:result=dict(error=type(e).__name__,detail=str(e))
   s.save(out/(case+str(domain)+'.result'),dump(result))
   os._exit(0)
  children.append((pid,os.pidfd_open(pid),domain))
 os.close(a)
 os.close(b)
 results=[]
 for pid,fd,domain in children:
  assert select.select([fd],[],[],max(0,(t+95*SEC-now())/SEC))[0],'watchdog'
  info=os.waitid(os.P_PIDFD,fd,os.WEXITED|os.WNOHANG)
  assert info.si_pid==pid and info.si_uid==os.getuid() and info.si_code==os.CLD_EXITED
  os.close(fd)
  status=info.si_status
  assert status==0
  result=parse(s.load(out/(case+str(domain)+'.result'))) if not status else dict(crash=status)
  print(case,domain,pid,'reap',status,result,flush=True)
  results.append(result)
 empty()
 s.save(out/(case+'.trace'),dump(dict(start=t,end=now(),children=children,results=results,residue={},key=key,domains=domains)))
 return results

def test(case):
 key=str(uuid.uuid4())
 doc=p.schema(key,links)
 invalid=case in ['hash','version','binding','mode','id','rights','output','fake','alias','existing','permission']
 if case=='version':doc['schema']='dp21.packet/2'
 if case=='binding':doc['binding']={}
 if case=='mode':doc['mode']='LIVE'
 if case=='id':doc['id']=str(uuid.uuid4())
 if case=='rights':doc['approved']=True
 file=zone/'packets'/(key+'.json')
 h=s.save(file,dump(doc))
 s.save(file.with_suffix('.sha256'),h.encode())
 if case=='permission':file.chmod(0o400)
 if case=='hash':h='0'*64
 target=dict(alias=str(alias),fake=str(fake),output=dest+'/..',existing=str(zone/'reg')).get(case,dest)
 fault=case if case in ('crash','writer','missing','corrupt','wrong','timeout','slow_ack','hang_ack') else ''
 results=attempt(case,key,h,[12,13] if case=='race' else [12],target,fault)
 state=zone/'state'/key
 assert list(fake.iterdir())==[]
 if invalid:
  assert 'error' in results[0] and results[0]['error']=='ValueError' and not state.exists()
  print(case,'PASS 0 consume 0 launch')
  return
 ctx=parse(s.load(state))
 sid=ctx['session']
 root=s.session(sid)
 assert ctx['sha256']==h and ctx['packet']==key
 launches=[f for f in (zone/'sessions').glob('*/launch.json') if parse(s.load(f))['packet']==key]
 assert len(launches)==int(case!='crash')
 if launches:
  assert launches==[root/'launch.json']
  r=parse(s.load(root/'supervisor.json'))['result']
  assert r['residue']=={} and len(r['exits'])==len([e for e in r['trace'] if e[1]=='reap'])
  assert r['start']==ctx['start'] and r['end']<ctx['end']
  print(case,'exit',r['exits'],'tồn dư',r['residue'],'hạn',r['hard'],'lỗi',r['errors'])
  if case not in ('writer','timeout'):assert r['ACK'] and not r['errors']
  if case=='timeout':assert 'timeout' in r['errors'] and -9 in r['exits'].values()
  if case=='writer':assert r['first']=='writer/io'
  if case in ('ok','race','timeout','writer'):
   ack=parse(s.load(root/'ACK.json'))
   assert sha(s.load(root/'ACK.json'))==s.load(root/'ACK.sha256').decode()
   assert ack['context']['consume']==sha(s.load(state)) and ack['reaped'] and ack['residue']=={}
   seal=parse(s.load(root/'readback.json'))
   assert seal['packet']==key and seal['session']==sid and seal['ack']==sha(s.load(root/'ACK.json'))
   assert seal['readback']<seal['deadline']<=ctx['end']
   assert ack['exit']==(0 if r['ACK'] else 83) and ack['first']==r['first']
  if case in ('missing','corrupt','wrong','slow_ack','hang_ack'):assert not (root/'readback.json').exists()
  if case in ('ok','race','timeout','writer'):
   end=next(v for v in results if v.get('ack'))
   outer=parse(s.load(root/'outer.json'))
   assert sha(s.load(root/'outer.json'))==ack['watchdog']==seal['watchdog']
   assert outer['trace']==end['trace'] and outer['trace'][-1][1:]==['residue',{}]
   assert any(e[1]=='reap' and e[3]==0 for e in outer['trace'])
   assert outer['trace'][-1][0]<=outer['at']<=ack['recorded']<=seal['readback']<=end['committed']<=end['finished']<seal['deadline']
   if case=='timeout':
    assert ack['diagnosis']['cleanup']=='CLEANUP_UNKNOWN' and ack['diagnosis']['accounting'] is None
    assert ack['diagnosis']['status']=='EVIDENCE_INCOMPLETE' and ack['writer'] is None and ack['first']=='timeout'
    assert ctx['end']==ctx['start']+4*SEC and not end['accepted'] and ack['errors']
    assert all(e[2]<=ctx['end'] for e in end['trace'] if e[1]=='deadline')
  if case=='ok':
   events=parse(s.load(root/'writer/events.json'))
   assert len([e for e in events['telemetry'] if e[1]=='P'])==1200
   assert [v['rmw']['publication'] for v in events['scans'] if v['side']=='R']==list(range(1,112))
   assert len([e for e in events['telemetry'] if e[1]=='C'])==1200
   assert events['base'][-1]==210000000
 if case in ('ok','race'):
  assert sum(v.get('accepted',False) for v in results)==1
  if case=='race':assert sum(v.get('error')=='FileExistsError' for v in results)==1
 elif case in ('timeout','writer'):
  assert results[0]['accepted'] is False
 elif case=='missing':assert results[0]['error']=='FileNotFoundError'
 elif case in ('wrong','corrupt'):assert results[0]['detail']=='ACK/invalid'
 elif case=='crash':assert results[0]['crash']==44
 elif case=='hang_ack':
  assert results[0]['error']=='TIMEOUT' and any(e[1]=='reap' for e in results[0]['trace'])
  assert results[0]['trace'][-1][1:]==['residue',{}]
 elif case=='slow_ack':assert results[0]['detail']=='ACK/timeout'
 before=s.load(state)
 again,=attempt(case+'-reuse',key,h,[14])
 assert again['error']=='FileExistsError' and s.load(state)==before
 assert [f for f in (zone/'sessions').glob('*/launch.json') if parse(s.load(f))['packet']==key]==launches
 sys.path.insert(0,str(p.m.assets.C/'checkpoint'))
 from pack import compact
 compact(root)
 print(case,'PASS 1 consume',len(launches),'launch, từ chối dùng lại')
failed=[]
for case in 'hash version binding mode id rights permission output existing fake alias ok race crash writer missing corrupt wrong timeout slow_ack hang_ack'.split():
 try:test(case)
 except Exception as e:
  empty()
  import traceback
  traceback.print_exc()
  failed.append(case)
  print('FAIL',case,repr(e),flush=True)
assert not failed,failed
