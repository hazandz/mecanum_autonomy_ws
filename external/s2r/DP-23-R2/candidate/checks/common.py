import sys,ast,time,threading,ctypes as c
from pathlib import Path
tag=sys.argv[1]
before=tag=='before'
src=Path('src/tests.py').resolve()
sys.argv=['extra','fixture']
tree=ast.parse(src.read_text())
assert isinstance(tree.body[-1],ast.For)
tree.body.pop()
scope={'__file__':str(src)}
exec(compile(tree,str(src),'exec'),scope)
globals().update({k:v for k,v in scope.items() if not k.startswith('_')})
def session(f,name,wd=None):
 result=m.Manager().run(f,wd or f.wd,SID,E,C/(tag+'-'+name))
 (C/tag/(name+'.json')).write_bytes(dump(result))
 print(name,result['first'],result['phases'],result['errors'][:10])
 return result
class Advance(Fake):
 def now(self):
  self.offset=getattr(self,"offset",0)+1
  return self.t+self.offset
def timing():
 result=session(Advance(),'timing2')
 if before:
  assert result['first']=='timeout' and result['phases'][3]==('stable',210000104) and not result['receipt']['callbacks']
 else:
  assert result['ok'] and result['receipt']['callbacks']==222 and result['report']['ray_checks']==55000
  assert [n for n,t in result['phases']]==['preflight','init','observe','stable','anchor','warmup','capture','drain','flush','cleanup']
  t=[v for n,v in result['phases']]
  assert all(a<b for a,b in zip(t,t[1:]))
  print('PASS timing2',t)
def check_parent(f,name,expected):
 res=session(f,name,SessionLink(f,0))
 parent=Channel('ok')
 parent.mail=f.mail.copy()
 r=external_entry(parent,0,10,1000)
 (C/tag/(name+'-wire.json')).write_bytes(dump([f.mail,r]))
 print(name,[(t,k,v if k!='receipt' else '...') for t,k,v in f.mail],r['errors'])
 assert not r['ok'] and res['first']==expected and r['first']==('stage' if before else expected)
 return res
class Broken(Channel):
 def bind(self,*a):
  super().bind(*a)
  if self.case=='bind':raise ValueError('bind')
 def poll(self,end):
  if self.case=='observe':raise ValueError('observe')
  super().poll(end)
 def detach(self):return False
 def cleanup(self,end):return False
def f2():
 for k in ('bind','observe'):
  r=check_parent(Broken(k),k,k)
  assert 'detach' in r['errors'] and 'cleanup' in r['errors']
if __name__=='__main__':timing();f2()
