import json,math,statistics
r,w,s=[json.load(open(k+'.json')) for k in ['cases','windows','signals']]
def fmt(v,n=4):return ','.join(f'{x:.{n}f}' for x in v)
def m(t):return round(1000*t,4)
def cell(x):return str(x) if x!=None else '—'
with open('tables.md','x') as f:
 def say(x):print(x,file=f)
 def row(*v):say('| '+' | '.join(map(cell,v))+' |')
 def table(*v):row(*v);row(*(['---']*len(v)))
 say('# PPO-C2-42 · 25/12/2026 · Phụ lục số liệu\n\nThứ tự plan.json, chỉ số 30–39 từ 0. Đơn vị mm và độ ở bảng này. x đầu −950, đích +950. Hộp rộng 200, biên ngoài ±3800. key là v41_G4_ii, nhiễu gắn cả key, seed và tick. Khe ba đoạn theo đúng route đã lưu.\n')
 table('ii','phía','y đầu','yaw','y đích','x tâm','mép trong y','seed','ba khe mm')
 for i,x in enumerate(r[30:]):
  v=x['config'];a,b,c,d=next(iter(v['boxes'].values()))
  row(f'{i:02}',x['id'].split('_')[-1],m(v['start'][1]),round(math.degrees(v['start'][2])),m(v['goal'][1]),m(v['x']),m(c if i%2==0 else d),v['seed'],fmt([1000*j for j in x['cert']],6))
 say('\n## Diễn biến theo tick\n\nKhe và sai số cuối mm. M là tick min đầu tiên. Cột dưới 100 ghi lần đầu / tổng số tick / tick ra lần đầu, dấu — là không có. Xem cases.json cho mọi khoảng, kể cả tái vi phạm. T là đầu quyết định tại ngưỡng, chỉ H chốt, Δ là tick đầu issued khác nhau.\n')
 table('ii','nhánh','khe','M','dưới 100','T','Δ','zero','hold','cuối','d cuối','qua','quay lại')
 for i,x in enumerate(r[30:]):
  for ch in 'BH':
   z=x[ch];span=z['spans']
   row(f'{i:02}',ch,m(z['gap']),z['M'],' / '.join(map(cell,[span[0][0],z['count'],z['recovery'][0]])) if span else '— / 0 / —',z['trigger_tick'],z['first_div'],z['zero_tick'],z['hold_tick'],z['ticks'],m(z['end_d']),z['pass_tick'],z['return_tick'])
 say('\n## Cửa sổ H, B trùng đến hết T\n\nA trước khi vi phạm hoặc lệch tương ứng, M cuối cửa sổ tại min, L ngay trước chốt. Quyết định s cấp lệnh tại k cuối cửa sổ. XY và d thật tại k, yaw rad tại s. Khe và biến thiên khe, d trong 10 tick dùng mm. Sector thấp nhất và khoảng chuẩn hóa nhân 8 m tại s. Chiếu B lên hướng đích và hướng hộp tại s, đơn vị m/s. Số tick chạm biên thay đổi / lệch target chọn theo từng trục. M của bottom H xảy ra sau chốt nên chỉ đọc B như ứng viên.\n')
 table('ii','mốc','k','s','xy m','yaw(s)','d','khe','Δkhe','Δd','sector/m','chiếu B','biên / lệch','tốc độ XY đầu,cuối')
 for i,z in enumerate(s[1::2]):
  for v in sorted((v for v in w if v['id']==z['id']),key=lambda j:j['end']):
   k=v['end'];p=next(p for p in z['ticks'] if p['k']==k);j=next(j for j in z['decisions'] if j['t']==(k-1)//10*10)
   row(f'{i:02}',v['stage'],k,j['t'],fmt(p['xy'],5),round(j['pose'][2],5),m(p['d']),m(p['gap']),m(v['dgap']),m(v['dd']),str(j['sector'])+'/'+str(round(j['range_m'],5)),fmt(j['project_B'],5),str(v['rate'])+' / '+str(v['lag']),fmt(v['speed'],5))
 say('\n## Chi tiết tín hiệu H\n\nMỗi dòng ở đầu quyết định s. obs[72:81] theo method.md. μ trùng clip, đơn vị chuẩn hóa. B và target chọn theo vx, vy m/s, wz rad/s. issued(k) tại tick cuối cửa sổ hoặc tick đầu sau chốt. Tất cả issued của cửa sổ và dữ liệu B trong signals.json.\n')
 table('ii','mốc','s','k','obs[72:81]','μ','B','target','issued(k)')
 for i,z in enumerate(s[1::2]):
  for label,k in [(v['stage'],v['end']) for v in w if v['id']==z['id']]+[('T',r[30+i]['H']['trigger_tick']+1)]:
   p=next(p for p in z['ticks'] if p['k']==k);j=next(j for j in z['decisions'] if j['t']==(k-1)//10*10)
   row(f'{i:02}',label,j['t'],k,fmt(j['tail'],5),fmt(j['raw'],5),fmt(j['B'],5),fmt(j['target'],5),fmt(p['v'],5))
