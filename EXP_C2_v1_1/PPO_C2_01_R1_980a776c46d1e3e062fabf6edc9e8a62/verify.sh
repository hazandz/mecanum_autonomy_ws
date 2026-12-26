B=e9e1cc0244e0026d36d6957ee98b175b567da573
I=3fbfb42acd79d0ab1a14f407b61734027e3b8077
R=/home/hazan/ppo_experiments/EXP_C2_v1_1
P=$R/.venv/bin/python
O=$R/PPO_C2_01_799cfbda
M=$R/evidence/PPO-C2-01-799cfbda1495696b21d019b81b933e17/manifest.sha256
export GIT_OPTIONAL_LOCKS=0
set -e; pwd -P; git --no-optional-locks status --short --branch; git rev-parse HEAD 'HEAD^{tree}' "$I^{tree}"; git diff --check; cd "$R"; test -w .; test -w evidence; test ! -e .git; df -h .; sha256sum "$M" "$O"/{proxy,test_proxy}.py requirements.lock evidence.sha256 wheels.sha256; test "$(wc -l < "$M")" = 19; sha256sum -c "$M" evidence.sha256 wheels.sha256; env -i PATH=/usr/bin:/bin "$P" -IB -c 'import sys,importlib.metadata as md,importlib.util as u,os,pathlib as pl,time
r=pl.Path.cwd()
print(time.monotonic(),sys.version,sys.path)
assert sys.prefix==str(r/".venv") and pl.Path(sys.executable).resolve()==r/".venv/bin/python"
for p in [r,r/"evidence",r/"requirements.lock",r/"wheels.sha256",r/"evidence.sha256",*map(lambda s:r/s.split(None,1)[1], open(sys.argv[1]).read().splitlines())]:
 assert p.resolve()==p and p.stat().st_uid==os.getuid() and not p.stat().st_mode&0o022,p
for l in open("requirements.lock"):
 n,v=l.split()[0].split("==")
 d=md.distribution(n)
 assert d.version==v and pl.Path(d.locate_file("")).resolve().is_relative_to(sys.prefix),(n,v,d.version)
 print(n,v)
for name in ["torch","gymnasium","numpy","stable_baselines3"]:
 f=u.find_spec(name).origin
 print(f)
 assert pl.Path(f).resolve().is_relative_to(sys.prefix)
' "$M"
env -i PATH=/usr/bin:/bin "$P" -IB -c 'import pathlib,hashlib
h=hashlib.sha256()
for f in sorted(pathlib.Path(".").rglob("*")):
 if f.parts[0].startswith("PPO_C2_01_") or (len(f.parts)>1 and f.parts[0]=="evidence" and f.parts[1].startswith("PPO-C2-01-")):continue
 if f.is_file():
  with f.open("rb") as stream:h.update(str(f).encode()+b"\0"+hashlib.file_digest(stream,"sha256").digest())
print("PRE-02",h.hexdigest())
assert h.hexdigest()=="5b8a441b484ef607d705d3d42364736f71fae76df495abe7d8a7090520c63b07"'
