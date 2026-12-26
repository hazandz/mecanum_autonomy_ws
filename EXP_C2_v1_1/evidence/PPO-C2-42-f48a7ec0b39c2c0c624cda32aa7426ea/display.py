import json,statistics as st
r,w,s=[json.load(open(k+'.json')) for k in ['cases','windows','signals']]
def mm(v):return round(v*1000,4)
for i,x in enumerate(r[30:]):
 b,h=x['B'],x['H']
 print(i,'B/H',*[ (mm(z['gap']),z['M'],z['spans'],z['count'],z['trigger_tick'],z['zero_tick'],z['ticks'],z['pass_tick'],z['return_tick'],mm(z['end_d'])) for z in (b,h)],h['first_div'],mm(min(x['cert'])))
 v=s[i*2+1]
 for y in w:
  if y['id']!=h['id']:continue
  k=y['end'];p=next(p for p in v['ticks'] if p['k']==k);j=next(j for j in v['decisions'] if j['t']==(k-1)//10*10)
  def vec(t):return ','.join(str(round(a,4)) for a in t)
  print(y['stage'],k,round(p['gap']*1e3,2),vec(p['xy']),round(p['d'],4),'yaw',round(j['pose'][2],3),'B',vec(j['B']),'v',vec(p['v']),'proj',vec(j['project_B']),'lid',j['sector'],round(j['range_m'],4),'dg',round(mm(y['dgap']),2),'rate',y['rate'],'lag',y['lag'],('nearest '+vec(p['geom'][3])+' f'+str(round(p['geom'][1],5))) if y['stage']=='M' else '')
for group in (r,*[r[i:i+10] for i in (0,10,20,30)]):
 dif=[mm(x['H']['end_d']-x['B']['end_d']) for x in group];d=[mm(x['H']['gap']-x['B']['gap']) for x in group]
 print(len(group),'err',min(dif),max(dif),st.mean(dif),'gap',d,'ret',[(x['id'],x['H']['pass_tick']) for x in group if x['B']['returned']],'clean',*[sum(u[ch]['clean_zone'] for u in group) for ch in 'BH'])
