import sys,os,ast,math
sys.path.insert(0,os.path.dirname(__file__))
from meter import *
from rule import *
import numpy as np
for f in W.glob('*.py'):compile(f.read_text(),str(f),'exec')
s=(W/'once.py').read_text()
def code(p,n):return next(x for x in ast.parse(p.read_text()).body if getattr(x,'name',None)==n)
for n in ('Latch','tap','load_policy'):
 assert ast.dump(code(W/'once.py',n))==ast.dump(code(P(os.environ['C'])/'once.py',n))
for n in ('Latch','tap'):
 assert ast.dump(code(W/'once.py',n))==ast.dump(code(P(os.environ['P'])/'candidate.py',n))
for n in ['Latch','Draw','RandomTap','NumpyTap']:exec(ast.get_source_segment(s,code(W/'once.py',n)))
draws=[]
key=[10,97,123]
assert np.array_equal(NumpyTap().random.default_rng(key).normal(0,[.002,.002,.005]),np.random.default_rng(key).normal(0,[.002,.002,.005])) and len(draws)==1
a=np.array([.5,-.5,.1],dtype='f')
x=np.zeros(81,dtype='f');x[72]=.02
l=Latch(1)
assert l.select(x,a,1,0,True)[0] is a
x[72]=.01
v,d,b=l.select(x,a,1,10,True)
assert b and d<=.10 and not v.any()
x[72]=.02
assert not l.select(x,a,1,20,True)[0].any()
try:l.select(x,a,1,40,True)
except ValueError:pass
else:raise AssertionError
up=effect(.099,.1);down=effect(.1,.099);same=effect(.1,.1);stay=effect(.1,.101)
assert up['crossing']==1 and down['crossing']==-1 and same['sign']==0
assert label([up]*4)==label([down]*4)=='FULL_DISCRIMINATION'
assert label([up,stay,up,stay])=='PARTIAL_INFLUENCE'
assert label([up,down,up,up])==label([up,up,same,up])=='NO_CLEAR_DISCRIMINATION'
assert verdict([label([up]*4)])=='CONTROLLED_FACTOR_FINDINGS'
assert verdict([label([stay]*4)])=='PARTIAL_FACTOR_FINDINGS'
assert verdict([label([same]*4)])=='NO_CLEAR_FACTOR_DISCRIMINATION'
from audit import sample_ok,terminal,count_good,limit,result,gap
assert sample_ok(.15,[.03,0,.05],False,True) and not sample_ok(.15,[.03,0,.051],False,True)
assert count_good(100,101,100,True)==101 and count_good(100,101,100,False)==0
assert [terminal(*([False]*k+[True]*(4-k)),12000) for k in range(5)]==['collision','goal','OOB','stuck','horizon']
assert result(None,300)=='cutoff' and limit([.01,-.01,.02],[0]*3)==[.005,-.005,.01]
assert abs(gap([0,0],[1,0],[.3,.5,.33,1])-.1)<2e-12
assert len(list(P('/proc/self/task').iterdir()))==1
checkres(measure())
save(F/'tests.json',dict(passed=True,audit=sha(W/'audit.py'),time=time.time_ns(),cases=['cú pháp','AST','nhiễu giả lập','chốt và mất hiệu lực','dấu và ngưỡng','hold','terminal','limiter','hình học tay']))
