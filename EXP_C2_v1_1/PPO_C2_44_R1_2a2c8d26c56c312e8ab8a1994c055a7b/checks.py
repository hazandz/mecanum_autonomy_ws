from numeric import *
def checks():
 tests=[]
 def test(name,b):
  assert b,name
  tests.append(name)
 def reject(name,fn):
  try:fn()
  except (AssertionError,KeyError,OSError,ValueError,TypeError,StopIteration):tests.append(name);return
  raise AssertionError(name)
 assert not (F/'started.json').exists() and not (F/'freeze.sha256').exists()
 allowed.update(raw(F/'allowlist.json'))
 test('ghim tuyệt đối',get(S/'design.md')==S/'design.md')
 test('đường dẫn con',path('mpl/fontlist-v3.11.0.json',D)==D/'mpl/fontlist-v3.11.0.json')
 for i,s in enumerate(['../design.md',str(S)+'/../'+S.name+'/design.md',str(S)+'//design.md','/etc/passwd','none','/proc/self/cwd','./design.md',str(D)+'/mpl/../report.md']):
  reject('loại đường dẫn '+str(i),lambda:path(s,S))
 reject('thiếu ghim',lambda:get(W/'meter.py'))
 reject('khóa trùng',lambda:parse('{"x":1,"x":2}'))
 reject('thiếu dữ liệu',lambda:take(iter([])))
 reject('thiếu quan sát',lambda:obs('AAAA'))
 def code(expr):return 'def forecast(x,actions):\n a=x\n y='+expr+'\n prior=y.astype(float)*SCALE\n return prior'
 test('bí danh từ lịch sử',prior_slice(code('a[78:81]')) and 'prior' not in globals_read(code('a[78:81]')))
 for z in ['truth[78:81]','a[75:78]','actions[78:81]','a[78:81]+hidden','a[78:81] if case else a[78:81]']:
  reject('nguồn sai '+z,lambda:prior_slice(code(z)))
 reject('ngoại vi',lambda:globals_read(code('a[78:81]')+'+secret'))
 reject('bí danh đọc tệp',lambda:globals_read('fn=open\ndef forecast(x,actions):return fn(x)'))
 res=flow()
 test('bộ ví dụ cũ',res['tests']==13 and res['rejected']==11)
 test('hình học vuông góc',gap([-.5,0],[.5,0],[-.1,.1,.33,.4])[0]==Dec('.10'))
 test('góc',gap([0,0],[0,0],[.3,.5,.4,.6])[:2]==(Dec('.27'),'LB'))
 test('tường',gap([3.67,0],[3.6,0],[-1,0,0,1])[:2]==(Dec('.10'),'wall'))
 test('giao',gap([-1,0],[1,0],[-.1,.1,-.2,.2])[0]==Dec('-.23'))
 test('ngưỡng khe',pass100(.1) and not pass100(math.nextafter(.1,0)))
 test('giữ 101',runlength(100,Dec('.15'),[.03,0,-.05],True,False)==101)
 for bad in [(Dec('.150001'),zero,True,False),(Dec(0),[.03,.001,0],True,False),(Dec(0),[0,0,.051],True,False),(Dec(0),zero,False,False),(Dec(0),zero,True,True)]:
  test('ngắt giữ '+str(bad),runlength(100,*bad)==0)
 for i,k in enumerate(['collision','goal','OOB','stuck','horizon']):test(k,terminal(*([False]*i+[True]*(4-i)),12000)==k)
 test('cutoff',terminal(False,False,False,False,3000) is None)
 test('stuck',stalled([([0,0],Dec(1))]*101) and not stalled([([0,0],Dec(1))]*100+[([.1,0],Dec(1))]))
 test('giảm tốc',issue([-.1,.1,.2],zero)==[-.095,.095,.19])
 x=[.5]*72+[.5,0.,1.]+zero+[1.,-.5,.25];x[36]=fp(.34/8)
 blob=base64.b64encode(struct.pack('<81f',*x)).decode()
 test('lệnh trước',check_obs(blob,zero,[5.,0.],zero,[.25,-.1,.2])[1]==x)
 reject('lệnh trước sai',lambda:check_obs(blob,zero,[5.,0.],zero,zero))
 x[78:]=zero
 h=[1.,0.,0.]
 close(bound(x,zero),8*x[36]-.237101)
 close(bound(x,h),8*x[36]-.237101-.005*(math.cos(math.radians(2))+.035))
 test('chuyển hướng khả thi',oracle(x,h,False,True)['change'] and not oracle(x,h,False,True)['no_feasible'])
 x[36]=fp(.32/8)
 test('không khả thi',oracle(x,h,False,True)['index']==10 and oracle(x,h,False,True)['no_feasible'])
 test('giữ chốt',oracle(x,zero,True,True)['mode']=='latch_blocked')
 reject('không hợp lệ',lambda:oracle(x,h,False,False))
 reject('chốt khác zero',lambda:oracle(x,h,True,True))
 reject('không trả toàn bộ',lambda:oracle([1.]*81,h,False,True))
 reject('không hữu hạn',lambda:oracle([math.nan]+x[1:],h,False,True))
 a=list(range(21));b=list(range(17));b[8:10]=[zero,zero]
 prefix(a,b,a,b,zero,False)
 for idx in [2,5,8,19]:
  fake=a.copy();fake[idx]=-1
  reject('prefix '+str(idx),lambda:prefix(a,b,fake,b,zero,True))
 c=b.copy();c[13]=0;reject('băm trạng thái',lambda:prefix(a,b,a,c,zero,True))
 c=b.copy();c[10]=0;prefix(a,b,a,c,zero,True)
 reject('toàn đường',lambda:prefix(a,b,a,c,zero,False))
 test('góc sector',2*math.sin(math.pi/180)<.035)
 test('đĩa nhỏ',math.sqrt(2)*.005<.0071 and (.5+math.sqrt(2)*.005)*math.sin(math.pi/360)<.005)
 test('quãng phanh',.1*math.hypot(.25,.2)+.0625+.04<.135)
 test('giới hạn luồng',len(list(P('/proc/self/task').iterdir()))==1 and np.__version__=='1.26.4')
 return dict(passed=tests,count=len(tests),static=res,sample=safe())
if __name__=='__main__':
 v=checks();print(v['count'])
 if sys.argv[1]=='save':save('checks.json',v)
