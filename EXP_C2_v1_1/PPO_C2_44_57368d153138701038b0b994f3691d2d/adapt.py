from meter import *
O=P(os.environ['O'])
s=(O/'once.py').read_text()
s=s.replace('sec()<950','sec()<1950').replace('eta<945','eta<1945').replace('2250','3000')
s=s.replace('from meter import *','''from meter import *
from clearance import select
from itertools import groupby
U=P(os.environ['U'])
def prior():
 with gzip.open(U/'trace.gz','rt') as q,gzip.open(U/'extra.gz','rt') as u:
  for name,gp in groupby(zip(map(json.loads,q),map(json.loads,u),strict=True),lambda a:a[0][0]):
   yield name,list(gp)
historical=prior()''')
s=s.replace('  before=checksum(env.state)',"""  old_name,ref=next(historical)
  assert old_name==idx
  changed=False
  before=checksum(env.state)""")
s=s.replace('   if first:trigger=n',"""   if not changed:
    prev,prior_extra=ref[n-1]
    assert encode(prior_extra[:10])==encode([idx,epoch,n,s.tick,obs,d,first,active,choice.tolist(),chosen.tolist()])
    assert before==prior_extra[13] and prev[19]==std and encode(prev[2:9])==encode([digest(x),digest(x),digest(x[72:]),mu.tolist(),mu.tolist(),a.tolist(),p.decode(a).tolist()])
    assert tuple(s.issued)==(tuple(ref[n-2][0][9]) if n>1 else p.ZERO)
   choice,decision=select(x,choice,active,True)
   chosen=p.decode(choice)
   if active:assert not chosen.any()
   ledger.write(encode([idx,n,not changed,decision])+'\\n')
   changed|=decision['change']
   if first:trigger=n""")
s=s.replace('   before=after',"""   if not changed:
    assert encode(steps.q)==encode(prev) and encode([idx,*data])==encode(prior_extra)
   before=after""")
s=s.replace('  if latch:\n   latch.close()',"""  assert changed or len(ref)==e.n
  ledger.flush()
  if latch:
   latch.close()""")
s=s.replace('with (F/\'events.jsonl\')',"""with gzip.open(F/'guard.gz','xt',compresslevel=2) as ledger,(F/'events.jsonl')""")
(W/'once.py').open('x').write(s)
(W/'launch.sh').open('x').write((O/'launch.sh').read_text().replace('mkdir "$F/home" "$F/tmp" "$F/cache" "$F/mpl"','test -f "$F/prelock.json"').replace('env -i PATH','env -i U="$U" PATH'))
