import os,time,pathlib
P=pathlib.Path
def tree(n):
 try:
  d=P('/proc',str(n))
  yield int((d/'statm').read_text().split()[1])*4096
  for f in (d/'task').glob('*/children'):
   for c in f.read_text().split():yield from tree(c)
 except OSError:pass
while True:
 s=os.statvfs('.')
 a,b=[os.stat(p) for p in ['.',*P('.').rglob('*')]],s.f_bavail*s.f_frsize
 r=sum(tree(115437))
 print(round(time.time(),3),b,s.f_favail,r,sum(p.st_size for p in a),sum(p.st_blocks*512 for p in a),flush=True)
 if P('end').exists() or time.time()>1798185690:break
 time.sleep(3)
