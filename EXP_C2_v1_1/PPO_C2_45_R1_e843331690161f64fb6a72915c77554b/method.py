from pins import *
import ast,symtable,math,base64,struct,copy,gzip,itertools
from decimal import Decimal as Dec,getcontext
from collections import Counter
getcontext().prec=160
def dec(z):return Dec(str(z))
def fp(z):return struct.unpack('<f',struct.pack('<f',z))[0]
V=[.25,.20,.8];zero=[0.]*3
def clip(x,a,b):return min(b,max(x,a))
def scale(a):return [i*j for i,j in zip(a,V,strict=True)]
def close(a,b):
 if type(a) in (list,tuple):
  for x,y in zip(a,b,strict=True):close(x,y)
 else:assert abs(a-b)<2e-12,(a,b)
def same(a,b):assert enc(a)==enc(b),(str(a)[:180],str(b)[:180])
def take(it):
 v=next(it,None);assert v is not None,'Thiếu dòng';return v
def lines(p):
 if p.parent==F:assert digest(p)==sealed[p.name]
 else:get(p)
 with (gzip.open(p,'rb') if p.suffix=='.gz' else p.open('rb')) as f:
  for s in f:
   assert s.endswith(b'\n')
   yield parse(s)
def obs(s):
 b=base64.b64decode(s,validate=True)
 assert len(b)==324 and base64.b64encode(b).decode()==s
 x=list(struct.unpack('<81f',b));assert all(abs(z)<=1 for z in x)
 return b,x
def legal(x,h,on,valid):
 assert valid is True and type(on)==bool and len(x)==81 and len(h)==3
 assert all(abs(z)<=1 and fp(z)==z for z in x+h)
 assert x[72]>=0 and fp(.0125)<=min(x[:72])<1 and not(on and any(h))
def issue(prev,target):
 return [float(clip(dec(u),dec(w)-dec(d),dec(w)+dec(d))) for w,u,d in zip(prev,target,[.005,.005,.01],strict=True)]
axes=[(math.cos(math.radians(j)),math.sin(math.radians(j))) for j in range(-178,180,5)]
def bound(x,a):
 # Truy hồi vô hướng độc lập theo thiết kế, chỉ dùng quan sát đã lưu.
 v=scale(x[78:]);u=scale(a);px=py=yaw=0.
 ranges=[8*r for r in x[:72]];r=min(ranges)
 for i in range(60):
  nxt=[clip(z,b-d,b+d) for z,b,d in zip(u if i<10 else zero,v,[.005,.005,.01])]
  dx,dy,turn=[(b+c)*.005 for b,c in zip(v,nxt)]
  angle=yaw+turn/2;co=math.cos(angle);si=math.sin(angle)
  px+=dx*co-dy*si;py+=dx*si+dy*co;yaw+=turn
  v=nxt
  r=min(r,min(y-(px*c+py*s+.035*math.hypot(px,py)) for y,(c,s) in zip(ranges,axes)))
 return min(.135,r-.23-.0071-.000001)
def pass100(r):return r>=.1
def oracle(x,h,on,valid):
 legal(x,h,on,valid)
 opts=[h];g=[bound(x,h)];idx=0;mode='latch' if on else 'pass'
 if not pass100(g[0]):
  mode='latch_blocked' if on else 'blocked'
  if any(h):
   for i,j in itertools.product(range(-1,2),repeat=2):
    opts.append([clip(fp(x[78]+i*.2),-1.,1.),clip(fp(x[79]+j*.25),-1.,1.),h[2]])
   opts.append(zero)
   g.extend(bound(x,v) for v in opts[1:])
   scores=[(sum(((opts[k][i]-h[i])*V[i])**2 for i in (0,1)),-g[k],k) for k in range(1,11) if pass100(g[k])]
   idx=min(scores)[2] if scores else 10
   if scores:mode='divert' if any(opts[idx]) else 'brake'
 return dict(h=h,physical=scale(h),options=opts,bounds=g,index=idx,mode=mode,feasible=list(map(pass100,g)),no_feasible=not pass100(g[idx]),change=opts[idx]!=h)
def check_guard(x,h,on,choice,log):
 a=oracle(x,h,on,True)
 assert a.keys()==log.keys()
 for k in a:
  if k=='bounds':close(a[k],log[k])
  else:assert a[k]==log[k],(k,a[k],log[k])
 assert a['options'][a['index']]==choice
 return a,max(abs(i-j) for i,j in zip(a['bounds'],log['bounds']))
