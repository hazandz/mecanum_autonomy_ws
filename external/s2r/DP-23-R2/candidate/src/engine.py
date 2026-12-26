"""Ghép một cửa sổ đã neo. Không có nguồn lịch phát độc lập."""
from collections import deque
from copy import deepcopy
from uuid import UUID
import re
from time import monotonic_ns
from hashlib import sha256
from wire import ROUTES, require, decode, MAX_NS, LIMIT
from compare import compare
from contracts import A, sha, dump, parse

PIN = "9b7eb5dacefb25948852cb98739e779c6a4ecc05ffc486cec64ff130cb80194f"
STEP = 100_000_000
MAX_STAMP = (1<<31)*10**9-1


def integer(x,limit=MAX_NS):
    require(type(x) is int and 0<=x<=limit,'domain')
    return x


def identity(session,epoch,manifest):
    require(type(session) is str and str(UUID(session))==session and UUID(session).version==4,'session')
    require(type(manifest) is str and re.fullmatch('[0-9a-f]{64}',manifest),'manifest')
    require(manifest==PIN,'fixture/hash')
    return dict(schema='dp13.measurement/1',kind='SYNTHETIC',scene=A,session=session,
                measurement_epoch=integer(epoch),manifest=manifest,profile='B2_GENERIC_2D_V1')


def envelope(pin,side,role,clock,witness,rx,at=None):
    topic,typ,version = ROUTES[side]
    return dict(pin,source=side,topic=topic,type=typ,version=version,role=role,
                clock_ns=clock,witness_mono_ns=witness,received_mono_ns=rx,checked_mono_ns=rx if at is None else at)


def record(sink,data):
    # Mỗi lần gọi ghi một bản ghi độc lập. Short write làm hỏng cả phiên.
    if sink.write(data)!=len(data):
        raise OSError('short write')
    sink.flush()


