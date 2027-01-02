import csv,json,os,math,sys,re,subprocess as sp
from pathlib import Path
def lines(f):
 if f.is_file():
  with f.open() as g:yield from g
 else:
  with sp.Popen(['zstd','-dcq',str(f)+'.zst'],stdout=sp.PIPE,text=True) as proc:
   yield from proc.stdout
   assert proc.wait()==0
def collect(p):
 a=list(map(json.loads,lines(p/'resources.jsonl')))
 s=(p/'session.log').read_text()
 def lo(k):return min(x[k] for x in a)
 def hi(k):return max(x.get(k,0) or 0 for x in a)
 def delta(k):return a[-1][k]-a[0][k]
 ids=set(sum([x['pids'] for x in a],[]))|set(map(int,re.findall(r' pid (\d+)',s)))
 residue=[i for i in ids if Path('/proc',str(i)).exists()]
 rc=dict(re.findall(r'(gazebo|bridge|control|rsp|create|topic|actor) rc (-?\d+)',s))
 t0=None
 for l in lines(p/'samples.jsonl'):
  if t0 is None and l.startswith('{"kind": "reset"'):t0=json.loads(l)
 x=re.search(r'(\d+\.\d+) Kết thúc',s)
 last=next((int(l.split()[-1]) for l in s.splitlines() if ' Nhận zero cuối VelocityControl ' in l),None)
 duration=(last-t0['ns'])/1e9 if last and t0 else None
 wall=float(x[1])-t0['wall'] if x and t0 else None
 return dict(run=p.name,received_ns=last,sim_s=duration,wall_s=wall,rtf=duration/wall if wall else None,samples=len(a),duration_monitor=delta('mono'),gap=hi('gap'),db_ms=hi('bridge_db_ms'),ram_min_KiB=lo('ram'),peak_B=hi('peak'),min_head_KiB=lo('head'),oom=hi('oom'),full_us=delta('full'),some_us=delta('some'),swap_min_KiB=lo('swap'),swap_in_KiB=delta('swapin'),swap_out_KiB=delta('swapout'),fs_start=a[0]['free'],fs_end=a[-1]['free'],min_free=lo('free'),min_inodes=lo('inodes'),max_project=hi('need_B'),reserve=hi('fs_reserve'),rtf_min_project=lo('project_rtf'),reasons=[r['reasons'] for r in a if r['reasons']],closed='ACK Stop đồng bộ và RenderTeardown' in s,zero=s.count('Nhận zero cuối'),child_rc=rc,residue=residue,rc0='Mã thoát 0 ' in s,state=(p/'end').read_text().splitlines()[0],allocated=sum(f.stat().st_blocks*512 for f in p.rglob('*') if f.is_file()))
if __name__=='__main__':
 a=[collect(f.parent) for f in sorted(Path('.').glob('*/end'),key=lambda f:f.stat().st_mtime_ns)]
 w=csv.DictWriter(sys.stdout,a[0],lineterminator='\n');w.writeheader();w.writerows(a)
