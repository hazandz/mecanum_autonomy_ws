"""Liệt kê các thứ tự sự kiện hữu hạn. Không gọi mã sản phẩm."""
import itertools as it,json
out={}
def merges(a,b):
    for ii in it.combinations(range(len(a)+len(b)),len(a)):
        x,y=iter(a),iter(b)
        yield ''.join(next(x if n in ii else y) for n in range(len(a)+len(b)))
# D chết, O phát hiện, F Final biết, N interlock nhận lỗi.
# C kiểm cục bộ, P publish, R receipt, Q hàng, L/A hai CAS, l/a trả về.
for mode,events in [('NEW','CPRQLlAa'),('HELD','LlAa')]:
    counts={}
    for seq in ('DOFN','DONF'):
        for t in merges(events,seq):
            # Phương án chỉ kiểm Final một lần và nhận lỗi tại CAS cục bộ
            before=lambda u,v:t.index(u)<t.index(v)
            ok=mode=='HELD' or before('C','F')
            lin=ok and before('L','N')
            ang=lin and before('A','N')
            for name,hit in [('tong',True),('CAS_sau_N',lin and before('N','L') or ang and before('N','A')),
                  ('setter_cu',lin and before('N','l')),('CAS_sau_O',lin and before('O','L')),
                  ('CAS_sau_D',lin and before('D','L')),('tach_truc',lin and not ang),
                  ('khe_publish',ok and mode=='NEW' and before('F','P')),
                  ('khe_receipt',ok and mode=='NEW' and before('P','F') and before('F','R'))]:
                n,w=counts.get(name,(0,None))
                counts[name]=(n+int(hit),w or (t if hit else None))
    assert not counts['CAS_sau_N'][0] and all(counts[k][0] for k in ('setter_cu','CAS_sau_O','tach_truc'))
    if mode=='NEW':assert counts['khe_publish'][0] and counts['khe_receipt'][0]
    out[mode]=counts
# Chỉ dẫn chứng lịch cũ, không gán các trạng thái này cho DDS thật.
out['cu']=['wait STOP Task take callback','wait Task STOP take callback','C D O P R','C D O F P','D O L l N','P D O R Q L l A a N']
# Hai đầu liên tiếp, cùng một wait. H là entry đã kiểm lại, M là sửa trạng thái,
# T take, B giữ cục bộ, K callback xong, U nhả nhóm. X làm mất quyền của lượt cũ.
rows=[]
for reason,head,cut in it.product(('STOP','expiry','ABA','reset'),('event-sub','sub-service'),range(15)):
    order='GWHMTBKUHMTBKU'
    seq=order[:cut]+'X'+order[cut:]
    old=True;waiting=busy=False; h=m=t=b=k=0; log=''
    for op in seq:
        if op=='X':old=False
        elif op=='G':
            if not old:continue
            waiting=True
        elif op=='W':
            if not waiting:continue
            waiting=False
        elif op=='H':
            if not old:continue
            assert not busy
            busy=True;h+=1
        elif not busy:continue
        elif op=='M':m+=1
        elif op=='T':t+=1
        elif op=='B':b+=1
        elif op=='K':k+=1
        elif op=='U':busy=False
        log+=op
    assert h==m==t==b==k==seq.split('X')[0].count('H') and not busy
    assert not set(log.split('X')[1])&set('GH')
    rows.append([reason,head,cut,log,h,('xét AD-02 nếu đủ chứng cứ' if reason=='STOP' else 'giữ đầu cũ') if h<2 else 'hết hai đầu'])
out['cat']=rows
out['bien']={str(n):[n<2_000_000,n<10_000_000] for n in (1999999,2000000,2000001,9999999,10000000,10000001)}
out['ngoai_mo_hinh']=['take rồi chết trước B','kẹt trước khi nhả nhóm','chết khi đang publish','mất thông báo vĩnh viễn','không có chặn thời gian scheduler']
print(json.dumps(out,ensure_ascii=False,indent=1))
