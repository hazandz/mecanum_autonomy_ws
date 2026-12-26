import sys,os
from pathlib import Path
sys.path.insert(0,str(Path('src').resolve()))
import session_main,packet,bindings as b,isolation as iso,storage
for name in ['interpreter','collector','server','bridge','observer']:
 want=b.required(name)
 print(name,'thiếu',set(b.mapped())-set(want),len(want))
print([k for k,v in sys.modules.items() if str(getattr(v,'__file__','')).endswith('.so')])
