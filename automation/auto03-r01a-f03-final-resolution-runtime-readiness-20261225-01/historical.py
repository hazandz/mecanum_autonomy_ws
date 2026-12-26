from verify import *
from collections import Counter
from itertools import combinations
import xml.etree.ElementTree as X
D=json.loads((W/'ids.json').read_text())
T=json.loads((W/'results.json').read_text())
B0=B/'auto03-r01a-combined-candidate-offline-20261223-01'
R6=B/'auto03-r01a-r06c-duplicate-corrective-f03-stop-20261223-01'
R3=B/'auto03-r01a-residual-corrective-r3-20261223-01'
out={}; groups={}; logs=W/'logs'
for g in ['combined','target','f01','extra','focus','backend','receipt']:
 f=logs/g
 native=g in ('focus','backend','receipt')
 ids=f/('actual.ids' if native else 'selected.ids')
 a=ids.read_text().splitlines()
 z=list(X.parse(f/'result.xml').iter('testcase'))
 assert all(len(c)==0 for c in z)
 if native:
  assert a==D[g]==(B0/'logs'/(g+'.ids')).read_text().splitlines()
  assert all(c.get('result')=='completed' for c in z)
  obs=[c.get('classname')+'.'+c.get('name') for c in z]
  expect=a
 else:
  if g=='combined':
   assert a==D['selected'] and (f/'deselected.ids').read_text().splitlines()==D['deselected']
   assert (B0/'logs/selected.ids').read_bytes()==ids.read_bytes()
  if g=='f01':
   assert Counter(a)==Counter(l.split('/',1)[1] for l in D['F01'])
  if g=='target':assert a==(R3/'logs/target/selected.ids').read_text().splitlines()
  if g=='f01':
   assert Counter(a)==Counter(s.split('\t')[2].split('/',1)[1] for s in (R6/'ids.tsv').read_text().splitlines() if s.startswith(('focused3\t','cdr\t')))
  obs=[c.get('classname')+'::'+c.get('name') for c in z]
  expect=[i.split('.py::')[0].replace('/','.')+'::'+i.split('.py::',1)[1] for i in a]
 assert Counter(expect)==Counter(obs),(g,(Counter(expect)-Counter(obs)).most_common(2))
 ret=None if g=='combined' else json.loads((f/'exit.json').read_text())['exit']
 assert ret==0 or g=='combined'
 groups[g]=set(a)
 out[g]=dict(ids=str(ids),sha=h(ids),xml=h(f/'result.xml'),runs=len(a),unique=len(groups[g]),os_exit=ret,stdout=h(f/'out.log'),order_xml=obs==expect)
for k in ('duong','am'):
 a=(logs/'controls/out.log').read_text().splitlines()
 assert [l for l in a if l in D[k]]==D[k]
 groups[k]=set(D[k])
 out[k]=dict(runs=len(D[k]),unique=len(groups[k]),os_exit=json.loads((logs/'controls/exit.json').read_text())['exit'])
out['giao']={a+' / '+b:sorted(groups[a]&groups[b]) for a,b in combinations(groups,2) if groups[a]&groups[b]}
out['native']=len(set.union(*(groups[g] for g in ['focus','backend','receipt'])))
out['python']=len(set.union(*(groups[g] for g in ['combined','target','f01','extra'])))
k='ros2_ws/src/mecanum_nav_rl/mecanum_nav_rl/runtime_simulation/b23_runner.py'
paths=[R3/k,R6/k,W/k]
s,t,u=[p.read_bytes().splitlines(True) for p in paths]
assert t[:7524]+t[7550:]==s and u[7524:7550]==t[7524:7550]
out['source']={str(p):h(p) for p in paths+[R6/'R3-R06c.diff',W/'R06c-W1.diff',W/'results.json',W/'ids.json',W/'REPORT.md',logs/'audit/out.log',logs/'bench/result.json']}
print(out['python'],out['native'],{k:len(s) for k,s in out['giao'].items()})
dump('historical.json',out)
