from pathlib import Path as P
import os,stat,time,hashlib,json
c=P.cwd();d=c.parent
assert c==P(os.environ['C'])
assert not (d/'LIVE').exists() and not (d/'draft').exists()
links=[]
for n,base in [(2,d/'SYNTHETIC')]:
 link=base/'whole/redirect'
 assert link.is_symlink() and os.readlink(link)==str(d/'SYNTHETIC/whole/fake-freeze')
 info=link.lstat()
 dest=d/('negative-link-'+str(n))
 assert not os.path.lexists(dest)
 links.append([str(link),os.readlink(link),info.st_ino,info.st_uid,str(dest)])
 link.rename(dest)
 assert dest.lstat().st_ino==info.st_ino
for path in sorted((d/'SYNTHETIC').iterdir()):
 dst=c/'evidence'/path.name
 assert not dst.exists() and path.is_dir() and not path.is_symlink()
 path.rename(dst)
with (c/'checkpoint/links.json').open('x') as f:json.dump(links,f)
refs={}
for n,base,log in [(1,c/'checkpoint/round1/SYNTHETIC',c/'checkpoint/round1/log'),(2,c/'evidence',c/'log')]:
 done={}
 for line in (log/'cleanup.jsonl').read_text().splitlines():
  t,op,info,key=json.loads(line)
  name=info[0]
  if op=='đăng ký':
   assert name not in done
   done[name]=[info,key]
  else:
   assert done[name]==[info,key]
   done[name].append(t)
 byname={}
 for f in base.rglob('*.ref.json'):
  j=json.loads(f.read_bytes())
  original=d/j['original']
  assert str(original.relative_to(d/'SYNTHETIC'))+'.ref.json'==str(f.relative_to(base))
  v=done[str(original)]
  assert len(v)==3 and v[0][1]==os.getuid() and v[1]==j['sha256'] and v[0][5]==j['bytes']
  byname[j['original']]=str(f.relative_to(c))
 assert len(byname)==len(done)
 print(n,'ref',len(done),'raw blocks',sum(v[0][6] for v in done.values()))
 refs[n]=byname
with (c/'checkpoint/mapping.json').open('x') as f:json.dump(refs,f,sort_keys=True)
print(time.monotonic_ns())
