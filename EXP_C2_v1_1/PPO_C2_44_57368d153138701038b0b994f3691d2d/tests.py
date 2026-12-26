from meter import *
import ast,math
import numpy as np
from clearance import select,enough
from arithmetic import verify
checkres(measure())
assert not (F/'load.json').exists()
for path in W.glob('*.py'):compile(path.read_text(),str(path),'exec')
def node(f,k):
 return next(a for a in ast.parse(f.read_text()).body if getattr(a,'name','')==k)
candidate=P(os.environ['P'])/'candidate.py'
for k in ('Latch','tap'):
 assert ast.dump(node(candidate,k))==ast.dump(node(W/'once.py',k))
exec(compile(ast.Module([node(candidate,'Latch')],type_ignores=[]),'<C39>','exec'))
src=(W/'once.py').read_text()
assert src.index('latch.select(')<src.index('decision=select(x,choice,active,True)')<src.index('e.choice=choice')<src.index('e.step(c,x,mu,mu)')
assert 'env.step(self.choice)' in src and 'def load_policy' in src
guard=ast.parse((W/'clearance.py').read_text())
assert [ast.unparse(n) for n in ast.walk(guard) if isinstance(n,(ast.Import,ast.ImportFrom))]==['import numpy as np']
assert not {n.id for n in ast.walk(guard) if isinstance(n,ast.Name)}&set('env state pose history k case goal p s read open eval exec'.split())
assert enough(.10) and not enough(math.nextafter(.10,0))
assert .5+.005*math.sqrt(2)<.005/math.sin(math.pi/360)
assert 2*math.sin(math.pi/180)<.035 and .005*math.sqrt(2)<.0071
assert .1*math.hypot(.25,.2)+.0625+.04<.135
base=np.ones(81,'f');base[72:]=0;base[72]=.2;base[74]=1;base[0]=.5
zero=np.zeros(3,'f');a=np.array([1,0,0],'f')
examples=[]
def check(label,r,h,v=zero,latched=False):
 x=base.copy();x[36]=r/8;x[78:]=v
 y,l=select(x,h,latched,True)
 assert y.dtype==np.float32 and all(abs(y)<=1)
 args=dict(x=x.tolist(),h=h.tolist(),latched=latched,choice=y.tolist(),log=l)
 err=verify(**args)
 examples.append(dict(label=label,**args,error=err))
 return l
def exact(z,d):
 assert abs(z['bounds'][0]-min(.135,8*examples[-1]['x'][36]-.237101-d))<2e-12
c=math.cos(math.radians(2))+.035
exact(check('đứng yên',.34,zero),0)
exact(check('tiến',.34,a),.005*c)
exact(check('lùi',.34,-a,-a),0)
exact(check('ngang',.34,np.array([0,1,0],'f')),.005*(math.sin(math.radians(2))+.035))
exact(check('phanh',.39,zero,a,True),.0625*c)
exact(check('bão hòa',.41,a,a),.0875*c)
assert check('thiếu khe',.33,a)['no_feasible']
assert check('vượt biên',.337102,zero)['mode']=='pass'
assert check('dưới biên',.337100,zero)['mode']=='blocked'
assert check('không trả ở các sector khác',1.,np.array([.6,-1,1],'f'))['mode']=='pass'
assert check('chốt',.36,zero,a,True)['mode'].startswith('latch')
assert check('đổi lệnh',.34,a)['change']
assert check('quay và trượt',.38,np.array([1,-1,1],'f'),np.array([1,1,1],'f'))['change']
rejected=0
def reject(fn):
 global rejected
 try:fn()
 except ValueError:rejected+=1
 else:raise AssertionError('Không chặn đầu vào lỗi')
for value in [0.,float('inf'),-.001,float('nan')]:
 x=base.copy();x[4]=value
 reject(lambda:select(x,a,False,True))
x=base.copy();x[:72]=1
reject(lambda:select(x,a,False,True))
reject(lambda:select(base,a,True,True))
reject(lambda:select(base,a,False,False))
reject(lambda:select(base,a*2,False,True))
for e,t,v in [(1,10,True),(2,0,True),(1,0,False)]:
 l=Latch(1);reject(lambda:l.select(base,a,e,t,v))
 assert l.epoch is None
l=Latch(1)
for i,d in enumerate([.011,.009,.02]):
 x=base.copy();x[72]=d
 h,dist,first=l.select(x,a,1,i*10,True)
 assert first==(i==1) and l.active==(i>0) and (h==([0.]*3 if l.active else a)).all()
 assert np.array_equal(select(x,h,l.active,True)[0],h)
save(F/'tests.json',dict(passed=True,rejected=rejected,examples=examples,audit=sha(W/'audit.py'),guard=sha(W/'clearance.py'),elapsed=sec()))
print(len(examples),rejected,measure())
