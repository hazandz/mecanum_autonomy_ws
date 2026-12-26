import sys,os
sys.path.insert(0,os.path.dirname(os.path.abspath(__file__)))
from proof import *
def seal_file(name,paths):
 paths=sorted(paths)
 assert len(set(paths))==len(paths)
 for p in paths:canonical(str(p))
 with (F/name).open('x') as f:
  for p in paths:f.write(digest(p)+'  '+str(p)+'\n')
 print(name,digest(F/name),len(paths),safe()[:10])
if __name__=='__main__':
 assert identity()['worker']==128541
 if sys.argv[1]=='pre':
  assert all(not (F/f).exists() for f in results+['stop.json','audit_started.json'])
  assert safe()[0]<1200 and safe()[9]<22*M
  seal_file('freeze.sha256',list(W.iterdir())+[F/k for k in static])
 else:
  partial=not all((F/k).exists() for k in results) or (F/'stop.json').exists()
  if partial:
   save('partial.json',dict(usage=safe(),load=(F/'load.json').exists(),finish=(F/'finish.json').exists(),decision='INCONCLUSIVE'))
  seal_file('manifest.sha256',[F/k for k in results+['stop.json','partial.json'] if (F/k).exists()])
