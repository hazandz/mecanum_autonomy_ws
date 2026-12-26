from check import *
import shlex
W=P.cwd()
Z=O/'logs'
inputs=rows(O/'inputs.sha256')
for p in [O/'source.sha256',O/'inputs.sha256',O/'includes.sha256',O/'loader.sha256',O/'binary.sha256',R/'dependencies.sha256',R/'baseline.sha256',P(str(R).replace('r2-','r1-'))/'dependencies.sha256']:
 for k,v in rows(p).items():ck(k,v)
 print('kiểm lại',p,len(rows(p)),h(p))
ev=rows(M/'EVIDENCE.sha256')
for k in ['FILES.tsv','ev/loaded.sha256','ev/binaries.sha256','build/final/CMakeCache.txt','build/final/compile_commands.json','build.sh']:
 ck(M/k,ev[P(k)])
for p,v in rows(M/'ev/binaries.sha256').items():ck(M/p,v)
for p in [T,N/'src/backend_system.cpp',N/'test/offline_axis.inc',N/'CMakeLists.txt',N/'test/test_receipt_gate.cpp',*sorted((N/'include').rglob('*.h*')),P('docs/MECANUM_NAV_DRL_Architecture.docx'),P('AGENTS.md'),*[P('docs/governance/'+s+'.md') for s in ['PROJECT_EXECUTION_PLAN','CANONICAL_SOURCE_REGISTRY','PROJECT_PROGRESS_LEDGER','ROADMAP_B_MASTER_PLAN_AND_STATUS']],P('docs/architecture/ACR_ROADMAP_B_TRAINING_SEMANTICS_AND_B1_SCOPE_L2.md'),P('artifacts/simulation/roadmap_b_b23/campaign.json')]:
 assert p.read_bytes()==git('show','HEAD:'+str(p))
 print('HEAD',h(p),p)
for p in [T,N/'src/backend_system.cpp',N/'test/offline_axis.inc']:
 v,=[l.split('\t')[7] for l in (M/'FILES.tsv').read_text().splitlines() if l.split('\t')[1]==str(p)]
 ck(p,v)
 if p!=T:ck(O/p,v)
old=git('show','HEAD:'+str(T)).splitlines(True)
diff=(O/'oracle.diff').read_bytes().splitlines(True)
assert diff[:2]==[b'--- a/'+bytes(T)+b'\n',b'+++ b/'+bytes(T)+b'\n']
i=0;out=[];n=0
for l in diff[2:]:
 if l.startswith(b'@@'):
  if n:assert (i,len(out))==(a-1+b,c-1+d)
  a,b,c,d=map(int,re.fullmatch(rb'@@ -(\d+),(\d+) \+(\d+),(\d+) @@\n',l).groups())
  assert i<=a-1
  out+=old[i:a-1];i=a-1;n+=1
  assert len(out)==c-1
 else:
  assert l[0] in b' +-'
  if l[:1]!=b'+':assert old[i]==l[1:];i+=1
  if l[:1]!=b'-':out.append(l[1:])
assert (i,len(out))==(a-1+b,c-1+d)
assert b''.join(out+old[i:])==(O/T).read_bytes()
print('khối diff',n,'khớp từng byte',h(O/T))
plan=load(O/'plan.json')
row,=[v for v in load(G/'compile_commands.json') if v['file']==str(W/T)]
assert row==plan['original']
target=G/'CMakeFiles/test_backend_invariants.dir'
cc=shlex.split(row['command'])
flags=shlex.split(' '.join(l.split(' = ')[1] for l in (target/'flags.make').read_text().splitlines() if ' = ' in l))
assert cc==['/usr/bin/c++',*flags,'-o',row['output'],'-c',str(W/T)]
assert '-MD -MT '+row['output']+' -MF '+row['output']+'.d' in (target/'build.make').read_text()
obj=str(O/'test_backend_invariants.cpp.o')
link=shlex.split((target/'link.txt').read_text())
assert link==plan['original_link'] and link[:4]==[cc[0],row['output'],'-o','test_backend_invariants']
for label,expect in [('compile',[cc[0],*flags,'-pipe','-MD','-MT',obj,'-MF',obj+'.d','-o',obj,'-c',str(O/T)]),('link',[cc[0],obj,'-o',str(O/'test_backend_invariants'),*[str(G/k) if not k.startswith('-') else k for k in link[4:]]])]:
 cmd=load(Z/(label+'.json'))
 assert cmd['argv']==expect==plan[label] and cmd['cwd']==str(O)
 assert (Z/(label+'.exit')).read_text().strip()=='0'
 print(label,len(expect),h(Z/(label+'.json')),'exit 0')
def deps(p):return [P(x).resolve(strict=True) for x in p.read_text().split()[1:] if x!='\\']
u=deps(G/(row['output']+'.d'));v=deps(P(obj+'.d'))
assert len(u)==len(v)==1403 and set(v)==set(rows(O/'includes.sha256')) and set(u)<=set(inputs)
delta=[(i,a,b) for i,(a,b) in enumerate(zip(u,v),1) if a!=b]
assert len(delta)==3 and {a.relative_to(W) for i,a,b in delta}=={T,N/'src/backend_system.cpp',N/'test/offline_axis.inc'}
for i,a,b in delta:
 assert a.relative_to(W)==b.relative_to(O)
 print('vị trí',i,a,b,h(a),h(b))
print('thứ tự phụ thuộc',len(v))
def elf(p):
 s=sp.check_output(['/usr/bin/readelf','-d','-n',p],text=True)
 return re.findall(r'\((?:NEEDED|RUNPATH|RPATH)\).*?\[(.*?)\]',s)
oldelf=elf(G/'test_backend_invariants')
assert oldelf==elf(O/'test_backend_invariants')
print('NEEDED và đường dẫn',len(oldelf))
bound=B/'auto03-r01a-dependency-rebind-20261223-01/build-binding.offline.json'
ck(bound,load(L/'packet.json')['build_binding_sha256'])
m=rows(M/'ev/loaded.sha256')
libs=rows(O/'loader.sha256')
assert libs==rows(R/'logs/loader.sha256') and len(libs)==134
other={p:d for p,d in libs.items() if m[p]!=d}
assert len(other)==4
for p,d in other.items():
 assert load(bound)['input_sha256'][str(p)]==d
 print('Rebound',p,d)
def loaded(root,label):
 p,=root.glob(label+'.loader.*')
 return {P(k).resolve() for k in re.findall(r'calling init: (/\S+)',p.read_text())}
alllibs=set()
for tag in ['focus','backend','receipt']:
 paths=loaded(Z,tag)
 assert paths==set(rows(Z/(tag+'.imports')))==loaded(R/'logs','receipt' if tag=='receipt' else 'backend')
 assert all(libs[k]==d for k,d in rows(Z/(tag+'.imports')).items())
 print(tag,len(paths))
 alllibs.update(paths)
assert alllibs==set(libs)
print('loader khớp',len(libs),h(bound))
