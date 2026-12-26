from pathlib import Path
src=Path(__file__).with_name('fixture.py')
prefix=src.read_text().split('\nfor path in (False,True):')[0]
exec(compile(prefix,str(src),'exec'))
assert not old
with pytest.MonkeyPatch.context() as patch:
 f,w,s,b,a,q,n,fifo=sample(patch)
 status(f,97)
 v=s(b,t.INFO)
 original=snapshot(q,w)
 f.clock.steady+=499*t.MS
 read=threading.Event()
 locked=threading.Event()
 observed=[]
 def trace(frame,event,arg):
  if event=='line' and frame.f_code.co_filename==str(C/k):
   if frame.f_lineno==7529 and not read.is_set():
    observed.append(frame.f_locals['now_ns']-v.received_steady_ns)
    read.set()
    assert locked.wait(2)
   if frame.f_lineno==7530:
    observed.append(f.clock.steady-v.received_steady_ns)
  return trace
 def duplicate():
  sys.settrace(trace)
  try:return s(b,t.INFO)
  finally:sys.settrace(None)
 with ThreadPoolExecutor(max_workers=1) as pool:
  fut=pool.submit(duplicate)
  assert read.wait(2)
  with q.lock:
   locked.set()
   f.clock.steady+=1
  assert fut.result(timeout=2) is None
 assert observed==[500000000,500000001] and snapshot(q,w)==original and n==[(34,2000000000)]
 print('Tuổi steady tại đọc và sau khóa',observed,'bỏ qua, không cấp mới')
 with pytest.raises(RuntimeError,match='duplicate lacks'):s(b,t.INFO)
 print('Cùng tuổi 500000001 ns trước lấy mốc bị từ chối')
with pytest.MonkeyPatch.context() as patch:
 f,w,s,b,a,q,n,fifo=sample(patch)
 s(b,t.INFO)
 for i in range(35,162):
  f.advance(t.MS)
  s(t.encode(f.receipt(i)),t.INFO)
 assert len(q._receipt_views)==128 and s(b,t.INFO) is None
 f.advance(t.MS)
 s(t.encode(f.receipt(162)),t.INFO)
 assert 34 not in q._receipt_views and 34 not in q._receipt_bytes
 with pytest.raises(ValueError,match='publication source/order/context'):s(b,t.INFO)
 assert q.fault and len(w._r06c_held_receipts)==129
 print('128 giữ khóa 34, 129 loại 34, phát lại bị từ chối')
print('OK')
