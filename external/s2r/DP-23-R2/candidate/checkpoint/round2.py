from pathlib import Path as P
import hashlib,re
p=P('src/bindings.py')
s=re.sub("LINK_DIGEST='.*'","LINK_DIGEST='"+hashlib.sha256(P('link.json').read_bytes()).hexdigest()+"'",p.read_text())
p.write_text(s)
p=P('src/packet.py')
s=p.read_text().replace("  info=os.waitid(os.P_PIDFD,fd,os.WEXITED|os.WNOHANG)\n", """  if role=='terminal' and expected and expected.si_pid==pid and expected.si_uid==os.getuid():
   trace.append([now(),'exit',pid,expected.si_status if expected.si_code==os.CLD_EXITED else -expected.si_status])
  info=os.waitid(os.P_PIDFD,fd,os.WEXITED|os.WNOHANG)
""")
s=s.replace("['pin','reap','census','residue'] and audit[2][2]=={} and audit[1][2:]==[worker,0]", """['pin','exit','reap','census','residue']
           and audit[3][2]=={} and audit[1][2:]==audit[2][2:]==[worker,0]
           and audit[1][0]<=audit[2][0]<=audit[3][0]<=audit[4][0]""")
s=s.replace("   return dict(answer,trace=trace,terminal=audit,finished=finished,closure=h,final=key,confirmed=now())","""   confirmed=now()
   require(confirmed<limit,'final/late')
   return dict(answer,trace=trace,terminal=audit,finished=finished,closure=h,final=key,confirmed=confirmed)""")
p.write_text(s)
p=P('src/boundary.py')
s=p.read_text().replace("  self.binding=self.effective()","""  from host import endpoint
  if not endpoint(self.role,data,self.partition,self.domain):return None
  self.binding=self.effective()""")
p.write_text(s)
p=P('src/isolation.py')
s=p.read_text().replace('from guards import MS','').replace("  self.sequence={}","""  self.sequence={}
  self.namespace=None""")
s=s.replace("  proof=census(expected)","""  proof=census(expected)
  if self.namespace is None:self.namespace=proof['namespaces']
  require(self.namespace==proof['namespaces'],'observer/namespace')""")
s=s.replace("  if phase=='residue':require(len(expected)==4 and not self.active,'observer/residue')","""  if phase=='residue':
   require(len(expected)==4 and not self.active and self.retired==set(ROLES)
           and set(self.registered)==set((*ROLES,'verify')),'observer/residue')""")
p.write_text(s)