class Window:
    def __init__(self,session,epoch,manifest,sink,*,ticks=monotonic_ns,pin_factory=identity):
        self.pin = pin_factory(session,epoch,manifest)
        self.sink = sink
        self.journal, self.errors = [], []
        self.waiting, self.queue = {}, deque()
        self.attempted = {s:set() for s in ROUTES}
        self.seen = {s:set() for s in ROUTES}
        self.observed = {s:set() for s in ROUTES}
        self.last, self.clock, self.witness, self.rx = {}, -1,-1,-1
        self.anchor, self.results, self.closed = None, {}, False
        self.overflow = self.pair_overflow = 0
        self.checked = -1
        self.ticks, self.tick, self.frontier = ticks, None, 0
        self.event_floor = 0
        self.writes, self.raw_hash = [], sha256()
        self.close_index = None
        self.dropped = 0

    def _advance(self,index,meta=None,now=None):
        # Chỉ cộng khoảng monotonic, không trộn hai gốc thời gian.
        # Mốc callback mới và mốc xả tường minh đều là cận dưới.
        try:
            tick = integer(self.ticks())
            if self.tick is not None:
                require(tick>=self.tick,'rollback')
                self.frontier = integer(self.frontier+tick-self.tick)
            self.tick = tick
            if meta is not None:
                self.event_floor = max(self.event_floor,integer(meta['received_mono_ns']),
                                       integer(meta['checked_mono_ns']))
            if now is not None:
                require(integer(now)>=self.event_floor,'rollback')
                self.event_floor = now
            # now bằng mốc nhận hợp lệ, nhưng không xóa thời gian đã trôi.
            self.frontier = max(self.frontier,self.event_floor)
            return self.frontier
        except Exception:
            # Thiếu đồng hồ hoặc sai miền làm hỏng phiên vĩnh viễn.
            self.errors.append([index,'writer/time'])
            return None

    def receive(self,meta,raw,drain=True):
        # Giới hạn journal gốc. Phần vượt trần chỉ có số đếm và chỉ số.
        if len(self.journal)>=256:
            self.overflow += 1
            if not self.dropped:
                self.errors.append([len(self.journal),'callback/overflow'])
            self.dropped += 1
            return
        j = dict(index=len(self.journal),meta=deepcopy(meta),persisted=False,outcome='rejected')
        self.journal.append(j)
        self._advance(j['index'],meta)
        try:
            require(type(raw) is bytes,'raw')
            j.update(size=len(raw),sha256=sha(raw))
            require(len(raw)<=LIMIT,'size')
            j['raw'] = raw
            if self.closed or len(self.queue)>=64:
                # Giữ dấu mẫu đọc được ngay cả khi không được vào hàng ghi.
                try:
                    self._observe(j)
                except (ValueError,KeyError,TypeError,OverflowError) as e:
                    self.errors.append([j['index'],str(e)])
            if self.closed:
                self.errors.append([j['index'],'late callback'])
                raise RuntimeError('closed')
            if len(self.queue)>=64:
                self.overflow += 1
                raise ValueError('writer/overflow')
            self.queue.append(j)
        except ValueError as e:
            self.errors.append([j['index'],str(e)])
        if drain:
            self.drain()

    def drain(self,now=None):
        if self.queue and now is not None:
            self._advance(self.queue[0]['index'],now=now)
        while self.queue:
            self._write_one()

    def _write_one(self):
        j = self.queue.popleft()
        try:
            row = {k:j[k] for k in ('index','meta','size','sha256')}
            data = dump(dict(row,raw=j['raw'].hex(),persisted=None))+b'\n'
            record(self.sink,data)
            self.raw_hash.update(data)
            j['persisted'] = True
            at = self._advance(j['index'])
            self.writes.append([len(self.journal),at])
            require(at is not None,'unverified')
            require(0<=at-integer(j['meta']['received_mono_ns'])<200_000_000,'slow')
        except (OSError,TypeError,ValueError,KeyError) as e:
            self.errors.append([j['index'],'writer/'+str(e)])
        try:
            self.process(j)
        except (ValueError,KeyError,TypeError,OverflowError) as e:
            self.errors.append([j['index'],str(e)])

    def _observe(self,j):
        m = j['meta']
        require(type(m) is dict,'metadata')
        side,role = m['source'],m['role']
        require(side in ROUTES and role in ('anchor','sample'),'source/role')
        c,w,t,at = (integer(m[k]) for k in ('clock_ns','witness_mono_ns','received_mono_ns','checked_mono_ns'))
        require(dump(m)==dump(envelope(self.pin,side,role,c,w,t,at)),'identity')
        scan = j['decoded'] = decode(side,j['raw'])
        stamp = scan['stamp']
        if role=='sample':
            self.observed[side].add(stamp)
        return side,role,c,w,t,at,scan,stamp

    def process(self,j):
        side,role,c,w,t,at,scan,stamp = self._observe(j)
        require(self.rx<=t and self.checked<=at and self.witness<=w<=at and at-w<200_000_000,'witness')
        require(0<=at-t<=500_000_000,'receive age')
        if self.witness>=0 and w!=self.witness:
            require(w-self.witness<200_000_000 and c>self.clock,'witness gap/stall')
        require(self.clock<=c and (w!=self.witness or c==self.clock),'clock')
        require(0<=c-stamp<=500_000_000,'freshness')
        self.clock,self.witness,self.rx,self.checked = c,w,t,at
        if role=='anchor':
            require(self.anchor is None and 0<stamp<=MAX_STAMP-110*STEP,'anchor')
            require(c-stamp<200_000_000 and at-t<200_000_000,'anchor age')
            require(not self.waiting or next(iter(self.waiting))[-1]==stamp,'anchor mismatch')
        else:
            require(self.anchor is not None,'missing anchor')
            n,rem = divmod(stamp-self.anchor,STEP)
            require(1<=n<=110 and not rem,'cadence')
        require(stamp not in self.attempted[side],'duplicate')
        if side in self.last:
            diff = stamp-self.last[side]
            require(diff>0,'order')
            if diff!=STEP:
                self.errors.append([j['index'],'gap',side,diff])
        self.last[side] = stamp
        self.attempted[side].add(stamp)
        key = (self.pin['session'],self.pin['measurement_epoch'],stamp)
        if key not in self.waiting:
            if len(self.waiting)>=64:
                self.pair_overflow+=1
                raise ValueError('pair/overflow')
            self.waiting[key]=j
            self.seen[side].add(stamp)
            j['outcome']='waiting'
            return
        mate = self.waiting[key]
        require(at-mate['meta']['received_mono_ns'] < (200_000_000 if role=='anchor' else 500_000_001),'pair age')
        require(mate['meta']['role']==role,'role')
        g,r = (scan,mate['decoded']) if side=='G' else (mate['decoded'],scan)
        comparison = compare(g,r,anchor=role=="anchor")
        self.waiting.pop(key)
        self.seen[side].add(stamp)
        j['outcome']=mate['outcome']='paired'
        if not comparison['preserved'] or not comparison['profile']:
            self.errors.append([j['index'],'mapping/profile'])
        if role=='anchor':
            self.anchor = stamp
            j['anchor_check'] = {k:v for k,v in comparison.items() if k!='rays'}
        else:
            self.results[n] = comparison

    def finish(self,now=None):
        if not self.closed:
            self.drain(now)
            self.close_index = len(self.journal)
            self.closed = True
        expected = set() if self.anchor is None else {self.anchor+i*STEP for i in range(1,111)}
        missing = {s:sorted(expected-self.observed[s]) for s in ROUTES}
        not_admitted = {s:sorted((expected & self.observed[s])-self.seen[s]) for s in ROUTES}
        ok = (not self.errors and self.anchor is not None and not self.waiting
              and len(self.results)==110 and len(self.journal)==222 and not any(missing.values()))
        return dict(self.pin,classification='DIAGNOSTIC_ONLY',complete=False,common_loss_excluded=False,
                    independent_schedule=None,anchor=self.anchor,window_consistent=ok,missing=missing,
                    not_admitted=not_admitted,angular_authority=None,canonical_v3_verified=False,
                    observed_common_gap=sorted(set(missing['G']) & set(missing['R'])),
                    incident_indices=sorted({e[0] for e in self.errors}),errors=list(self.errors),overflow=self.overflow,pair_overflow=self.pair_overflow,unpaired=sorted(self.waiting),
                    outcomes=[j['outcome'] for j in self.journal],journal_dropped=self.dropped,
                    callbacks=len(self.journal)+self.dropped,persisted=sum(j['persisted'] for j in self.journal),
                    warmup=sum(n<=10 for n in self.results),main=sum(n>10 for n in self.results),
                    ray_checks=sum(len(r['rays']) for r in self.results.values()))

    def trace(self):
        """Ảnh chụp sau sự kiện cuối. Chỉ phục vụ lỗi chậm và callback sau đóng."""
        require(self.closed,'open')
        late = [dict(index=j['index'],meta=j['meta'],raw=j.get('raw',b'').hex(),
                     sha256=j.get('sha256')) for j in self.journal[self.close_index:]]
        return dump(dict(raw_sha256=self.raw_hash.hexdigest(),writes=self.writes,
                         close_index=self.close_index,late=late,report=self.finish()))


