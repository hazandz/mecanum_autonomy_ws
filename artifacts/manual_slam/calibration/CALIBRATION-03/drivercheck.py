"""Kiểm phép đóng lặp bằng phương thức Context cài trên Pi, tách AST, không tạo node hay dùng ROS."""
import ast,threading,types
from pathlib import Path
c=ast.parse(Path('checks/context.py').read_text())
func=[f for n in c.body if isinstance(n,ast.ClassDef) and n.name=='Context' for f in n.body if getattr(f,'name','') in ('shutdown','try_shutdown')]
assert len(func)==2
ns={};exec(compile(ast.Module(body=func,type_ignores=[]),'context.py','exec'),ns)
class Stub:
 def __init__(self,active):self.a=active;self.calls=0
 def __enter__(self):return self
 def __exit__(self,*args):pass
 def ok(self):return self.a
 def shutdown(self):
  if not self.a:raise RuntimeError('đã đóng')
  self.a=False;self.calls+=1
for active in [True,False]:
 for name in ['shutdown','try_shutdown']:
  m=Stub(active);s=types.SimpleNamespace(__context=m,_lock=threading.Lock(),_call_on_shutdown_callbacks=lambda:None,_logging_fini=lambda:None)
  try:ns[name](s);ok=True
  except RuntimeError:ok=False
  assert ok==(active or name=='try_shutdown') and m.calls==int(active)
  print(name,active,ok,m.calls)
