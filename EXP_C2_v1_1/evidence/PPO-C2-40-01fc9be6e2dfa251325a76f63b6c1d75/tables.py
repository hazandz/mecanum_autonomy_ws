"""Trình bày bảng từ kết quả đã tính, không thực hiện đánh giá."""
import json,collections
from pathlib import Path
def get(k):return json.loads(Path(k+'.json').read_text())
s=get('summary');pairs=get('pairs')
def val(x,scale=1):return '–' if x is None else f'{x*scale:.3f}'
def duo(q,k,scale=1):return ' / '.join(val(q[z][k],scale) for z in 'BH')
with open('tables.md','x') as f:
 def show(*a):print(*a,file=f)
 show('# PPO-C2-40 · Bảng kết quả 25/12/2026')
 show('\nB đứng trước H trong mỗi ô ghép. H là B-Hybrid. Đơn vị SI, khoảng hở và quãng phanh tính bằng mm. Dấu – là không quan sát được sự kiện trong lượt, không quy đổi thành 0. Thời gian tính từ reset trừ khi ghi rõ từ ngưỡng.\n')
 show('|Nhánh · nhóm · mức|Empty zone /4|Top sạch /4|Bottom sạch /4|Đủ hai phía /4|Goal /12|Collision hoặc OOB /12|Khe min mm|Primary theo tỷ lệ|')
 show('|---|---:|---:|---:|---:|---:|---:|---:|---|')
 for name,g in s['groups'].items():
  show('|',name,'|',g['empty'],'|',g['top'],'|',g['bottom'],'|',len(g['both']),'|',g['goal'],'|',g['unsafe'],'|',val(g['minimum'],1000),'|','Đạt' if g['primary'] else 'Trượt','|')
 show('\nMỗi nhóm dùng lại bốn cảnh empty cho cả hai mức. Mẫu số theo mức là 12, không cộng hai mức để tính tổng.\n')
 show('|Đại lượng|B n|B min / TB / max|H n|H min / TB / max|')
 show('|---|---:|---|---:|---|')
 for k in sorted(set(s['stats']['B'])|set(s['stats']['H'])):
  line='|'+k+'|'
  for ar in 'BH':
   n,*v=s['stats'][ar].get(k,[0])
   line+=str(n)+'|'+' / '.join(val(x,1000 if k in ['gap','post_gap','stop_m'] else 1) for x in v)+'|'
  show(line)
 show('\n## Kết quả theo cặp\n')
 show('|Cặp|Kết thúc B / H|Mẫu giữ dài nhất B / H|Zone tick B / H|Clean zone B / H|Khe min B / H|Δ khe|Đường B / H (m)|Δ đường (m)|Δ góc (rad)|Cờ cần xem|')
 show('|---|---|---|---|---|---|---:|---|---:|---:|---|')
 for q in pairs:
  a,b,d=q['B'],q['H'],q['delta']
  show('|',q['id'],'|',a['reason'],'/',b['reason'],'|',a['samples'],'/',b['samples'],'|',a['zone'],'/',b['zone'],'|',int(a['clean_zone']),'/',int(b['clean_zone']),'|',duo(q,'gap',1000),'|',val(d['gap'],1000),'|',duo(q,'path'),'|',val(d['path']),'|',val(d['turn']),'|',', '.join(q['fail']+q['review']) or '–','|')
 show('\n## Từ lần đầu d_obs ≤0,10 m\n')
 show('B chỉ ghi mốc đối chiếu. H chốt tại mốc. Thời gian tới kết thúc B gồm cả phần tiếp tục chạy. Tọa độ theo trục thế giới proxy, yaw rad. Cột lệch H dùng quy tắc C39.\n')
 show('|Cặp|t (s)|x, y, yaw|d_obs / d thật (mm)|Tới issued zero B / H (s)|Đường tới zero B / H|d tại zero B / H (mm)|Đến cuối B / H (s)|Đường sau mốc B / H (m)|Lệch H|')
 show('|---|---:|---|---|---|---|---|---|---|---|')
 for q in pairs:
  a=q['H']
  show('|',q['id'],'|',val(a['trigger_tick'],.01),'|',', '.join(map(val,a['trigger_xyz'] or [])),'|',val(a['obs_m'],1000),'/',val(a['true_m'],1000),'|',duo(q,'zero_s'),'|',duo(q,'stop_m',1000),'|',duo(q,'stop_d',1000),'|',duo(q,'commit_s'),'|',duo(q,'post_path'),'|','Có' if a['late'] else ('–' if a['late'] is None else 'Không'),'|')
 show('\nĐối chiếu hiệu H trừ B với độ chính xác lưu trong pairs.json và pairs.csv. Cờ review ghi bất lợi số học, kể cả ở phần đường sau mốc. Xem báo cáo để diễn giải. Không coi empty là trường hợp có hộp để tính clean_zone.')
