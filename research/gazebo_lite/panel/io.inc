import select,struct
def receive(n,timeout):
 end=time.monotonic()+timeout
 while time.monotonic()<end:
  health()
  if select.select([actor.stdout],[],[],.05)[0]:
   b=actor.stdout.read(n)
   if len(b)!=n:raise RuntimeError('Actor thiếu dữ liệu')
   return b
 raise TimeoutError('Actor không trả lời')
def infer(z,t):
 assert z.dtype==np.float32 and z.shape==(81,) and len(z.tobytes())==324
 actor.stdin.write(z.tobytes());actor.stdin.flush()
 b=receive(36,1.)
 y=np.frombuffer(b[:12],'<f');a=np.frombuffer(b[12:24],'<f')
 target=L.decode(a)
 assert np.isfinite(y).all() and np.array_equal(a,np.clip(y,-1,1)) and target==struct.unpack('<iii',b[24:])
 emit('script',t,a=a.tolist(),target=target,actor_bytes=b.hex(),mono=time.monotonic_ns())
 return target
model=Path('model').read_text()
actor=sp.Popen([sys.executable,'-I','-B','-u',str(Path.cwd().parent/'panel/actor.py'),model],stdin=sp.PIPE,stdout=sp.PIPE,stderr=open('actor.log','xb'),start_new_session=True,env={k:os.environ[k] for k in ['HOME','PATH','OMP_NUM_THREADS','OPENBLAS_NUM_THREADS','LANG']})
log('actor pid',actor.pid)
