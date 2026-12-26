from integrity import *
from collections import Counter
import ast,difflib
monitor()
rec=json.loads((C/'receipt.json').read_bytes())
k=rec['source']
assert [sha(p) for p in [R/k,C/k,C/'R3-R06c.diff']]==[rec[s+'_sha256'] for s in ('base_source','new_source','patch')]
x,y=[p.read_bytes().splitlines(True) for p in (R/k,C/k)]
assert y[:7524]+y[7550:]==x and len(y)-len(x)==26
assert list((C/'ros2_ws').rglob('*.py'))==[C/k]
patch=''
for f,old in [(k,R/k),('test_delta.py',P('/dev/null'))]:
 patch+=''.join(difflib.unified_diff(old.read_text().splitlines(True),(C/f).read_text().splitlines(True),'a/'+f if f==k else '/dev/null','b/'+f))
assert patch==(C/'R3-R06c.diff').read_text()
print('R3 +26 dòng 7525–7550 và test_delta.py, đúng toàn bộ patch')
ids=[]
for g,rc in zip('combined combined2 combined3 prior3 negative3 focused3 cdr'.split(),[3,1,0,0,1,0,0]):
 data=(C/(g+'.log')).read_text()
 rows=re.findall('RESULT call (\\w+) (.+)',data)
 assert re.search('^exit '+str(rc)+' ',data,re.M)
 if g=='combined':assert "Permission denied: '/dev/null'" in data and not rows
 if g=='combined2':assert 'RESULT setup failed' in data and 'not in the subpath' in data and not rows
 if g=='negative3':assert data.count('b23_runner.py:7529')==12
 imports=re.findall(r'^import (\S+) (/.+?) ([0-9a-f]{64})$',data,re.M)
 for fn,path,h in imports:
  assert sha(P(path))==h
  if fn=='TrainingWorkerIO.observed_callback':assert P(path)==(C if g in ('focused3','cdr') else R)/k
 if rows:assert any(fn=='TrainingWorkerIO.observed_callback' for fn,_,_ in imports)
 print(g,'exit',rc,'imports',len(imports),Counter(z for z,n in rows),Counter(n.split('::')[0].split('/')[-1] for _,n in rows))
 ids.extend((g,z,n) for z,n in rows)
assert ids==[tuple(x.split('\t')) for x in (C/'ids.tsv').read_text().splitlines()]
allids={n for _,_,n in ids}
post={n for g,z,n in ids if g in ('focused3','cdr') and z=='passed'}
neg={n for g,z,n in ids if z=='failed'}
assert (len(ids),len(allids),len(ids)-len(allids),len(post),len(neg))==(329,192,137,191,12) and neg<=post
print('329 lượt, 192 ID, 137 lặp, 191 đạt sau sửa, 12 ID FAIL trước sửa nằm trong tập đạt sau sửa')
print(Counter(n.split('::')[1].split('[')[0] for n in post if 'test_delta.py' in n))
for p in [C/'test_delta.py',R/'test_r3.py',R/'test_audit_r2.py',*(R/'ros2_ws/src/mecanum_nav_rl/test'/n for n in ['test_b23_runner.py','test_local_training_ingress.py','test_b23_receipt_yield.py','test_b23_backend_executor_r1.py'])]:
 tree=ast.parse(p.read_bytes())
 for f in tree.body:
  if isinstance(f,ast.FunctionDef) and any(n.split('/')[-1].split('[')[0]==p.name+'::'+f.name for n in post):
   print(p.name,f.lineno,f.name,'assert',sum(isinstance(a,ast.Assert) for a in ast.walk(f)),'raises',sum(isinstance(a,ast.Attribute) and a.attr=='raises' for a in ast.walk(f)))
for name in ['reproduce','after3']:
 s=(C/(name+'.log')).read_text()
 for row in s.splitlines():
  if row.startswith('deferred '):print(name,row)
a,j,w=[json.loads(line)['facts'] for i,line in enumerate((L/'worker-events.jsonl').open(),1) if i in (966,1083,1113)]
assert a['final_publish_sequence']==j['publish_sequence']==w['publish_sequence']==34 and j['iteration']==97
r=j['status_received_ns']
print('W1 ns',j['steady_ns']-r,w['steady_ns']-r,a['deadline_ns']-r,w['steady_ns']-a['deadline_ns'])
monitor()
