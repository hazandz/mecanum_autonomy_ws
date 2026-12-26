"""Ca âm sau readback. Chỉ SYNTHETIC, cùng đường watchdog và bằng chứng thật của tiến trình thử."""
import sys,os,uuid
from pathlib import Path as P
sys.path.insert(0,str(P('src').resolve()))
import manager as m,packet as p,storage as st
from contracts import dump,parse,sha
from pack import compact
assert not m.RUNTIME and not p.LIVE_AUTHORITY
out=st.ZONE/'after'
st.create(out)
for case in ('term_missing','term_wrong','term_crash','term_late','term_io','term_inconsistent'):
 key=str(uuid.uuid4())
 path=st.ZONE/'packets'/(key+'.json')
 h=st.save(path,dump(p.schema(key,p.binding())))
 st.save(path.with_suffix('.sha256'),h.encode())
 args=key,h,19,str(st.ZONE/'sessions')
 x=p.run(*args,fault=case)
 st.save(out/(case+'.json'),dump(x))
 state=st.ZONE/'state'/key
 old=st.load(state)
 root=st.session(parse(old)['session'])
 print(case,root.name,x.get('error'),x.get('status'),x.get('terminal'),flush=True)
 assert not x['accepted'] and x['status']=='EVIDENCE_INCOMPLETE'
 assert (root/'readback.json').is_file() and not (root/'final.json').exists()
 f='closure-failure.json' if 'negative' in x else 'closure.json'
 doc=parse(st.load(root/f))
 assert sha(st.load(root/f))==x.get('negative',x.get('closure'))
 assert doc['terminal']==x['terminal'] and doc['cleanup']=='CLEANUP_UNKNOWN'
 assert doc['files']['readback.json']==sha(st.load(root/'readback.json'))
 assert x['terminal'][-1][1:]==['residue',{}]
 if case=='term_missing':assert not doc['records'] and not doc['verified']
 if case=='term_wrong':assert x['error']=='terminal/identity'
 if case=='term_io':assert x['error']=='final/io'
 if case=='term_inconsistent':assert x['error']=='final/hash'
 if case=='term_crash':assert x['terminal'][1][3]==86
 if case=='term_late':
  assert any(e[1]=='DISPATCHED' and e[-1]==9 for e in x['terminal'])
  assert any(e[1]=='exit' and e[3]==-9 for e in x['terminal'])
  assert any(e[1]=='reap' for e in x['terminal'])
 again=p.run(*args)
 st.save(out/(case+'-reuse.json'),dump(again))
 assert again['error']=='FileExistsError' and st.load(state)==old
 assert not P('/proc/self/task',str(os.getpid()),'children').read_text().strip()
 compact(root)
 print('PASS',case,flush=True)
