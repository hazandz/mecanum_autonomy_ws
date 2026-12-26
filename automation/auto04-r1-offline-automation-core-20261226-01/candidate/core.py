"""Điều phối chẩn đoán thuần offline, không có bộ phát lệnh."""
import os
import time
import fcntl
import signal
import sandbox
import uuid
from evidence import ROOT, MAPPING, Index, sha, dump, parse, read

POLICY = '38fc59b6d8d158d0603957927b24b20cb719c200f0c5338498473dd662b9f6eb'
LIST = '43fb6a14dff4403c0cbef81308232af008931e8828de711c718930c5e9256ad0'
FIXTURE = 'e2c4d5c718288a6cab5371c9f7f8239106c76f6169cf86fc0e820e4000cfeb82'
CANCEL = False


def cancel(*_):
    global CANCEL
    CANCEL = True


def allowed(scope, external, now):
    if type(scope) != dict or type(external) != dict or sha(dump(scope)) != POLICY:
        return False
    keys = ('job','request','sha256','lane','state')
    return (external == {k: scope[k] for k in keys} and scope['state']=='running'
            and scope['revoked'] is False and scope['role'] != scope['reviewer']
            and 0 < now < scope['expires'] and scope['action']=='diagnose'
            and scope['lane']=='B23' and scope['path']=='state')


def review(writer, reader, before, after, origin):
    if writer == reader:
        return 'DENY_ROLE'
    if before != after:
        return 'DENY_HASH'
    return 'REVIEW_ONLY' if origin == 'local-check' else 'DENY_ORIGIN'


def reconcile(consumed, pending):
    if consumed or (pending.get('intent') and pending.get('outcome') is None):
        return 'RECONCILE_ONLY'
    return 'NO_ACTION'


def fault(trigger, events, failure):
    observed = trigger in events and ('STOP' not in events or events.index(trigger)<events.index('STOP'))
    ok = observed and failure == 'external_pause_rejected'
    return ['EXPECTED_FAULT' if ok else 'INCOMPLETE',ok]


def join(books):
    for name in ('issue','final','backend','commit'):
        if not books.get(name):
            return ['MISSING',name,False]
    issue, = books['issue']
    back, = books['backend']
    commit, = books['commit']
    pubs = books['final']
    def same(a,b,keys):
        return all(dump(a[k]) == dump(b[k]) for k in keys.split())
    base = 'run session lifecycle step issue publisher uuid'
    key = base+' seq receipt'
    if (str(uuid.UUID(issue['uuid'])) != issue['uuid'] or
        any(type(issue[k]) != int or issue[k]<1 for k in ('step','issue','at')) or
        not all(type(issue[k])==str and issue[k] for k in ('run','session','publisher')) or
        len(issue['lifecycle']) != 3 or not all(type(i)==int and i>=0 for i in issue['lifecycle'])):
        return ['INVALID']
    last, start, seen = 0, issue['at'], set()
    for p in pubs:
        if not same(issue,p,base):
            return ['UNMATCHED','issue','final',p['seq'],issue['uuid'],p['uuid']]
        if (type(p['seq'])!=int or type(p['at'])!=int or p['seq']<=last or p['at']<=start
                or type(p['receipt'])!=str or not p['receipt'] or p['receipt'] in seen):
            return ['INVALID']
        last,start = p['seq'],p['at']
        seen.add(p['receipt'])
    selected = pubs[-1]
    if not same(selected,back,key):
        return ['UNMATCHED','final','backend',selected['seq'],selected['uuid'],back['uuid']]
    if not same(back,commit,key+' iteration'):
        return ['UNMATCHED','backend','commit',back['seq'],back['uuid'],commit['uuid']]
    order = [start,back['at'],commit['cutoff'],commit['at']]
    if (any(type(t)!=int for t in order+[back['iteration']]) or order!=sorted(set(order))
            or back['iteration']<1):
        return ['INVALID_CUTOFF']
    return ['JOINED',len(books['commit']),last,back['iteration']]


