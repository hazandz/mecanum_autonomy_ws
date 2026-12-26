from pathlib import Path
import os,sys,json,hashlib,io,zipfile
sys.path.insert(0,os.environ['S'])
from base import *
assert check()==(read(N/'pins.json'),(N/'brief.txt').read_text())
assert lock()==read(F/'test.lock')==read(F/'run.lock')
import torch
torch.set_num_threads(1)
torch.set_num_interop_threads(1)
for a in 'AB':
 path=E/(a+'.zip')
 pre=read(F/'preflight.json')
 assert sha(path)==pre['hashes'][a]
 with zipfile.ZipFile(path) as z:
  data=torch.load(io.BytesIO(z.read('policy.pth')),map_location='cpu',weights_only=True)
 assert len(data)==13 and 'log_std' in data
 h=hashlib.sha256()
 for k,v in data.items():h.update(k.encode()+v.detach().numpy().tobytes())
 assert h.hexdigest()==pre['fp'][a]==read(F/'summary.json')['fps'][a]
 print(a,h.hexdigest())
print(resources())

