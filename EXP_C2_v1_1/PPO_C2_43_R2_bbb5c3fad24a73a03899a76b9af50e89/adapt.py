from meter import *
C,L=map(lambda k:P(os.environ[k]),'CL')
def cut(a,b):return s[s.index(a):s.index(b)]
s=(C/'once.py').read_text()
s=s.replace('2120','950').replace('80-done','16-done').replace('240000','48000').replace('2115','945').replace('67*M','25*M').replace('80 and','16 and').replace('before.sha256','freeze.sha256')
s=s.replace(cut(" global reset_b"," history.write"),'')
s=s.replace(" register(plan['validation'])"," assert len(plan['validation'])==len(plan['schedule'])==16").replace("envs={z:p.Proxy() for z in 'BH'}","envs={'H':p.Proxy()}").replace("load_policy(envs['B'])","load_policy(envs['H'])")
s=s.replace(cut('  epoch=j//2','  assert 0<=r'),"""  assert arm=='H' and j==c['cases']<16 and sha(ck)==h
  epoch=j+1
  idx=active_id='H_'+plan['cases'][j]['id']
  r=plan['validation'][j]
  register([r])
""")
s=s.replace("  if arm=='B':prefix=[]","").replace("   assert allowed(c,e.n)","   assert c['attempt']<4800 and allowed(c,e.n)")
s=s.replace(cut('   head=encode','   if first:trigger'),'')
s=s.replace(cut("   if arm=='B':prefix","   before=after"),'')
s=s.replace('   assert trigger or e.n==len(prefix)',"   assert p.CASES.pop(k)==[r['start'],r['goal']]")
s=s.replace('samples=[]',"""# Bản sao thụ động của mẫu trả về từ Generator gốc tại proxy.measure.
draws=[]
class Draw:
 def __init__(self,key):
  self.key=key
  self.rng=np.random.default_rng(key)
 def normal(self,*args):
  z=self.rng.normal(*args)
  draws.append((self.key,z.tolist()))
  return z
class RandomTap:
 default_rng=Draw
 def __getattr__(self,name):return getattr(np.random,name)
class NumpyTap:
 random=RandomTap()
 def __getattr__(self,name):return getattr(np,name)
assert p.np is np
p.np=NumpyTap()
samples=[]""")
s=s.replace('   _,term,trunc,_=e.step','   draws.clear()\n   _,term,trunc,_=e.step').replace('   after=checksum',"""   assert draws==[([s.tick+10,*k.encode(),r['seed']],noise.tolist())]*2
   after=checksum""").replace('after,noise.tolist(),True','after,draws[0][1],True')
s=s.replace('m[3]<1200*M','m[3]<1400*M')
assert 'prefix' not in s and '==16 and c' in s
(W/'once.py').open('x').write(s)
(W/'launch.sh').open('x').write((C/'launch.sh').read_text().replace('before.sha256','freeze.sha256').replace('E="$B"','E="$E"').replace('D="$A"','D="$D"').replace('P="$C"','P="$P"'))
s=(C/'assess.py').read_text()
base=cut('from meter','for j,(arm,k,g)').replace('==80','==16').replace("'_'.join([arm,k,g])","'H_'+case['id']")
s=(L/'extract.py').read_text()
base+='from math import dist,hypot,sin,cos\n'+cut('def clamp','def readlines')
(W/'score.py').open('x').write(base)
s=(C/'audit.py').read_text()
base=cut('"""','def gates(').replace('bản ghi C41','bản ghi C43-R2')
(W/'audit.py').open('x').write(base)
s=(C/'history.py').read_text()
base=cut('import os','def sources')+cut('def reader','def exposure_chain')+cut('import numpy','def validate').replace('194771.76<2570','213542.50<1110')
(W/'history.py').open('x').write(base)
