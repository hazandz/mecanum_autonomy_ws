from verify import *
import resource,ctypes,signal
def isolate():
 lib=ctypes.CDLL(None,use_errno=True)
 assert lib.syscall(444,0,0,1)>=3
 mask=ctypes.c_uint64(2+sum(1<<b for b in range(4,15)))
 fd=lib.syscall(444,ctypes.byref(mask),8,0)
 assert fd>=0 and lib.prctl(38,1,0,0,0)==0 and lib.syscall(446,fd,0)==0
 os.close(fd)
 resource.setrlimit(resource.RLIMIT_FSIZE,(2<<20,2<<20))
 resource.setrlimit(resource.RLIMIT_CORE,(0,0))
assert J==P.cwd()
cfg=json.loads((W/'logs/combined/cmd.json').read_text())
env={k:v.replace(str(W),str(J)) if k!='PYTHONPATH' else v for k,v in cfg['env'].items()}
argv=['/usr/bin/python3','-Bsu','boundary.py',str(W)]
pre,_=v()
dump('logs/cmd.json',dict(argv=argv,env=env,pre=pre))
with open('logs/out.log','xb') as f:
 child=subprocess.Popen(argv,stdout=f,stderr=subprocess.STDOUT,env=env,preexec_fn=isolate,start_new_session=True)
 missing=[];samples=0;peak=0;reason=None
 deadline=time.monotonic()+min(30,5100-pre['elapsed_upper'])
 while child.poll() is None:
  if time.monotonic()>deadline:reason='hạn thử';child.kill();break
  try:
   io=dict(line.split(':') for line in P('/proc',str(child.pid),'io').read_text().splitlines())
   peak=max(peak,int(io['wchar']),int(io['write_bytes']));samples+=1
  except (OSError,ValueError,KeyError) as e:missing.append(repr(e))
  try:child.wait(timeout=.025)
  except subprocess.TimeoutExpired:pass
 status=child.wait(timeout=5)
dump('logs/exit.json',dict(pid=child.pid,os_exit=status,stop=reason,missing=missing,samples=samples,peak_io=peak,elapsed=time.monotonic()-pre['mono'],out=h(J/'logs/out.log')))
print(status)
sys.exit(status)
