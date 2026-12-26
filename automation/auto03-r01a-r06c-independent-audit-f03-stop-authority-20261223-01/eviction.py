from pathlib import Path
src=Path(__file__).with_name('fixture.py')
exec(compile(src.read_text().split('\nfor path in (False,True):')[0],str(src),'exec'))
assert not old
with pytest.MonkeyPatch.context() as patch:
 f,w,s,b,a,q,n,fifo=sample(patch)
 print('Mốc đã gắn khi khởi tạo',tuple(q._receive_ros_by_steady.items()))
 s(b,t.INFO)
 for i in range(35,162):
  f.advance(2*t.MS)
  s(t.encode(f.receipt(i)),t.INFO)
 assert len(q._receipt_views)==128 and s(b,t.INFO) is None
 f.advance(2*t.MS)
 s(t.encode(f.receipt(162)),t.INFO)
 assert 34 not in q._receipt_views and 34 not in q._receipt_bytes
 with pytest.raises(ValueError,match='publication source/order/context'):s(b,t.INFO)
 assert q.fault and len(w._r06c_held_receipts)==129
 print('128 giữ khóa 34, 129 loại 34, phát lại bị từ chối')
print('OK')
