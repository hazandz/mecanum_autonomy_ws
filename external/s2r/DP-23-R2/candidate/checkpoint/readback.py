"""Đọc dữ liệu đã lưu bằng thư viện chuẩn, không nhập source ứng viên."""
from pathlib import Path as P
import os,sys,hashlib,gzip,json,time,collections
c=P(__file__).resolve().parents[1]
d=c.parent
b=d.parent/'DP-23'
read=lambda p:json.loads(p.read_bytes())
def digest(p):
 with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def raw(p):
 if p.exists():return p.read_bytes()
 v=read(P(str(p)+'.ref.json'))
 blob=c/'evidence/objects'/(v['sha256']+'.gz')
 assert digest(blob)==v['gzip_sha256']
 with gzip.open(blob) as g:x=g.read()
 assert len(x)==v['bytes'] and hashlib.sha256(x).hexdigest()==v['sha256']
 return x
def review(r):
 tr=r['trace']
 ids={x['pid']:x for x in r['records'] if 'exe' in x}
 exits={e[2]:e[3] for e in tr if e[1]=='exit'}
 reaps=[e[2] for e in tr if e[1]=='reap' and e[3]]
 assert not r['residue'] and len(exits)==len(reaps) and set(exits)==set(reaps)==set(map(int,r['exits']))
 assert all(exits[k]==r['exits'][str(k)] for k in exits)
 sends=[]
 for _,kind,*data in tr:
  if kind!='attempt':continue
  a=data[0];pid=a['pid']
  if a['result']=='DISPATCHED':
   assert pid in ids and a['birth']==ids[pid]['birth'] and ids[pid]['session']==r['session'] and a['uid']==1000
   assert any(e[1]=='reap' and e[2]==pid and e[0]>=a['after'] for e in tr)
   assert any(e[1]=='DISPATCHED' and e[2:]==[pid,a['birth'],a['fd'],a['signal']] for e in tr)
   sends.append(a['signal'])
 assert len(sends)==sum(e[1]=='DISPATCHED' for e in tr)
 return [len(reaps),sends,sorted(set(reaps)-set(ids))]
