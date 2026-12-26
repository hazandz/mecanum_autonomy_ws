from pins import *
old=P(os.environ['O'])
origin=P(os.environ['ORIG'])
def evidence():
 data={}
 def add(p,h):
  assert canonical(str(p))==p and digest(p)==h and data.setdefault(str(p),h)==h
 add(old/'delivery.sha256','23269c763638358ee17a46b6a92e249bec308e95bc67f137ae264deb6424b0f3')
 for f in ['delivery','freeze','manifest','audit','partial_entry']:
  p=old/(f+'.sha256')
  assert str(p) in data
  for row in p.read_text().splitlines():
   h,k=row.split('  ',1)
   add(old/k,h)
 assert str(origin/'once.py') in data and raw(old/'allowlist.json')==raw(F/'allowlist.json')
 log=MCP/(old.name[-32:]+'.log')
 add(log,digest(log))
 text=log.read_text(errors='replace')
 end=text.index("\nNameError: name 'checkpoint' is not defined.")
 trace=text[text.rindex('Traceback (most recent call last):',0,end):text.index('\n',end+1)]
 assert 'line 91, in load_policy' in trace
 assert raw(old/'result.json')['decision']=='INCONCLUSIVE'
 assert raw(old/'stop.json')['c']==dict(cases=0,attempt=0,eval=0)
 a=raw(F/'allowlist.json')
 b=next(k for k in raw(P(os.environ['E'])/'inputs.json')['files'] if k.endswith('/B.zip'))
 assert a[b]==B and digest(P(b))==B
 return dict(pins=data,trace=trace,B=b,parameters={str(p):digest(p) for p in [origin/'precision.py',origin/'design.md',S/'clearance.py',T/'proxy.py',T/'geometry.py',T/'metrics.py',D/'plan.json',E,C]},sample_old=raw(old/'checks.json')['plan'])
if __name__=='__main__':
 v=evidence()
 if sys.argv[1]=='pre':save('records.json',v)
 else:assert v==raw(F/'records.json')
 print(len(v['pins']),v['B'])
