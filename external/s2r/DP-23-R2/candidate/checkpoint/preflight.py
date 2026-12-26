import sqlite3,hashlib
import json
db=sqlite3.connect("file:/__S2R_STATE__/metadata.db?immutable=1&mode=ro",uri=True)
row=db.execute("select lane,request_id,brief from jobs where job_id=? and upper(lane)='S2R'",("828f54b879ee6d4f4f27c32996b53ac5",)).fetchone()
pin=hashlib.sha256(json.dumps(list(row),ensure_ascii=False,separators=(",",":")).encode()).hexdigest()
print('job',pin,flush=True)
assert pin=='ef2a4fea434493e18fd8ce67a1787fb8a32a55ea9d40cb50ad1d3a0b0304eb83'

from pathlib import Path
R=Path('/__S2R_A__/DP-23-R1')
exec((R/'candidate/checkpoint/verify.py').read_text())
check(R,R/'SHA256SUMS')
C=R/'candidate'
assert sha(R/'SHA256SUMS')=='d39a2d09db667cdc864f4ae00cb45f508d8121bf4c2fabbeb99b2669445872c1'
check(C,C/'SHA256SUMS')
tr={}
for p in [C,*sorted(C.rglob('*'))]:
 s=p.lstat();assert not p.is_symlink() and (p.is_dir() or p.is_file() and s.st_nlink==1) and s.st_uid==s.st_gid==1000 and stat.S_IMODE(s.st_mode) in (256,320)
 tr[str(p.relative_to(C))]=[s.st_ino,s.st_mode,s.st_size,s.st_mtime_ns,s.st_nlink,s.st_uid,s.st_gid]
assert json.dumps(tr).encode()==(R/'freeze.tree').read_bytes() and len(tr)==2854
assert sorted(k for k,v in tr.items() if stat.S_ISREG(v[1]) and k!='SHA256SUMS')==sorted(x[66:] for x in (C/'SHA256SUMS').read_text().splitlines())
import subprocess,sys
assert subprocess.check_output([sys.executable,'-IB',C/'checkpoint/readback.py'])==(R/'readback-final.log').read_bytes()
print(len(tr),sha(R/'freeze.tree'),time.monotonic_ns())
