from check import *
from typing import NamedTuple
class E(NamedTuple):
 point:str
 word:int
 publisher:int
 key:int
 value:tuple
g=1<<32
z=(0,0,0)
motion={'L':(.12,0,0),'A':(0,0,.2)}
# Mô hình cấp quyền theo sự kiện. Không gọi backend, không dùng kết quả setter làm chuẩn.
def valid(trace,k,cut,tick):
 fault=False
 current=grant=None
 writes=[]
 for p,w,pub,key,v in trace:
  if (pub,key)!=(11,k):return False
  if p not in motion and v!=z:return False
  if p in ('linear','angular'):
   if current or grant:return False
   current=p[0].upper()
  elif p in ('read_L','read_A'):
   if tick!=35 or fault or grant or p[-1]!=current:return False
   grant=(current,pub,key)
  elif p=='F':
   if fault or grant!=(cut,11,k):return False
   fault=True
  elif p in motion:
   if current!=p:return False
   if v==z:
    if grant or (tick==35 and not fault):return False
    writes.append('Z'+p)
   else:
    if grant!=(p,pub,key) or v!=motion[p]:return False
    writes.append(p)
   current=None
  else:return False
  if w!=((g if grant else 0)|(8 if fault else 0)):return False
  if not current:grant=None
 if grant or current or fault!=(tick==35):return False
 if tick==36:return writes==['ZL','ZA']
 return writes==(['L','A'] if cut=='A' else ['L','ZL','ZA'])
# Trích literal trong source đã xác minh. Đối chiếu ngữ nghĩa so bằng vector, không thực thi C++.
s=(O/T).read_text()
def literal(a,b,k):
 part=s[s.index(a):s.index(b,s.index(a))]
 found=re.findall(r'\{"(\w+)", (0|g|fault|g \| fault), 11, k(?:, (x|yaw))?\}',part)
 return [E(p,{'0':0,'g':g,'fault':8,'g | fault':g+8}[w],11,k,{'':z,'x':motion['L'],'yaw':motion['A']}[v]) for p,w,v in found]
num=extra=0
for k in [4,3]:
 for cut in 'LA':
  a=literal('if (angular)\n    return {{"linear"', '};',k)
  l=literal('return {{"linear", 0, 11, k}, {"read_L", g, 11, k}, {"F"', '};',k)
  stop=literal('return tick == 36 && trace == OracleTrace{','};',k)
  good=a if cut=='A' else l
  assert len(a)==7 and len(l)==8 and len(stop)==4
  assert valid(good,k,cut,35) and valid(stop,k,cut,36)
  i=4 if cut=='A' else 1;j=i+2
  def mod(t,n,**kw):return t[:n]+[t[n]._replace(**kw)]+t[n+1:]
  def dup(n):return good[:n]+[good[n]]+good[n:]
  opposite='L' if cut=='A' else 'A'
  tests=[('thiếu quyền',good[:i]+good[i+1:]),('đảo F và quyền',good[:i]+[good[i+1],good[i]]+good[j:]),('sai trục CAS',mod(good,i,point='read_'+opposite)),('sai trục ghi',mod(good,j,point=opposite)),('sai sequence CAS',mod(good,i,key=7-k)),('sai publisher ghi',mod(good,j,publisher=12)),('sai vector',mod(good,j,value=(good[j].value[0],.1,good[j].value[2]))),('trùng CAS',dup(i)),('dùng hai lần',dup(j)),('mất bit',mod(good,j,word=8)),('phát lại 35 tại 36',good),('ghi trái phép 36',mod(stop,3 if cut=='A' else 1,value=motion[cut]))]
  for n,(label,t) in enumerate(tests,1):
   tick=35 if n<=10 else 36
   assert t!=(good if tick==35 else stop) and not valid(t,k,cut,tick)
   print('bác bỏ',k,cut,n,label)
   num+=1
  # Thử thêm thiếu F, key rỗng, lỗi sau khi vào trục và cấp lại với word nhất quán.
  probes=[good[:i+1]+good[j:],mod(good,0,publisher=0),good[:i]+[good[i+1]._replace(word=8),good[i]._replace(word=g+8)]+good[j:]]
  if cut=='L':
   probes.append(good[:4]+[E('angular',8,11,k,z),E('read_A',g+8,11,k,z),E('A',g+8,11,k,motion['A'])])
  for idx in range(len(good)):
   probes.extend([dup(idx),good[:idx]+good[idx+1:]])
   if idx:probes.append(good[:idx-1]+[good[idx],good[idx-1]]+good[idx+1:])
  for t in probes:
   assert t!=good and not valid(t,k,cut,35)
   extra+=1
  print('hợp lệ',k,cut,'35 và 36',len(probes),'phép bổ sung')
assert num==48
print('tổng bác bỏ theo fixture',num,'bổ sung',extra,'chỉ mô hình tổng hợp')