def evaluate(kind, data):
    idx = Index()
    checks, meta = {}, {}
    category = 'SYNTHETIC'
    if kind in ('mock','exception','rebound'):
        value, checks, meta = {'mock':idx.mock,'exception':idx.exception,'rebound':idx.rebound}[kind]()
        category = dict(mock='HISTORICAL_MOCK',exception='HISTORICAL_SYNTHETIC',rebound='HISTORICAL_DIAGNOSTIC')[kind]
    elif kind in ('missing','mismatch','matched'):
        value = join(data[dict(missing='missing',mismatch='negative',matched='positive')[kind]])
    elif kind == 'fault':
        f = data['fault']
        trigger = idx.j(5)['cases'][f['case']]['trigger']
        value = fault(trigger,f['events'],f['failure'])
        meta['trigger'] = trigger
    elif kind == 'reconcile':
        shared, meta, _, _ = idx.shared()
        meta['shared'] = shared
        category = 'HISTORICAL_RECEIPT_AND_SYNTHETIC'
        value = [reconcile(all(shared.values()),{}), reconcile(False,data['unknown'])]
    elif kind == 'packet':
        ok = allowed(data['packet'],None,time.monotonic())
        value = ['LOCAL' if ok else 'BLOCKED_AUTHORITY',False]
    elif kind == 'repeat':
        shadow, results, deltas = {}, [], []
        for book in [data['positive']]*2:
            key = sha(dump(book['issue']))
            result = join(book)
            results.append(result)
            deltas.append(int(key not in shadow and result[0]=='JOINED'))
            shadow.setdefault(key,result)
        value = [results[0][0],results[0]==results[1],deltas,len(shadow)]
        meta.update(shadow=shadow,reads=results)
    elif kind == 'freeze':
        r = data['review']
        old = sha(dump(r['original']))
        value = [review(r['writer'],r['writer'],old,old,'local-check'),
                 review(r['writer'],r['reader'],old,sha(dump(r['changed'])),'local-check'),
                 sha(dump(r['original'])) == old]
    elif kind == 'disk':
        category = 'STATIC_POLICY'
        reserve = idx.j(8)['reserve_gib'] << 30
        if b"fs['free'] >= 8*GIB+sum(values)" not in idx.raw(14) or reserve!=8<<30:
            raise ValueError('POLICY')
        fs = os.statvfs(ROOT)
        threshold = reserve + (64<<20)
        meta.update(free=fs.f_bavail*fs.f_frsize,peak=64<<20,reserve=reserve)
        value = ['BLOCK' if meta['free']<threshold else 'HEADROOM_ONLY',threshold]
    else:
        raise ValueError('UNKNOWN_EVIDENCE')
    verified = all(v is True for v in [*checks.values(),*meta.get('shared',{}).values()])
    return dict(kind=category,outcome=value if verified else ['INCOMPLETE'],checks=checks,detail=meta,
                verification='VERIFIED' if verified else 'INCOMPLETE',refs=idx.refs,
                audit='PENDING',official=0,acceptance=None)


def boundary(limits, now, end, free, peak, total, log, cancelled=False):
    if cancelled:
        return 'CANCEL'
    if now >= end:
        return 'TIMEOUT'
    if any(type(n)!=int or n<0 for n in (free,peak,total,log)):
        return 'READING'
    for k, v in [('peak',peak),('cumulative',total),('log',log)]:
        if v>limits[k]:
            return k.upper()
    if free < limits['reserve']+peak:
        return 'RESERVE'
    return None


class Meter:
    def __init__(self, scope):
        self.scope = scope
        self.end = min(time.monotonic()+scope['seconds'],scope['expires'])
        self.peak = self.total = self.log = 0
        self.error = None

    def charge(self, n=0, log=0):
        fs = os.statvfs(ROOT)
        reason = boundary(self.scope,time.monotonic(),self.end,fs.f_frsize*fs.f_bavail,
                          self.peak+n,self.total+n,self.log+log,CANCEL)
        if fs.f_favail<2048 or fs.f_flag & os.ST_RDONLY:
            reason = reason or 'FILESYSTEM'
        self.error = self.error or reason
        if self.error:
            raise ValueError(self.error)
        self.peak += n
        self.total += n
        self.log += log