def verify(s,log,number):
 whole=s/'whole'
 consumed=launches=used=accepted=0
 tx=term=parents=0
 stats=[];groups=collections.defaultdict(list)
 for p in sorted(whole.glob('*.trace')):
  trace=read(p)
  assert not trace['residue']
  parents+=len(trace['children'])
  for x in trace['results']:
   if 'trace' not in x:continue
   tr=x['trace']
   assert tr[-1][1:]==['residue',{}] and len([a for a in tr if a[1]=='reap'])==1
   tx+=1
   if 'terminal' in x:
    assert x['terminal'][-1][1:]==['residue',{}] and any(e[1]=='reap' and e[3]==0 for e in x['terminal'])
    term+=1
  if '-reuse' in p.name:continue
  name=p.stem;key=trace['key']
  state=s/'state'/key
  rows=[x for x in (s/'sessions').glob('*/launch.json') if read(x)['packet']==key]
  used_again=p.with_name(name+'-reuse.trace')
  consumed+=state.exists();launches+=len(rows);used+=used_again.exists()
  n=sum(bool(x.get('accepted')) for x in trace['results'])
  accepted+=n
  assert n==int(name in ('ok','race')) and len(rows)<=int(state.exists())
  assert used_again.exists()==state.exists()
  if not state.exists():continue
  assert read(used_again)['results'][0]['error']=='FileExistsError'
  ctx=read(state);sid=ctx['session'];root=s/'sessions'/sid
  assert ctx['sha256']==digest(s/'packets'/(key+'.json'))
  out=read(root/'outer.json')
  x,=[v for v in trace['results'] if v.get('terminal')]
  assert x['trace']==out['trace'] and out['context']==ctx
  if not rows:
   assert name=='crash' and x['crash']==44
   continue
  q=read(root/'supervisor.json')['result']
  groups['whole'].append(review(q))
  if name not in ('ok','writer','race','timeout'):
   assert not (root/'readback.json').exists() and (root/'failure.json').exists()
   continue
  a=read(root/'ACK.json');z=read(root/'readback.json')
  assert digest(root/'ACK.json')==z['ack']==(root/'ACK.sha256').read_text()==x['ack']
  assert digest(root/'readback.json')==x['seal']
  assert digest(root/'pending.json')==out['transaction']['pending']
  assert digest(root/'outer.json')==a['watchdog']==z['watchdog']
  assert digest(root/'supervisor.json')==a['supervisor_sha256']
  assert digest(state)==a['context']['consume'] and digest(rows[0])==a['launch']
  assert q['end']<=a['prepared']<=out['trace'][-1][0]<=out['at']<=a['recorded']<=z['readback']<=x['committed']<=x['finished']<a['deadline']<=ctx['end']
  obs=q['observations']
  gaps=[v['at']-u['at'] for u,v in zip(obs,obs[1:])]
  summary=dict(name=name,sid=sid,first=a['first'],shots=len(obs),gap=max(gaps),last=obs[-1]['phase'],endpoints=len(obs[-1]['rows']),start=ctx['start'],deadline=a['deadline'],watchdog=out['at'],recorded=a['recorded'],readback=z['readback'],committed=x['committed'],finished=x['finished'],margin=a['deadline']-x['finished'])
  stats.append(summary)
  if name=='timeout':
   assert ctx['end']-ctx['start']==4000000000 and a['first']=='timeout' and a['evidence']['issues']
   assert not x['accepted'] and not a['writer'] and -9 in q['exits'].values()
   continue
  m=read(root/'writer/manager.json')
  assert a['manager_sha256']==digest(root/'writer/manager.json')
  assert all(hashlib.sha256(raw(root/'writer'/k)).hexdigest()==v for k,v in m['receipt']['files'].items())
  count=m['receipt']['accounting']
  summary['accounting']=count
  if name=='writer':
   assert m['first']=='writer/io' and count['callbacks']==count['unrecorded']==2
   assert count['persisted']==count['journal']==0 and not m['receipt']['drain']
   continue
  assert obs[0]['phase']=='empty' and obs[-1]['phase']=='residue' and not obs[-1]['rows']
  assert 0<min(gaps)<=max(gaps)<200000000 and count['complete']
  assert count['callbacks']==count['persisted']==count['journal']==222
  assert m['post']==[[1,2,i,i*10000000] for i in range(1201)] and len(m['post_payload'])==1201
  assert [v for v in obs if v['phase'] not in ('tick','residue')]==m['witness']
  sets={v['phase']:set(map(tuple,v['owned'])) for v in obs}
  for owner,n in [('collector',3),('bridge',4),('server',2)]:
   before=sets['before/'+owner];after=sets['removed/'+owner]
   assert after=={v for v in before if v[0]!=q['owners'][owner]} and len(before-after)==n
  assert not sets['removed/server']
  pairs=list(map(json.loads,raw(root/'writer/comparison.ndjson').splitlines()))
  assert len(raw(root/'writer/raw.ndjson').splitlines())==222 and len(pairs)==110
  assert all(len(v['rays'])==500 and not v['mapping_errors'] for v in pairs) and sum(len(v['quality_changed']) for v in pairs)==221
 assert (consumed,launches,used,accepted)==(10,9,10,2)
 print('Phiên, consume, launch, reuse, nhận, con thử, transaction, terminal',len(list(whole.glob('*.trace')))-used,consumed,launches,used,accepted,parents,tx,term)
 for name,pattern in [('ipc','reg/process-final/*.json'),('AB','reg/ab/A_*.json'),('topology','corrective2/*.json'),('isolation','isolation/*.json'),('p02','p02/*.json')]:
  for f in sorted(s.glob(pattern)):
   v=read(f)
   if isinstance(v,dict) and 'exits' in v:groups[name].append(review(v))
 for name in ('exit81','exit82','disconnect'):
  v=read(s/'reg/process-final'/(name+'.json'))
  assert any(e[1]=='exit_class' and e[3] in (81,82) and e[4]=='EXIT_CAUSE_UNVERIFIED' for e in v['trace'])
 for name,group in groups.items():
  print(name,len(group),sum(x[0] for x in group),collections.Counter(y for x in group for y in x[1]),'thiếu định danh',[x[2] for x in group if x[2]])
 for name in ('missing','truncated','wrong','missing_file','corrupt_file'):
  v=read(s/'corrective2'/(name+'.json'))
  assert not v['accepted'] and v['first']=='writer/io'
 v=read(s/'corrective2/retained.json')
 row,=[x for x in v['observations'] if x and x['phase']=='removed/bridge']
 assert [v['owners']['bridge'],'S','/b2/scan','br','bridgescan','gz.msgs.LaserScan','ipc-bridge'] in row['owned'] and not v['ACK']
 print('Dùng một lần tất cả',len(list((s/'state').iterdir())),len(list((s/'sessions').glob('*/launch.json'))))
 for f in ('whole','ipcfinal','abfinal','metrics','full','corrective2','replay2','counter','p02','repeat'):
  assert json.loads((log/(f+'.time')).read_text().splitlines()[-1])['exit']==0,f
 return stats
def main():
 objs=set();n=0
 for ref in c.rglob('*.ref.json'):
  v=read(ref)
  blob=c/'evidence/objects'/(v['sha256']+'.gz')
  assert digest(blob)==v['gzip_sha256']
  with gzip.open(blob) as g:assert hashlib.file_digest(g,'sha256').hexdigest()==v['sha256'] and g.tell()==v['bytes']
  objs.add(blob);n+=1
 assert objs==set((c/'evidence/objects').iterdir())
 print('Tham chiếu/đối tượng',n,len(objs))
 for i,base in enumerate([c/'checkpoint/round1',c],1):
  print('Vòng',i)
  for l in (base/'checkpoint/source.sha256' if i==2 else base/'source.sha256').read_text().splitlines():
   src=base/l[66:]
   if not src.exists():src=c/l[66:]
   assert digest(src)==l[:64],l
  if i==1:
   assert read(base/"SYNTHETIC/replay2/ok.json")["error"]=="terminal/reap"
   assert json.loads((base/"log/replay2.time").read_text().splitlines()[-1])["exit"]==1
   print("Vòng 1 dừng ở replay2, giữ nguyên lỗi")
   continue
  stats=verify(base/'SYNTHETIC' if i==1 else c/'evidence',base/'log',i)
  print(json.dumps(stats))
if __name__=='__main__':main()