def dist(p,g):return sum((dec(i)-dec(j))**2 for i,j in zip(p[:2],g,strict=True)).sqrt()
def gap(p,q,box):
 # Chia tại biên hai dải. Trên mỗi đoạn, bình phương khoảng cách là đa thức bậc tối đa hai.
 a,b,c,d=map(dec,box);x,y=map(dec,p);u,v=dec(q[0])-x,dec(q[1])-y
 cuts={Dec(0),Dec(1)}
 for z,h,l,r in [(x,u,a,b),(y,v,c,d)]:
  if h:cuts.update(t for t in [(l-z)/h,(r-z)/h] if 0<t<1)
 points=set(cuts)
 for l,r in itertools.pairwise(sorted(cuts)):
  dot=den=Dec(0)
  for z,h,j,k in [(x,u,a,b),(y,v,c,d)]:
   mid=z+(l+r)*h/2
   if not j<=mid<=k:
    dot+=h*(clip(mid,j,k)-z);den+=h*h
  if den:points.add(clip(dot/den,l,r))
 def test(t):
  i=x+t*u;j=y+t*v;w=clip(i,a,b);z=clip(j,c,d)
  return ((i-w)**2+(j-z)**2,t,(i,j),(w,z))
 sq,t,xy,(i,j)=min(test(t) for t in points)
 wall=Dec(4)-max(abs(dec(k)) for k in (*p,*q))
 if wall<sq.sqrt():return wall-Dec('.23'),'wall',None
 label=('L' if i==a else 'R' if i==b else '')+('B' if j==c else 'T' if j==d else '')
 return sq.sqrt()-Dec('.23'),label,[float(t),list(map(float,xy)),[float(i),float(j)]]
def runlength(n,d,w,valid,contact):
 return n+1 if valid and not contact and d<=Dec('.15') and sum(dec(v)**2 for v in w[:2])<=Dec('.0009') and abs(w[2])<=.05 else 0
def terminal(contact,goal,oob,stuck,t):
 return next((k for k,b in zip(['collision','goal','OOB','stuck','horizon'],[contact,goal,oob,stuck,t>=12000]) if b),None)
def stalled(hist):
 if len(hist)!=101 or hist[0][1]-hist[-1][1]>=Dec('.1'):return False
 return all(sum((dec(i)-dec(j))**2 for i,j in zip(p,q))<Dec('.01') for (p,_),(q,_) in itertools.combinations(hist,2))
def prefix(a,b,c,d,h,change):
 same([a[:9],a[19],b[:8],b[13],h,scale(h)],[c[:9],c[19],d[:8],d[13],d[8],d[9]])
 if not change:same([a,b],[c,d])
def prior_slice(src):
 # Theo bí danh cục bộ đơn trị, không cho nạp giá trị toàn cục.
 fn=next(n for n in ast.parse(src).body if getattr(n,'name','')=='forecast')
 assert [n.arg for n in fn.args.args]==['x','actions']
 defs={}
 for n in fn.body:
  if isinstance(n,ast.Assign):
   t,=n.targets;assert isinstance(t,ast.Name) and (t.id not in defs or t.id=='w') and t.id not in ('x','actions')
   defs[t.id]=n.value
 assert set(defs)=={n.id for n in ast.walk(fn) if isinstance(n,ast.Name) and isinstance(n.ctx,ast.Store)}
 def expand(n,seen):
  if isinstance(n,ast.Name) and n.id in defs:
   assert n.id not in seen
   return expand(defs[n.id],seen|{n.id})
  return n
 n=expand(defs['prior'],{'prior'})
 assert isinstance(n,ast.BinOp) and isinstance(n.op,ast.Mult) and ast.unparse(n.right)=='SCALE'
 call=expand(n.left,set())
 assert isinstance(call,ast.Call) and isinstance(call.func,ast.Attribute) and call.func.attr=='astype' and [ast.unparse(z) for z in call.args]==['float'] and not call.keywords
 sub=expand(call.func.value,set())
 assert isinstance(sub,ast.Subscript) and ast.unparse(expand(sub.value,set()))=='x' and ast.unparse(sub.slice)=='78:81'
 return ast.unparse(n)
def globals_read(src):
 def walk(t):
  for v in t.get_symbols():
   if v.is_global() and v.is_referenced():yield v.get_name()
  for z in t.get_children():yield from walk(z)
 names=set(walk(symtable.symtable(src,'clearance.py','exec')))
 assert names<=set('np SCALE STEP ANGLE AXES N forecast enough float len type bool abs ValueError ArithmeticError range min dict'.split()),names
 return sorted(names)