class Journal:
    def __init__(self,path,meter,revision):
        self.path, self.meter, self.revision = path,meter,revision
        self.head = revision
        self.n = 0

    def row(self, task, phase, body):
        tid = sha(dump([self.revision,MAPPING,task]))
        return dict(seq=self.n,previous=self.head,task=task['id'],intent=tid,
                    phase=phase,body=body,revision=self.revision,inputs=MAPPING)

    def append(self, task, phase, body):
        raw = dump(self.row(task,phase,body))
        self.meter.charge(len(raw))
        temp = self.path/'write.pending'
        dest = self.path/str(self.n)
        if dest.exists() or dest.is_symlink():
            raise ValueError('DUPLICATE')
        with temp.open('xb') as f:
            f.write(raw)
            f.flush()
            os.fsync(f.fileno())
        temp.rename(dest)
        os.fsync(self.fd)
        if read(dest)!=raw:
            raise ValueError('CHECKPOINT')
        self.n += 1
        self.head = sha(raw)

    def load(self, tasks, witness):
        files = {p.name for p in self.path.iterdir()}
        if 'write.pending' in files:
            raise ValueError('RECONCILE_ONLY')
        if files != {str(i) for i in range(len(files))} or len(files)>2*len(tasks):
            raise ValueError('CHAIN')
        results = {}
        for i in range(len(files)):
            raw = read(self.path/str(i))
            task = tasks[i//2]
            body = parse(raw)['body'] if i%2 else None
            expected = self.row(task,'RESULT' if i%2 else 'INTENT',body)
            if dump(expected)!=raw:
                raise ValueError('CHAIN')
            self.head = sha(raw)
            self.n += 1
            if i%2:
                results[task['id']] = body
        if len(files)%2:
            raise ValueError('RECONCILE_ONLY')
        if self.head != witness:
            raise ValueError('WITNESS')
        return results


def calculate(kind,fixture):
    # Kênh duy nhất trả kết quả, con không giữ quyền ghi hệ thống tệp.
    rd,wr = os.pipe()
    pid = os.fork()
    if not pid:
        os.close(rd)
        signal.alarm(3)
        try:
            sandbox.readonly()
            msg = dump(evaluate(kind,fixture))
            if len(msg)>32768:
                os._exit(69)
            while msg:
                msg = msg[os.write(wr,msg):]
            os._exit(0)
        except Exception as e:
            os.write(wr,dump(dict(error=type(e).__name__+':'+str(e)[:100])))
            os._exit(67)
    os.close(wr)
    with os.fdopen(rd,'rb') as pipe:
        raw = pipe.read(32769)
    status = os.waitstatus_to_exitcode(os.waitpid(pid,0)[1])
    if status:
        raise ValueError(str(status)+' '+raw.decode()[:125])
    row = parse(raw)
    row['exit'] = status
    return row


def run(path,scope,external,tasks,fixture,meter,revision,witness,interrupt=False):
    results = {}
    first = None
    j = Journal(path,meter,revision)
    dispatched = []
    fd = None
    clean = False
    try:
        if not allowed(scope,external,time.monotonic()):
            raise ValueError('BLOCKED_AUTHORITY')
        if sha(dump(tasks))!=LIST or sha(dump(fixture))!=FIXTURE:
            raise ValueError('SCOPE')
        if path.resolve()!=path or path.parent.parent != ROOT/scope['path'] or path.name not in ('main','broken','cancel','partial','bad','stale','race','timeout','halt','stop') or not path.is_dir():
            raise ValueError('PATH')
        fd = j.fd = os.open(path,os.O_DIRECTORY|os.O_NOFOLLOW)
        fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        meter.charge()
        results = j.load(tasks,witness)
        for result in results.values():
            for key,h in result['refs'].items():
                if sha(read(ROOT/key)) != h:
                    raise ValueError('STALE_INPUT')
        for task in tasks:
            key = task['id']
            if key in results:
                if results[key]['verification']!='VERIFIED':
                    raise ValueError('STOPPED')
                continue
            if not eligible(task,results):
                raise ValueError('PREREQUISITE')
            if not allowed(scope,external,time.monotonic()):
                raise ValueError('BLOCKED_AUTHORITY')
            j.append(task,'INTENT',None)
            if interrupt:
                os._exit(73)
            meter.charge()
            dispatched.append(key)
            row = calculate(task['kind'],fixture)
            gate = review(scope['role'],scope['reviewer'],revision,
                          sandbox.check(ROOT/'history'/(path.parent.name+'.json'),revision),'local-check')
            row['gate'] = gate
            if gate!='REVIEW_ONLY' or row['verification']!='VERIFIED':
                raise ValueError('INCOMPLETE')
            j.append(task,'RESULT',row)
            results[key] = row
    except BlockingIOError:
        first = 'BUSY'
    except Exception as exc:
        first = str(exc)[:100] or type(exc).__name__
    finally:
        try:
            if fd is not None:
                os.close(fd)
            clean = True
        except OSError:
            first = first or 'CLEANUP'
    return dict(error=first,verification='INCOMPLETE' if first else 'VERIFIED',
                results=results,head=j.head,dispatched=dispatched,cleanup=clean,official='0/29',
                next='STOP' if first else 'REVIEW_ONLY',audit='PENDING',acceptance=None)


def eligible(task,results):
    return (task['action']=='diagnose' and task['id'] not in results and
            all(results.get(k,{}).get('verification')=='VERIFIED' for k in task['after']))
