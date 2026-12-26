from check import *
import xml.etree.ElementTree as E,collections,shlex
Z=O/'logs';Y=R/'logs'
def xml(root,tag):return list(E.parse(root/(tag+'.xml')).iter('testcase'))
def ids(t):return [e.get('classname')+'.'+e.get('name') for e in t]
def raw(root,tag):return (root/(tag+'.log')).read_text()
def blocks(root,tag):
 s=raw(root,tag)
 return {u.splitlines()[0]:u.splitlines()[1:] for u in s.split('[ RUN      ] ')[1:]}
def warns(root,tag):return [s for s in raw(root,tag).splitlines() if 'Warning [Utils.cc:132]' in s]
cases=['NewLinear','HeldLinear','NewAngular','HeldAngular']
four=['ProductionBoundary.T05C'+x for x in cases]
neg=['T05COracle.Reject'+x for x in cases]
a3=['A3.'+x+y for x in cases for y in ['Fault','Grant']]+['A3.InhibitReentry','A3.HoldReentry']
rb=xml(Y,'backend');rr=xml(Y,'receipt');py=xml(Y,'pytest')
assert len(py)==len(set(ids(py)))==1359 and not any(len(x) for x in py)
assert len(rr)==64 and not any(len(x) for x in rr)
assert len(rb)==166 and ids([x for x in rb if len(x)])==four
print('R2 Python',len(py),'receipt',len(rr),'backend',len(rb),'FAIL',four)
f=shlex.split(next(l for l in (Y/'commands.log').read_text().splitlines() if l.startswith('backend ')))[2]
assert len(f.split(':'))==13 and f==load(Z/'backend.json')['argv'][1]
print('lọc',f)
total=[]
for tag,expected in [('focus',four+neg+a3),('backend',ids(rb)),('receipt',ids(rr))]:
 t=xml(Z,tag);s=raw(Z,tag);names=ids(t)
 assert len(set(names))==len(expected) and sorted(names)==sorted(expected)
 assert (Z/(tag+'.exit')).read_text().strip()=='0'
 assert all(x.get('status')=='run' and x.get('result')=='completed' and not len(x) for x in t)
 assert names==(Z/(tag+'.ids')).read_text().splitlines()==re.findall(r'^\[ RUN      \] (\S+)',s,re.M)==re.findall(r'^\[       OK \] (\S+)',s,re.M)
 src=O/T if tag!='receipt' else P.cwd()/N/'test/test_receipt_gate.cpp'
 assert {x.get('file') for x in t}=={str(src)}
 assert load(Z/(tag+'.json'))['argv'][0]==str(G/'test_receipt_gate' if tag=='receipt' else O/'test_backend_invariants')
 lines=src.read_text().splitlines()
 for x in t:
  if x.get('classname') in ['ProductionBoundary','T05COracle','A3']:
   assert ('TEST('+x.get('classname')+', '+x.get('name')+')') in lines[int(x.get('line'))-1]
 total+=names
 print(tag,len(names),'exit 0',collections.Counter(x.get('classname') for x in t),'cảnh báo SDF',len(warns(Z,tag)),h(Z/(tag+'.xml')),h(Z/(tag+'.log')))
assert len(total)==248 and len(set(total))==234 and sorted((collections.Counter(total)-collections.Counter(set(total))).elements())==sorted(four+a3)
assert warns(Z,'backend')==warns(Y,'backend') and len(warns(Z,'backend'))==163
print('248 lượt, 234 ID, lặp đúng 14')
mapping={8520:'8658+8721',8553:8702,8570:8730,8587:8747,8588:8748,8589:8749,8590:8750,8591:8751,8592:8752,8594:8754,8601:8761}
old=T.read_text().splitlines();new=(O/T).read_text().splitlines()
hist=raw(Y,'backend').splitlines()
which='';fail=collections.defaultdict(list)
for j,l in enumerate(hist,1):
 if l.startswith('[ RUN      ] '):which=l.split()[-1]
 m=re.search(r'test_backend_invariants.cpp:(\d+): Failure',l)
 if m:
  i=int(m[1]);k=mapping[i];fail[which].append(i)
  if i not in (8520,8553):assert old[i-1]==new[k-1]
  print(which,'log R2',j,i,'→',k,old[i-1].strip())
