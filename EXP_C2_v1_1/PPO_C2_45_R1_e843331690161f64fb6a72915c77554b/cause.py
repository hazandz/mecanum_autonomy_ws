"""Chẩn đoán phạm vi tên bằng định nghĩa rỗng, không có mô hình."""
import os,sys,types,json
sys.path.insert(0,os.path.dirname(__file__))
from meter import safe
import support
assert 'q' in vars(support)
rows=[]
for module,n in [('support','q'),('support','other'),('fake','q'),('empty','q')]:
 sys.modules['fake']=types.SimpleNamespace(q=1)
 sys.modules['empty']=types.SimpleNamespace(r=1)
 src=f'''
from {module} import *
items=[{n} for {n} in ()]
exec('def checkpoint():return 1\\nrecord.append(locals())')
def load_policy():return checkpoint()
'''
 ns={'record':[]}
 co=compile(src,'<synthetic>','exec')
 exec(co,ns)
 got=ns['record'][0]
 try:a=ns['load_policy']()
 except NameError:a='NameError'
 rows.append([module,n,co.co_varnames,'checkpoint' in got,got is ns,'checkpoint' in ns,a])
print(json.dumps(rows))
