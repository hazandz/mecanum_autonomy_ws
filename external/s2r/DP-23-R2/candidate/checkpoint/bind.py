from pathlib import Path
import hashlib,re
p=Path('src/bindings.py')
s=re.sub("LINK_DIGEST='.*'","LINK_DIGEST='"+hashlib.sha256(Path('link.json').read_bytes()).hexdigest()+"'",p.read_text())
s=s[:s.index(' table=parse')] + """ raw=LINK.read_bytes()
 require(sha(raw)==LINK_DIGEST,'library/catalogue')
 table=parse(raw)
 for p,h in table['config'].items():check(p,h)
 require(role in table['roles'],'library/role')
 paths=set()
 for k in table['roles'][role]:
  group=table['roots'][k]
  require(str(Path(k).resolve(strict=True)) in group,'library/root')
  paths.update(group)
 require(table['loader'] in paths and all(table['elf'][p]['version'] for p in paths),'library/metadata')
 return {p:table['files'][p] for p in sorted(paths)}

""" + s[s.index('def compare'):]
s=s.replace(" inventory={}",""" inventory=mapped()
 verify_maps(wanted,inventory)
 return dict(role=role,pid=os.getpid(),exe=sha(Path('/proc/self/exe').read_bytes()),
  env=sha(dump(dict(os.environ))),verified=wanted,manifest=sha(assets.MAN.read_bytes()))

def mapped():
 inventory={}""")
s=s.replace("  if len(cols)<6 or not cols[5].startswith('/') or 'x' not in cols[1]:continue","""  if 'x' not in cols[1]:continue
  if len(cols)==6 and cols[5] in ('[vdso]','[vsyscall]'):continue
  require(len(cols)==6 and cols[5].startswith('/') and 'w' not in cols[1],'library/unknown')""")
s=s.replace(' require(set(wanted)<=set(inventory)',""" return inventory

def verify_maps(wanted,inventory):
 require(set(wanted)<=set(inventory)""")
s=s[:s.index(' for p,h in wanted.items():check')] + """ for p,h in wanted.items():
  check(p,h)
  require(os.path.samestat(inventory[p],Path(p).stat()),'library/replaced')
"""
p.write_text(s)
