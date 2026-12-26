from pathlib import Path as P
import hashlib,json,os,time
a=P('/__S2R_A__')
def sha(f):
 with f.open('rb') as g:return hashlib.file_digest(g,'sha256').hexdigest()
c=a/'DP-21/candidate'
for line in (a/'DP-21-R1/candidate/checkpoint/pre.log').read_text().splitlines():
 if ' /__S2R_A__/DP-21/' in line:
  _,p,h=line.split()
  assert sha(P(p))==h,p
tree=json.loads((a/'DP-21/frozen.tree').read_bytes())
rows={}
for p in [c,*sorted(c.rglob('*'))]:
 s=p.lstat()
 assert not p.is_symlink() and s.st_uid==s.st_gid==os.getuid()
 rows[str(p.relative_to(c))]=[s.st_ino,s.st_mode,s.st_size,s.st_mtime_ns,s.st_ctime_ns,sha(p) if p.is_file() else '']
assert tree==rows
lines=(c/'SHA256SUMS').read_text().splitlines()
assert {x[66:]:x[:64] for x in lines}=={k:v[-1] for k,v in rows.items() if v[-1] and k!='SHA256SUMS'}
print(c,len(lines),len(rows),sha(c/'SHA256SUMS'),time.monotonic_ns())
