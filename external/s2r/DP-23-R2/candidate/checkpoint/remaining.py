"""Tiếp tục hai ca chưa chạy, giữ nguyên thân vòng lặp, không chạy lại ca lỗi."""
import sys,os
from pathlib import Path
sys.path.insert(0,str(Path('checkpoint').resolve()))
text=Path('checkpoint/extra.py').read_text()
exec(text.split('st.create(out)')[0])
x=parse(st.load(out/'term_late.json'))
pin=x['terminal'][0]
attempt,=[e[2] for e in x['terminal'] if e[1]=='attempt']
root=st.session(attempt['session'])
doc=parse(st.load(root/'closure.json'))
assert sha(st.load(root/'closure.json'))==x['closure']
assert doc['terminal']==x['terminal'] and doc['cleanup']=='CLEANUP_UNKNOWN'
assert not (root/'final.json').exists() and doc['files']['readback.json']==sha(st.load(root/'readback.json'))
assert attempt['pid']==pin[2] and attempt['birth']==pin[5] and attempt['fd']==pin[6]
assert attempt['result']=='DISPATCHED' and attempt['signal']==9
assert [e[3] for e in x['terminal'] if e[1]=='exit']==[-9]
assert [e[2] for e in x['terminal'] if e[1]=='reap']==[pin[2]] and x['terminal'][-1][1:]==['residue',{}]
ctx=doc['context']
state=st.ZONE/'state'/ctx['packet']
old=st.load(state)
assert parse(old)==ctx
again=p.run(ctx['packet'],ctx['sha256'],19,str(st.ZONE/'sessions'))
st.save(out/'term_late-reuse.json',dump(again))
assert again['error']=='FileExistsError' and st.load(state)==old
print('term_late vẫn FAIL. Hai bản JSON đọc lại đồng nhất, không chạy lại ca này. Reuse bị bác.',flush=True)
compact(root)
body=text.split('for case in ',1)[1].split('\n',1)[1]
for case in ('term_io','term_inconsistent'):
 assert not (out/(case+'.json')).exists()
 exec(compile('if True:\n'+body,'checkpoint/extra.py','exec'))
