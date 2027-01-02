import dataclasses as dc
import lidar as Li
dt=10000000
wire=tuple(map(float,np.float32([-math.pi,math.radians(179),math.pi/180,.1,8.])))
def sectors(x,t,ep,blind=frozenset()):
 fields=(x.angle_min,x.angle_max,x.angle_increment,x.range_min,x.range_max)
 L.require(fields==wire and x.header.frame_id=='lidar_frame' and len(x.ranges)==360,'lưới/frame')
 # Lưới danh định SDF có đầu cuối đóng 179 độ. So bit float32 trước khi dùng lưới FULL_TURN.
 L.require(all(v==math.inf or x.range_min<=v<=x.range_max for v in x.ranges),'tia không hợp lệ')
 profile=dc.replace(S.PROFILE,source='Gazebo/Direct360',generation=ep)
 scan=Li.Scan(profile.source,x.header.frame_id,ns(x.header.stamp),S.G,tuple(x.ranges),ep,True,blind)
 r=Li.classify_scan(scan,profile,now_ns=t)
 L.require(r.sectors is not None,r.reasons)
 return r.sectors
def encode(ep,start,t,x,fk,issued,g):
 L.require(type(ep) is int and ep>0 and type(t) is int and type(start) is int and fk and issued,'thiếu mẫu')
 e,tv,p,v=fk
 i,ti,q=issued
 L.require(ep==e==i and tv==t and t>=start and (t-start)%(10*dt)==0 and ti==max(start,t-2*dt),'thời gian/phiên')
 h=sectors(x,t,ep)
 L.require(len(p)==3 and len(g)==2 and all(map(math.isfinite,(*p,*g))),'pose')

 u=L.norm(q)
 L.require(all(-1<=v<=1 for v in u),'vận tốc')
 L.require(admitted==(ep,t,v) and not bad_wire,'chưa qua kiểm tra')
 base=np.array(h+S.reference(p,g)+(0.,)*3+u,dtype=np.float32)
 z,x,y=dom.encode(v,base,variant)
 emit('encoding',t,epoch=ep,variant=variant,v=v,x=x,y=y,amount=[a-b for a,b in zip(x,y)],events=[(i,'SATURATION' if variant=='B' else 'OUTSIDE_U') for i,a in enumerate(x) if abs(a)>1])
 L.require(z.shape==(81,) and np.isfinite(z).all(),'81D')
 z.setflags(write=False)
 return z
def rates(j,k):
 return tuple(j['Wheel_'+s+'_Joint'][k] for s in ('LF','RF','LB','RB'))
def readfk(t):
 a,b=rates(wheels[t-dt],0),rates(wheels[t],0)
 return tuple(float(d)*100 for d in ph.fk(tuple(y-x for x,y in zip(a,b))))