assert list(fail)==four and list(fail.values())==[[8520,8570]]*2+[list(mapping),[8520,8570,8587,8588]]
assert 'ASSERT_EQ(history.size()' in new[8760]
g=2**32
for tag in ['focus','backend']:
 b=blocks(Z,tag)
 for name in a3[:-2]:
  ax='Angular' in name;gr='Grant' in name
  expected=(['+L','L'] if ax else [])+(['+A' if ax else '+L'] if gr else [])+['F']+(['A' if ax else 'L'] if gr else [])+([] if ax and gr else ['ZL','ZA'])+'Physics-gia Post ZL ZA Physics-gia Post'.split()
  assert [s.split() for s in b[name] if 'Physics-gia' in s]==[expected]
  print(tag,name,*expected)
 for name in four:
  ax='Angular' in name;fresh='New' in name;key=4 if fresh else 3
  app=ax and fresh;lines=b[name]
  def common(ls):return [l for l in ls if l.startswith(('R1 ','T05-C '))]
  prior=common(blocks(Y,'backend')[name])
  assert prior==common(lines)[:len(prior)]
  assert ('Post 36' in '\n'.join(prior))==('NewAngular' not in name)
  for tick in (35,36):
   valid=app and tick==35
   st=f'AD01 tick={tick} status={tick} stamp={(220+10*tick)*1000000} pending_pre={4*valid} publisher={11*valid} applied_ns={570000000*valid}'
   post=f'R1 Post {tick} chan=1 co={8*int(ax or tick==36)} zero={int(not ax or tick==36)} valid={int(valid)} seq={4*valid} iteration={35*valid} lich_su={3+app}'
   assert lines.count(st)==lines.count(post)==1 and lines.index(post)==lines.index(st)+1
   print(tag,name,st,post)
  events=[s for s in lines if s.startswith(('AD01 ','R1 detected','R1 request','R1 published','R1 setter','R1 Post'))]
  print(*events,sep='\n')
  assert sum(s.startswith('AD01 tick') for s in events)==2
  matches=[(s.split()[1],int(s.split()[2][5:]),s.split()[3][4:],s.split()[4][2:]) for s in events if s.startswith('AD01 ') and not s.startswith('AD01 tick')]
  zero='0,0,0';x='0.12,0,0';y='0,0,0.2'
  def event(p,w,v=zero):return p,w,'11/'+str(key),v
  def stop(w):return [event('linear',w),event('L',w),event('angular',w),event('A',w)]
  expected=[event('linear',0),event('read_L',g)]
  if ax:expected.extend([event('L',g,x),event('angular',0),event('read_A',g)])
  expected+=[event('F',g+8),event('A' if ax else 'L',g+8,y if ax else x)]
  if not ax:expected+=stop(8)
  expected+=stop(0)
  assert matches==expected
  ix=lambda pre:next(i for i,s in enumerate(events) if s.startswith(pre))
  assert ix('R1 detected co=0')<ix('AD01 linear')<ix('AD01 read_'+('A' if ax else 'L'))<ix('R1 request co=0')<ix('R1 published co=8')<ix('AD01 F')<ix('R1 setter '+('A' if ax else 'L'))<ix('AD01 tick=35')<ix('R1 Post 35')<ix('AD01 tick=36')
  assert [s for s in events if s.startswith('R1 setter')]==[f'R1 setter {p} {v} co={w%g}' for p,w,k,v in expected if p in ('L','A')]
print('khớp cả hai lượt với lịch cưỡng bức và toàn bộ phần R2 đã quan sát')