def flow():
 src=get(S/'clearance.py').read_text();t=ast.parse(src)
 names={z.id for z in ast.walk(t) if isinstance(z,ast.Name) and isinstance(z.ctx,ast.Load)}
 rule=get(S/'audit.py').read_text().splitlines()[350]
 deny=set(rule.split("'")[1].split())
 assert names&deny=={'prior'}
 assert [ast.unparse(z) for z in ast.walk(t) if isinstance(z,(ast.Import,ast.ImportFrom))]==['import numpy as np']
 attrs={z.attr for z in ast.walk(t) if isinstance(z,ast.Attribute)}
 assert attrs<=set('array arange deg2rad stack cos sin minimum clip sign maximum abs concatenate broadcast_to cumsum exp real imag max min astype ndarray dtype shape float32 isfinite all any vstack r_ zeros array_equal tolist'.split()),attrs
 assert not any(isinstance(z,(ast.Global,ast.Nonlocal,ast.AugAssign,ast.Delete,ast.NamedExpr)) or isinstance(z,(ast.Attribute,ast.Subscript)) and isinstance(z.ctx,ast.Store) for z in ast.walk(t))
 assert sorted({ast.unparse(z) for z in ast.walk(t) if isinstance(z,ast.Subscript) and ast.unparse(z.value)=='x'})==sorted(['x[78:81]','x[:72]','x[72]','x[78]','x[79]'])
 def node(p,k):return ast.dump(next(z for z in ast.parse(get(p).read_text()).body if getattr(z,'name',None)==k))
 for k in ['Latch','tap','load_policy']:
  assert node(S/'once.py',k)==node(O/'once.py',k)
 for k in ['Latch','tap']:assert node(S/'once.py',k)==node(C,k)
 s=get(S/'once.py').read_text();old=get(O/'once.py').read_text()
 calls=[ast.unparse(z) for z in ast.walk(ast.parse(s)) if isinstance(z,ast.Call) and ast.unparse(z.func)=='select']
 assert calls==['select(x, choice, active, True)']
 chain=['x=e.x()','raw,val,lp=pol(','a=np.clip(mu','choice,d,first=latch.select','decision=select(x,choice,active,True)','e.choice=choice','e.step(c,x,mu,mu)']
 assert [s.index(k) for k in chain]==sorted(s.index(k) for k in chain)
 for start,end in [('source=(S/', 'def budget()'),('   raw,val,lp','   obs=base64'),('   if first:trigger=n','   extra.write(')]:
  def cut(z):return z[z.index(start):z.index(end,z.index(start))]
  assert cut(s)==cut(old)
 text=get(E).read_text()
 names='allowed guard digest finite box register identity sight same tail gapcheck Episode fingerprint checkpoint detail angles_for'.split()
 blocks=[ast.get_source_segment(text,n) for n in ast.parse(text).body if getattr(n,'name','') in names]
 orig='\n'.join(blocks);assert orig.count('env.step(a)')==1
 for folder in [D,H]:
  p=read(folder/'preflight.json')
  assert sha(orig.encode())==p['original'] and sha(orig.replace('env.step(a)','env.step(self.choice)').encode())==p['adapted']
  assert p['h']==B and p['before']==allowed[str(folder/'freeze.sha256')]
  assert p['fp']==read(folder/'finish.json')['fp']=='1a22b370c3d3ef92318b83edfdbf7b28e2cae205ab9135ba6b50c69e0fc58e8a'
 proxy=get(T/'proxy.py').read_text()
 for k in ['command.data/V','tag(*issued)','target = decode(action)','v,issued,measured','old.epoch,tick,self.goal','(s.epoch,s.tick)==(epoch,tick)']:assert k in proxy
 tests=read(D/'tests.json')
 assert tests['passed'] and tests['rejected']==11 and tests['audit']==allowed[str(S/'audit.py')] and tests['guard']==allowed[str(S/'clearance.py')]
 load=read(D/'load.json')
 assert tests['elapsed']<load['elapsed'] and load['freeze']==allowed[str(D/'freeze.sha256')]
 errors=[check_guard(z['x'],z['h'],z['latched'],z['choice'],z['log'])[1] for z in tests['examples']]
 assert len(errors)==13 and 'line 351' in read(D/'audit_result.json')['error']
 return dict(rule=rule,intersection=['prior'],source=prior_slice(src),globals=globals_read(src),attrs=sorted(attrs),chain=chain,calls=calls,tests=len(errors),rejected=11,error=max(errors))