def _rows(lines,window,stream=None):
    """Đọc lại nhật ký, kiểm chiều dài và SHA trước khi giao decoder."""
    for i,line in enumerate(lines):
        if i>=256:
            window.errors.append([i,'replay/overflow'])
            break
        try:
            require(type(line) is bytes and len(line)<=2*LIMIT+4096,'line')
            if stream is not None:
                stream.update(line)
            row=parse(line)
            require(set(row)=={'index','raw','meta','persisted','size','sha256'} and
                    row['persisted'] is None and integer(row['index'])==i,'receipt')
            raw=bytes.fromhex(row['raw'])
            require(integer(row['size'],LIMIT)==len(raw) and row['sha256']==sha(raw),'raw/hash')
        except (ValueError,KeyError,TypeError,RecursionError,OverflowError) as e:
            window.errors.append([i,'replay/'+str(e)])
            continue
        yield row['meta'],raw


def replay(lines,window):
    """Chỉ đối chiếu raw. Không xác nhận phiên gốc khi thiếu dấu vết đóng."""
    for meta,raw in _rows(lines,window):
        window.receive(meta,raw)
    consistent = window.finish()['window_consistent']
    window.errors.append([len(window.journal),'replay/raw only'])
    return dict(window.finish(),raw_content_consistent=consistent,original_verified=False)


def reconstruct(lines,window,trace,expected_sha):
    """Chỉ tái dựng 222 bản ghi liên tục, kể cả chậm và callback muộn.
    Cần hash ảnh cuối từ bằng chứng đóng băng độc lập với luồng raw.
    """
    try:
        require(not window.closed and not window.journal and not window.errors,'window')
        require(type(trace) is bytes and sha(trace)==expected_sha,'trace/hash')
        info=parse(trace)
        require(integer(info['close_index'])==222 and type(info['writes']) is list
                and len(info['writes'])==222 and type(info['late']) is list
                and len(info['late'])<=34,'closure')
        stream=sha256()
        rows=list(_rows(lines,window,stream))
        require(stream.hexdigest()==info['raw_sha256'],'stream/hash')
        require(not window.errors and len(rows)==222,'raw')
        # Dùng chính mốc sau flush đã lưu, không cộng thời gian chạy lại.
        window.ticks=lambda:0
        for count,at in info['writes']:
            require(len(window.journal)<=integer(count,222),'order')
            while len(window.journal)<count:
                window.receive(*rows[len(window.journal)],drain=False)
            require(bool(window.queue) and integer(at)>=window.frontier,'time')
            window._advance(window.queue[0]['index'],now=at)
            window._write_one()
        window.finish()
        for j in info['late']:
            try:
                window.receive(j['meta'],bytes.fromhex(j['raw']))
            except RuntimeError as e:
                require(str(e)=='closed','late')
        require(all(e[1] in ('writer/slow','late callback') for e in window.errors),'scope')
        require(window.trace()==trace,'trace/mismatch')
    except (ValueError,TypeError,KeyError,OverflowError,RecursionError) as e:
        reason='replay/'+str(e)
        window.errors.append([len(window.journal),reason])
        return dict(window.finish(),original_verified=False,replay_error=reason)
    return dict(window.finish(),original_verified=True)
