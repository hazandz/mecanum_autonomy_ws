"""Đối chiếu độc lập bằng CSV và math.fsum, không dùng quaternion làm chuẩn."""
from pathlib import Path
import csv,math,json,statistics as st
d=Path('deliver/CALIBRATION-03')
def read(t,topic):
 with (d/(t+'_'+topic+'.csv')).open() as f:return list(csv.DictReader(f))
for p in sorted(d.glob('F04?_analysis.json')):
 t=p.name[:4];m=json.loads(p.read_text())['summary'];x=read(t,'imu_raw');y=read(t,'imu')
 v=m['imu_raw'];l,h=v['window']
 if not v["active"]:print(t,"INVALID_TIMEOUT");continue
 a=[float(r['gz']) for r in x];ts=[int(r['header_ns']) for r in x];b=st.mean(a[:150])
 deg=math.degrees(math.fsum((ts[i]-ts[i-1])*(a[i]+a[i-1]-2*b)/2e9 for i in range(l+1,h+1)))
 assert abs(deg-v['bias_corrected_deg'][2])<1e-8
 print(t,'gyro_deg',deg,'quat_deg',m['imu']['quat_delta_deg'],'dau_va_cuoi_ms',[(int(xx['header_ns'])-int(yy['header_ns']))/1e6 for xx,yy in [(x[0],y[0]),(x[-1],y[-1])]],'cal',len(json.loads(p.read_text())['calibration']))