sealed={}
def independent(x,a,on):
 sn=x[73];cs=x[74];d=x[72]*10
 assert abs(sn*sn+cs*cs-1)<5e-7
 if on:return zero,'latched',None
 if d>.285:return a,'B',None
 prev=scale(x[-3:])
 z=0j;theta=0.
 for k in range(1,51):
  nxt=[clip(0,v-step,v+step) for v,step in zip(prev,[.005,.005,.01])]
  dx,dy,dw=[(i+j)/200 for i,j in zip(prev,nxt)]
  mid=theta+dw/2
  z+=complex(dx,dy)*complex(math.cos(mid),math.sin(mid))
  theta+=dw
  prev=nxt
 delta=complex(cs,sn)
 rest=[z.real,z.imag]
 if d<=.005 or abs(d*delta-z)<=.005:return zero,'stop',rest
 if (z*delta.conjugate()).real>=d:return zero,'brake',rest
 u=min(.2,(d+.05**2)**.5-.05)
 return [fp(u*cs/.25),fp(u*sn/.2),0.],'approach',rest
def scan(x,p,box):
 # Giao tia với bốn biên và các dải hộp, độc lập với mã hình học R1.
 for j,r in enumerate(x[:72]):
  ranges=[8.]
  for k in range(5):
   a=math.radians(5*j+k-180)+p[2]
   near=0.;far=math.inf
   for z,w,lo,hi in [(p[0],math.cos(a),*box[:2]),(p[1],math.sin(a),*box[2:])]:
    if not w:
     if not lo<=z<=hi:far=-1.
    else:
     ranges.append((math.copysign(4.,w)-z)/w)
     a1,a2=sorted([(lo-z)/w,(hi-z)/w])
     near=max(near,a1);far=min(far,a2)
   if near<=far:ranges.append(near)
  assert abs(min(ranges)-8*r)<6e-7,(p,j,r,min(ranges))
def source_check():
 src=(W/'precision.py').read_text()
 def refs(t):
  g={s.get_name() for s in t.get_symbols() if s.is_global() and s.is_referenced()}
  for child in t.get_children():g|=refs(child)
  return g
 names=refs(symtable.symtable(src,'precision.py','exec'))
 assert names<=set('type float abs math np range max min ValueError'.split()),names
 tree=ast.parse(src)
 assert ast.get_docstring(tree) and ast.unparse(tree.body[1])=="import math"
 assert ast.unparse(tree.body[2])=='import numpy as np' and len(tree.body)==4
 assert {ast.unparse(z) for z in ast.walk(tree) if isinstance(z,ast.Subscript)}=={'x[:73]','x[72]','x[73]','x[74]','x[78]','x[79]','x[80]'}
 attrs={z.attr for z in ast.walk(tree) if isinstance(z,ast.Attribute)}
 assert attrs<=set('epoch active tick all dtype shape float32 ndarray isfinite close hypot zeros array cos sin sqrt copysign'.split()),attrs
 assert not any(isinstance(z,(ast.Global,ast.Nonlocal,ast.NamedExpr)) or isinstance(z,ast.Subscript) and not isinstance(z.ctx,ast.Load) for z in ast.walk(tree))
 s=(W/'once.py').read_text();orig=get(S/'once.py').read_text()
 for name in ['tap','load_policy','Draw','RandomTap','NumpyTap','Sink']:
  def node(z):return ast.dump(next(t for t in ast.parse(z).body if getattr(t,'name','')==name))
  assert node(s)==node(orig)
 chain=['x=e.x()','identity(env,r,g)','raw,val,lp=pol(th.from_numpy(x[None]),deterministic=True)','mu=raw[0].numpy()','a=np.clip(mu,-1,1)','proposal,d,first,mode,brake=latch.select(x,a,s.epoch,s.tick,True)','active=latch.active','choice,decision=select(x,proposal,active,True)','chosen=p.decode(choice)','e.choice=choice','e.step(c,x,mu,mu)']
 i=0
 for item in chain:i=s.index(item,i)+len(item)
 assert s[s.index('source=(S/'):s.index('# Bản sao')]==orig[orig.index('source=(S/'):orig.index('class Latch:')].replace("exec(compile(adapted,'<R2-C39>','exec'))","exec(compile(adapted,'<R2-C39>','exec'),globals())")
 assert s.count('e.choice=')==s.count('decision=select(')==s.count('latch.select(')==1
 return dict(chain=chain,globals=sorted(names),attrs=sorted(attrs),guard=allowed[str(S/'clearance.py')],r1=allowed[str(T/'proxy.py')])
