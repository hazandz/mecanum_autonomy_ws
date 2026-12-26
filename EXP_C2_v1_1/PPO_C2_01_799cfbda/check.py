"""Kiểm tra nguồn và nội dung PRE-02, chỉ đọc."""
import hashlib,sys,pathlib,importlib.metadata as md,importlib.util
root=pathlib.Path.cwd()
assert root == pathlib.Path('/home/hazan/ppo_experiments/EXP_C2_v1_1')
assert sys.prefix==str(root/'.venv') and sys.version.split()[0]=='3.12.3'
print(sys.version,sys.path)
for x in ['gymnasium','stable_baselines3','torch','numpy','pytest']:
    path=importlib.util.find_spec(x).origin
    assert path.startswith(sys.prefix+'/')
    print(x,md.version(x),path)
lines=open('requirements.lock').readlines()
assert len(lines)==len(list(md.distributions()))==38
for line in lines:
    n,v=line.split()[0].split('==')
    assert v==md.version(n)
h=hashlib.sha256()
for f in sorted(pathlib.Path('.').rglob('*')):
    if f.parts[0]=='PPO_C2_01_799cfbda' or f.parts[:2]==('evidence','PPO-C2-01-799cfbda1495696b21d019b81b933e17'):
        continue
    if f.is_file():
        with f.open('rb') as stream:
            h.update(str(f).encode()+b'\0'+hashlib.file_digest(stream,'sha256').digest())
print('PRE-02',h.hexdigest())
assert h.hexdigest()=='5b8a441b484ef607d705d3d42364736f71fae76df495abe7d8a7090520c63b07'
