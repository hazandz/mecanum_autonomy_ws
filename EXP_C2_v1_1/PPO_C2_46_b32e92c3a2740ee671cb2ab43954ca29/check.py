import os,sys
sys.path.insert(0,os.path.dirname(os.path.abspath(__file__)))
from numeric import *
import pins,inventory
def synthetic():
 # Phanh từ 0,20 m/s, khoảng cách ban đầu 40 mm, bước 10 ms.
 w=[.2,0.,0.];d=Dec('.04');run=0;rows=[];held=None
 for t in range(1,141):
  u=issue(w,zero);ds=(dec(w[0])+dec(u[0]))/200;d-=ds
  run=runlength(run,d,u,True,False)
  if t==34:assert d==Dec('.0009') and u[0]==.03
  if run==101:held=t
  rows.append((t,bool(run),not any(u),float(d),float(ds)))
  w=u
 assert held==134 and span50(rows,1)[:3]==[34,140,107] and span50(rows,2)[:3]==[40,140,101]
 assert span50([(i,i>=41,False,0,0) for i in range(1,141)],1)[:4]==[41,140,100,.99]
 assert span50([(i,i!=51,False,0,0) for i in range(1,102)],1)[2]==50
 assert [terminal(*([False]*i+[True]*(4-i)),12000) for i in range(5)]==['collision','goal','OOB','stuck','horizon']
 assert terminal(False,False,False,False,3000) is None
 assert gap([0,0],[1,0],[.2,.4,.33,.6])[0]==Dec('.10')
 return dict(held=held,window=span50(rows,1),zero=span50(rows,2),early=100)
def static():
 lock=raw(F/'lock.json');sm=raw(F/'smoke.json')
 assert digest(W/'precision.py')==digest(get(Z/'precision.py'))
 for k,h in lock['params'].items():assert digest(canonical(k))==h
 assert lock['candidate']==raw(F/'before.json')['candidate']
 assert digest(W/'protocol.md')==lock['protocol'] and digest(F/'forensic.json')==lock['history']
 assert sm['calls']==[[lock['B'],B]] and digest(get(P(lock['B'])))==B
 assert sm['script']==digest(W/'once.py') and sm['counts']==dict(cases=0,eval=0,attempt=0) and sm['ticks']==0
 assert sm['before']=='checkpoint' and 'checkpoint' in sm['bound']
 s=(W/'once.py').read_text();old=get(Z/'once.py').read_text()
 for part in [old[old.index('source=(S/'):old.index('def budget')],old[old.index("   c['attempt']+="):old.index('   common=')],old[old.index('   if first:trigger=n'):old.index('   if common:assert')]]:
  assert part in s
 src=get(S/'clearance.py').read_text()
 assert {ast.unparse(z) for z in ast.walk(ast.parse(src)) if isinstance(z,ast.Subscript) and ast.unparse(z.value)=='x'}=={'x[78:81]','x[:72]','x[72]','x[78]','x[79]'}
 p=get(T/'proxy.py').read_text()
 for k in ['command.data/V','tag(*issued)','target = decode(action)','v,issued,measured','old.epoch,tick,self.goal','(s.epoch,s.tick)==(epoch,tick)']:assert k in p
 assert 'exec(compile(adapted,\'<R2-C39>\',\'exec\'),globals())' in s
 return dict(guard=prior_slice(src),globals=globals_read(src),selector=source_check(),synthetic=synthetic(),pid_smoke=sm['pid'])
def verify_plan():
 pl=raw(F/'plan.json');ref=read(A/'plan.json')
 assert pl['lock']==digest(F/'lock.json') and pl['inventory']==digest(F/'inventory.json') and pl['job']==J and pl['checkpoint']==B and pl['candidate']==digest(C)
 sigs=set()
 for j,(v,c,u,sched) in enumerate(zip(pl['validation'],pl['cases'],ref['validation'],pl['schedule'],strict=True)):
  m,i=divmod(j,10);sign=1-2*(i%2);g=['C1_top','C1_bottom'][i%2]
  assert c['id']=='G%d_%02d'%(m+1,i) and c['group']==c['id'][:2] and c['scene']==g and c['ref']==ref['cases'][j]['id']
  k=v['key'];a,b=v['start'],v['goal'];box=v['boxes'][g]
  assert sched==['H',k,g] and v['noise']==['tick',*k.encode(),v['seed']]
  h=bytes.fromhex(sha(('PPO-C2-46/factors/'+J+'/'+str(j)).encode()))
  if m<2:assert (k,v['seed'])==(u['key'],u['seed'])
  else:
   assert k=='v46_'+c['id'] and v['seed']==int.from_bytes(hashlib.sha256(('PPO-C2-46/noise/'+J+'/'+k).encode()).digest()[:4],'big')
  if m in [1,2]:assert a==u['start'] and b==u['goal']
  else:
   d=sign if m==0 else -sign
   assert a==[-.95,d*(60+5*i+h[0]%5)/1000,math.radians(d*(7+i+h[2]/256))] and b==[.95,-d*(15+3*i+h[1]%3)/1000]
  if m%2==0:assert box==u['boxes'][g] and v['x']==u['x']
  else:
   x=(135+19*i+h[3]%17)*(-1 if i%4<2 else 1) if m==1 else 550+3*i+h[3]%3
   assert box[:2]==[(x-100)/1000,(x+100)/1000] and v['x']==x/1000
   if m==1:assert box[2:]==u['boxes'][g][2:]
   else:close(box[2+i%2],b[1]+sign*(225+2*i+h[4]%5)/1000)
  assert -4<=box[0]<box[1]<=4 and -4<=box[2]<box[3]<=4 and box[3-i%2]==sign*3.8 and 0<=v['seed']<2**32
  assert (dec(b[0])-dec(box[1])>=Dec('.48'))==c['clean_applicable']==(m<3)
  y=round(b[1]-.5*sign,3)
  assert c['route']==[a[:2],[a[0],y],[b[0],y],b]
  gaps=[float(gap(p,q,box)[0]) for p,q in [*itertools.pairwise(c['route']),(a[:2],a[:2]),(b,b)]]
  close(gaps,c['gaps']);assert min(gaps)>=.1
  noise=sha(stream(v).tobytes());assert noise==c['stream']
  sig=sha(enc([[a,b,box,4,.23],noise]).encode());assert sig==c['signature']
  sigs.add(sig)
 assert len(sigs)==len(pl['cases'])==40
 return pl
if __name__=='__main__':
 allowed.update(raw(F/'inputs.json'))
 print(static()['guard'],len(verify_plan()['cases']),safe()[:10])
