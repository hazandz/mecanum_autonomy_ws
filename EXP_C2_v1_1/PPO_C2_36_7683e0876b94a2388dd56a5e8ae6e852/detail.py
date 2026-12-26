from pins import *
import math,csv,itertools,statistics as st
from collections import Counter
from math import hypot,dist
def stats(v):
 v=list(v);return [len(v),min(v),st.median(v),st.mean(v),max(v)] if v else []
def span(x):return max((len(list(g)) for ok,g in itertools.groupby(x) if ok),default=0)
def ok(v):return hypot(*v[:2])<=.03 and abs(v[2])<=.05
def err(p,goal):
 x,y,w=p;a=math.atan2(goal[1]-y,goal[0]-x)-w
 return math.atan2(math.sin(a),math.cos(a))
def corr(a,b):
 return st.correlation(a,b) if len(set(a))>1 and len(set(b))>1 else None
def unit(v):return [i/hypot(*v[:2]) for i in v[:2]]
def delta(x,y):return abs(math.atan2(math.sin(x-y),math.cos(x-y)))
p=read(U/'config.json');keys={r['key']:r for r in p['validation']};rows=[];phase=[];cross=[]
for a in 'AB':
 with (V/(a+'_eval.jsonl')).open() as f:
  for r in read(V/'episodes.json'):
   if r['id'][0]!=a:continue
   name=r['id'];q=keys[name[2:8]];goal=q['goal'];z=r['zone'];n=r['steps'];d=dict(r['diag']);bad=[]
   for i in range(10*n+1):bad.append(d[i] if i in d else bad[-1])
   xs=[json.loads(next(f)) for _ in range(n)]
   poses=[q['start']]+[x[10] for x in xs]
   pts=[t[:2] for t in poses];ds=[dist(t,goal) for t in pts]
   first=(z+9)//10
   idx=range(first,n);active=[xs[i] for i in idx]
   assert all(ds[i]<=.15 for i in idx) and len(active)==n-first
   t=[hypot(*x[8][:2]) for x in active];w=[abs(x[8][2]) for x in active]
   angles=[err(poses[i],goal) for i in idx]
   # Góc hình học chỉ dành cho chẩn đoán, không phải reference nhìn thấy trong observation.
   turns=[delta(b,c) for b,c in zip(angles,angles[1:])]
   for i in idx:
    v=xs[i][8];u=xs[i][9];b=bad[i*10];end=bad[i*10+10]
    key='0_30' if ds[i]<=.03 else '30_75' if ds[i]<=.075 else '75_150'
    phase.append((a,key,hypot(*v[:2]),abs(v[2]),hypot(*u[:2]),abs(u[2]),int(ok(v)),int(ok(u)),int(not b),int(not b and not end),int(not b and all(not g for g in bad[i*10:i*10+11])),int(not b and ok(v)),int(not b and not ok(v) and not end)))
   xy=pts[n-101:n]
   prevdiam=max(dist(u,v) for u,v in itertools.combinations(xy,2));prevprog=ds[n-101]-ds[n-1]
   diams=[max(dist(u,v) for u,v in itertools.combinations(pts[i-100:i+1],2)) for i in [n]]
   # Tách tín hiệu đơn lẻ. Không gán nhãn goal khác.
   cyc=sum(sum(x*y for x,y in zip(u[8][:2],v[8][:2]))<0 for u,v in zip(active,active[1:]))
   speed=[hypot(*x[9][:2]) for x in active]
   rows.append(dict(id=name,n_start_zone=len(t),target_ok=sum(ok(x[8]) for x in active),min_tv=min(t),max_tv=max(t),mean_tv=st.mean(t),mean_tw=st.mean(w),mean_iv=st.mean(speed),mean_iw=st.mean(abs(x[9][2]) for x in active),target_gt90=cyc,adj=len(t)-1,heading_jump90=sum(u>math.pi/2 for u in turns),median_heading_error=st.median(map(abs,angles)),corr_d_tv=corr(ds[first:n],t),corr_d_iv=corr(ds[first:n],speed),max_T_ok_samples=span('nhanh' not in b for b in bad[z:]),max_Y_ok_samples=span('quay' not in b for b in bad[z:]),prevdiam=prevdiam,prevprog=prevprog,diam=diams[0],last10_path=sum(dist(u,v) for u,v in zip(pts[-101:-1],pts[-100:])),end_heading_error=err(poses[-1],goal),zone_heading_error=err(poses[first],goal)))
   if name.endswith('o4_C1_bottom') or name.endswith('o7_top'):
    for j in sorted({z,n*10,*[k for k in d if k>=z and (not d[k] or not bad[k-1])] }):
     x=xs[(j-1)//10]
     cross.append(dict(id=name,tick=j,xy=x[17][(j-1)%10],d=dist(x[17][(j-1)%10],goal),diag=bad[j],action_end=x[1],target=x[8],issued_end=x[9]))
def tab(f,arr):
 with (D/f).open('x') as fp:
  w=csv.DictWriter(fp,fieldnames=list(arr[0]));w.writeheader();w.writerows(arr)
summ={}
for a in 'AB':
 s=[r for r in rows if r['id'][0]==a];h=summ[a]={}
 for k in ('0_30','30_75','75_150','all'):
  u=[v[2:] for v in phase if v[0]==a and (k=='all' or v[1]==k)]
  h[k]=dict(zip(['tv','tw','iv','iw','target_ok','issued_ok','start_ok','endpoints_ok','continuous','start_and_target','endpoints_bad_target'],[stats(x) if j<4 else sum(x) for j,x in enumerate(zip(*u))]))
 h['episode']={k:stats(r[k] for r in s if r[k]!=None) for k in s[0] if k!='id'}
 print(a,h['all'],[h['episode'][k] for k in ['max_T_ok_samples','max_Y_ok_samples','mean_tv','mean_tw','corr_d_tv','target_gt90']])
 print('trước cuối',Counter((r['prevdiam']<.1,r['prevprog']<.1) for r in s),'quay',sum(r['max_Y_ok_samples']>=101 for r in s))
tab('detail.csv',rows);tab('case_ticks.csv',cross)
with (D/'detail.json').open('x') as f:f.write(enc(summ))
