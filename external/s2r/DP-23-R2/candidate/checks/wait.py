import sys
from pathlib import Path
sys.path.insert(0,str(Path('checks').resolve()))
from native import *
a,cap,host=setup(0)
host.wait_until=lambda end:None
th=threading.Thread(target=fire,args=('G',))
th.start()
assert lib.arrived(ord('G'))
release('O')
out=[]
def poll():
 try:a.poll(end)
 except ValueError as e:out.append(str(e))
 else:out.append('ok')
t=ticks()
end=t+30*MS
poller=threading.Thread(target=poll)
poller.start()
assert lib.arrived(ord('O'))
poller.join(.15)
blocked=poller.is_alive()
print('hạn',end,'kiểm tại',ticks(),'còn chờ',blocked)
release('G')
th.join(1);poller.join(1)
assert not th.is_alive() and not poller.is_alive()
print('kết quả',out,cap.errors)
ok=a.detach(ticks()+SEC)
if tag=='v2':
 assert blocked and out==['ok'] and ok
 assert a.cleanup(ticks()+SEC)
else:
 assert not blocked and out==['timeout'] and not ok and a in a.retained
 assert not a.cleanup(ticks()+SEC)
 print('PASS giới hạn chờ thứ tự')
