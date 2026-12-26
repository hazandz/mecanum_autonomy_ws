from pathlib import Path
p=Path('src/session_main.py')
s=p.read_text().replace('  return NativeGraph(spec,self.home,self.pin)',"""  from isolation import Registry
  self.registry=Registry(spec)
  return NativeGraph(spec,self.home,self.pin,self.registry)""").replace('  return self.boundary(role,spec[4],spec[3],self.home,self.pin)',"""  owner=self.boundary(role,spec[4],spec[3],self.home,self.pin)
  owner.registry=self.registry
  return owner""")
p.write_text(s)
p=Path('src/supervisor.py')
s=p.read_text().replace('  pids[role]=pid',"""  pids[role]=pid
  if not synthetic and role!='observer':
   job.registry.send(role,'register',[pid,os.getpid(),identity(pid)[1]])""")
p.write_text(s)
p=Path('src/boundary.py')
s=p.read_text().replace('  self.binding=self.effective()',"""  self.binding=self.effective()
  self.registry.send(self.role,'info',data)""").replace("  if self.error is not None:raise self.error","""  if self.error is not None:raise self.error
  if self.role!='observer':self.registry.send(self.role,'close',None)""")
s=s.replace('def __init__(self,spec,home,pin):','def __init__(self,spec,home,pin,registry):\n  self.registry=registry')
s=s.replace('  from passive import inventory\n  inventory(shot)\n  return shot','  return self.registry.observe(shot,phase)')
p.write_text(s)
