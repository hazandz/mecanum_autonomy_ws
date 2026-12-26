import sys,os
sys.path.insert(0,os.path.dirname(__file__))
from audit import *
tests=[]
def ok(k,b):
 need(b,k)
 tests.append(k)
def reject(k,fn):
 try:fn()
 except ValueError:tests.append(k);return
 raise AssertionError(k)
for f in W.glob('*.py'):compile(f.read_text(),str(f),'exec')
ok('đủ nguồn',all((W/k).is_file() for k in ['audit.py','once.py','assess.py','history.py','cohort.py']))
ok('khe đoạn',abs(gap([-1,0],[1,0],[-.1,.1,.33,3.8])-.1)<1e-14)
ok('cắt hộp',gap([-1,0],[1,0],[-.1,.1,-.1,3.8])<0)
ok('khe tường',gap([0,0],[3,0],None)==.77)
ok('giữ biên',sample_ok(.15,[.03,0,.05],False,True))
ok('vượt tốc độ',not sample_ok(.15,[.03,.001,.05],False,True))
ok('mất hiệu lực',not sample_ok(0,[0,0,0],False,False))
ok('đếm 100/101',count_good(100,101,100,True)==101 and count_good(100,101,100,False)==0)
reject('mất tick',lambda:count_good(1,3,1,True))
for j,b in enumerate(['collision','goal','OOB','stuck','horizon']):
 ok(b,terminal(*[i>=j for i in range(4)],12000)==b)
ok('cutoff',result(None,300)=='cutoff' and terminal(False,False,False,False,3000)==None)
ok('đứng yên',stuck([(i*10,[0,0],1.) for i in range(101)]))
ok('ngưỡng',intervention(.1,None) and not intervention(.101,None) and not intervention(.09,1))
ok('giảm tốc',limit([-.01,.005,.1],[0,0,0])==[-.005,0,.09])
reject('thiếu bản ghi',lambda:take(iter([])))
reject('sai ID',lambda:paircheck(['a'],['b']))
reject('sai kích thước',lambda:observation('AA=='))
reject('thiếu trường',lambda:shape([],[]))
a=dict(goal=True,samples=101,reason='goal',gap=.1,zone=3,clean_zone=True,returned=False)
ok('cổng đạt',not gates(a,a,True))
ok('giới hạn',gates(a,dict(a,samples=100,gap=.09,returned=True),True)==['goal_hold','clearance','return_kept'])
ok('không áp dụng',not gates(a,dict(a,clean_zone=False),False))
# Một hàng số học giả định chạm biên sau 25 micromét, không chạy mô hình hay môi trường.
k='tay';name='B_tay';z=[0.]*3;goal=[.95,0.];b=[.230025,.3,-.1,.1]
v=dict(key=k,seed=1,boxes={'top':b},goal=goal,start=z,x=.265)
reset=dict(kind='reset',id=name,group='top',epoch=1,seed=1,key=k,pose=z,goal=goal,bounds=b,zero=z,swap=False)
noise=rand(k,1,10).tolist()
cmd=[.005,0.,0.];loc=[.000025,0.,0.];est=propagate(z,z,noise,.1)
raw=struct.pack('<72f',*([.5]*72))+tail(z,goal,z,z)
nxt=raw[:288]+tail(est,goal,noise,cmd)
reset['scan']=sha(raw[:288])
out=[1.,0.,0.];target=[.25,0.,0.];std=[1.]*3
q=[name,10,sha(raw),sha(raw),sha(raw[288:]),out,out,out,target,cmd,loc,noise,[.00005,-.01,0.,-.00002,-15.],0.,1,1.,'collision',[loc[:2]],sha(nxt),std,0]
u=[name,1,1,0,base64.b64encode(raw).decode(),10*struct.unpack('<f',raw[288:292])[0],False,False,out,target,z,est,[[1,cmd,.949975,True,True,None,1.,0.]],'a'*64,'b'*64,noise,True]
def hand():
 return arm_score('B',1,v,'top',dict(id=k),iter([q]),iter([u]),iter([reset,[name,1,0,'B'],dict(kind='episode',id=name)]),{},std,iter([[name,base64.b64encode(nxt).decode()]]))[0]
r=hand()
ok('bản ghi tính tay',r['path']==.000025 and r['reason']=='collision' and r['seconds']==.01 and r['gap']==0 and not r['goal'])
u[1]=2
reject('sai epoch',hand)
write('tests.json',dict(passed=len(tests),names=tests,audit=digest(W/'audit.py'),time=time.time_ns()))
print(len(tests))
