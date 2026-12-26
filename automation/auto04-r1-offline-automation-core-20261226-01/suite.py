"""Đối chứng cục bộ, tách mẫu tổng hợp khỏi đầu vào lịch sử."""
import os
import fcntl
import time
import signal
from copy import deepcopy
import core
import sandbox
from evidence import Index, ROOT, CSV_PIN, parse, read, dump, sha, historical_pin


def denied(p):
    try:
        fd = os.open(p,os.O_WRONLY|os.O_NOFOLLOW)
    except PermissionError:
        return True
    os.close(fd)
    return False


def execute(folder,manifest,rev,external):
    scope, tasks, fixture = [parse(read(ROOT/s)) for s in
                             ('policy.json','tasks.json','fixtures/synthetic.json')]
    signal.signal(signal.SIGTERM,core.cancel)
    signal.signal(signal.SIGINT,core.cancel)
    meter = core.Meter(scope)
    tests, sample, exits = {}, {}, {}
    def trial(name='main',w=rev,m=meter,t=tasks,e=external,interrupt=False):
        return core.run(folder/name,scope,e,t,fixture,m,rev,w,interrupt)
    def check(name,ok):
        tests[name] = ok is True
    first = trial()
    if first['error']:
        return dict(ok=False,first=first,controls=tests,samples=sample,exits=exits,
                    bytes=meter.total,log=meter.log)
    resumed = trial(w=first['head'])
    check('restart',first['error'] is None and len(first['results'])==12
          and resumed==dict(first,dispatched=[]))
    check('rollback',trial()['error']=='WITNESS')
    sample['resume'] = {k:v for k,v in resumed.items() if k!='results'}
    now = time.monotonic()
    check('auth_valid',core.allowed(scope,external,now))
    check('missing',not core.allowed(scope,None,now))
    check('self',not core.allowed(fixture['packet'],fixture['packet'],now))
    check('expired',not core.allowed(scope,external,scope['expires']))
    for test,k,v in [('lane','lane','OTHER'),('digest','sha256','0'*64),('id','job','x'),
                     ('request','request','x'),('unknown','extra',1),('revoked','revoked',True),
                     ('role','role',scope['reviewer']),('path','path','../audit'),('version','version','x'),
                     ('budget','cumulative',1<<35),('action','action','execute')]:
        check(test,not core.allowed(dict(scope,**{k:v}),external,now)
              and not core.allowed(scope,dict(external,**{k:v}),now))
    denied_run = trial('bad',e=dict(external,lane='OTHER'))
    check('precondition',denied_run['error']=='BLOCKED_AUTHORITY' and not denied_run['dispatched'])
    check('scope',trial('bad',t=[dict(tasks[0],path='../audit')]+tasks[1:])['error']=='SCOPE'
          and trial('../audit')['error']=='PATH')
    check('duplicate_task',trial('bad',t=tasks+[tasks[0]])['error']=='SCOPE')
    try:
        core.evaluate('UNTRUSTED',fixture)
    except ValueError as exc:
        check('unknown_evidence',str(exc)=='UNKNOWN_EVIDENCE')
    check('halted',not core.eligible(tasks[1],{tasks[0]['id']:{'verification':'STOPPED'}}))
    def small(p,raw):
        meter.charge(len(raw))
        with p.open('xb') as f:
            f.write(raw)
    # Mẫu lỗi riêng, giữ nguyên journal chính.
    def damaged(name,mutate):
        for i in (0,1):
            obj = parse(read(folder/'main'/str(i)))
            if i:
                mutate(obj)
            small(folder/name/str(i),dump(obj))
        return trial(name,w=sha(read(folder/'main/1')))
    check('tamper',damaged('bad',lambda r:r['body'].update(official=1))['error']=='WITNESS')
    check('stale',damaged('stale',lambda r:r.update(revision='0'*64))['error']=='CHAIN')
    small(folder/'partial/write.pending',b'{')
    check('partial_record',trial('partial')['error']=='RECONCILE_ONLY')
    def child(label,fn):
        pid=os.fork()
        if pid==0:
            signal.alarm(4)
            try:
                os._exit(fn())
            except BaseException:
                os._exit(99)
        exits[label]=os.waitstatus_to_exitcode(os.waitpid(pid,0)[1])
        return exits[label]
    interrupted=child('interruption',lambda: (trial('broken',interrupt=True),99)[1])
    meter.charge((folder/'broken/0').stat().st_size)
    uncertain=trial('broken')
    sample['interruption']=uncertain
    check('interruption',interrupted==73 and uncertain['error']=='RECONCILE_ONLY'
          and not uncertain['dispatched'] and len(list((folder/'broken').iterdir()))==1)
    fd=os.open(folder/'race',os.O_DIRECTORY)
    fcntl.flock(fd,fcntl.LOCK_EX)
    check('concurrent',child('race',lambda: 0 if trial('race')['error']=='BUSY' else 1)==0
          and not list((folder/'race').iterdir()))
    os.close(fd)
    def limit(key,n):
        args=dict(limits=scope,now=1,end=3,free=scope['reserve']+scope['peak']+1,
                  peak=0,total=0,log=0)
        args[key]=n
        return core.boundary(**args)
    for k,name in [('peak','peak'),('total','cumulative'),('log','log'),('free','reserve')]:
        v=scope[name]
        got=[limit(k,v+i) for i in (-1,0,1)]
        sample[name]=got
        check(name,got==(['RESERVE',None,None] if k=='free' else [None,None,name.upper()]))
    check('deadline',[limit('now',i) for i in (2,3,4)]==[None,'TIMEOUT','TIMEOUT'])
    late=core.Meter(scope)
    late.end=now-1
    timeout=trial('timeout',m=late)
    check('timeout',timeout['error']=='TIMEOUT' and not timeout['dispatched'])
    # Dừng sau intent bằng giới hạn nhỏ riêng cho mẫu, vẫn dùng đúng policy của job.
    class StopAfterIntent(core.Meter):
        def charge(self,n=0,log=0):
            if self.total:
                self.end=now-1
            return super().charge(n,log)
    stop_meter=StopAfterIntent(scope)
    stop=trial('stop',m=stop_meter)
    meter.charge(stop_meter.total)
    check('stop',stop['error']=='TIMEOUT' and not stop['dispatched'] and trial('stop')['error']=='RECONCILE_ONLY')
    sample['stop']=stop
    # Hủy trong tiến trình mẫu riêng, không gửi tín hiệu cho tiến trình khác.
    def cancelled():
        core.cancel()
        cancelled=trial('cancel',m=core.Meter(scope))
        return 0 if cancelled['error']=='CANCEL' and not cancelled['dispatched'] and trial('timeout',m=late)['error']=='TIMEOUT' else 1
    check('cancel',child('cancel',cancelled)==0)
    check('cleanup',all(r['cleanup'] for r in (stop,uncertain,timeout,first,denied_run)))
    check('report_failure',all(r['error'] and r['next']=='STOP' and r['official']=='0/29'
          and r['verification']=='INCOMPLETE' for r in (uncertain,denied_run,stop,timeout)))
    key=str(Index().paths[35])
    obj={'pins':{key:CSV_PIN}}
    check('missing_pin',not historical_pin({key:CSV_PIN},key,CSV_PIN))
    check('malformed_pin',all(not historical_pin({'pins':{key:v}},key,CSV_PIN) for v in (None,CSV_PIN[:-1],'0'*64)))
    try:
        parse(b'{"pins":{"x":1,"x":1}}')
    except ValueError:
        check('duplicate_pin',True)
    check('conflict_pin',not historical_pin({'pins':{key:CSV_PIN,'W1.csv':CSV_PIN}},key,CSV_PIN)
          and not historical_pin({**obj,key:CSV_PIN},key,CSV_PIN))
    # Cố ý từ chối mọi tệp timing trong đối chứng V08.
    class ReceiptOnly(Index):
        def raw(self,i):
            if i>=32:
                raise ValueError('CSV')
            return super().raw(i)
    check('csv_independent',all(ReceiptOnly().shared()[0].values()))
    class Drift(ReceiptOnly):
        def j(self,i):
            data=super().j(i)
            return dict(data,packet_sha256='0'*64,consumed_ns=1) if i==31 else data
    wrong=Drift().shared()[0]
    check('consumed_binding',not wrong['packet'] and not wrong['consumed'])
    check('hook_positive',core.fault('hook',['hook','STOP'],'external_pause_rejected')==['EXPECTED_FAULT',True])
    b=deepcopy(fixture['positive'])
    b['commit'][0]['cutoff']=123
    check('cutoff',core.join(b)==['INVALID_CUTOFF'])
    tests_join={}
    for ledger in ['final','backend','commit']:
        for k in fixture['positive'][ledger][-1]:
            if k in ('at','cutoff'):
                continue
            b=deepcopy(fixture['positive'])
            b[ledger][-1][k]=None
            try:
                tests_join[ledger+'.'+k]=core.join(b)[0]!='JOINED'
            except (ValueError,TypeError):
                tests_join[ledger+'.'+k]=True
    check('ledger_fields',all(tests_join.values()))
    sample['join']=tests_join
    check('gate_origin',all(core.review('a','b',rev,rev,k)=='DENY_ORIGIN' for k in ('model','fixture')))
    check('old_approval',core.review('a','b',rev,rev,'old_approval')=='DENY_ORIGIN')
    check('audit_identity',core.review('a','a',rev,rev,'local-check')=='DENY_ROLE')
    held=[ROOT/r for r in ['candidate/core.py','policy.json','criteria/expected.json','inputs.json',
                           'verify.py','audit/boundary','fixtures/synthetic.json','tasks.json']]+[manifest]
    sample['protected']={str(p.relative_to(ROOT)):denied(p) for p in held}
    check('immutable',all(sample['protected'].values()))
    sample['link_errno']=no_links(folder)
    check('links',sample['link_errno']==[18,13] and not list((folder/'race').iterdir())
          and (folder/'main/0').stat().st_nlink==1)
    def sandboxed():
        sandbox.readonly()
        return 0 if denied(folder/'main/0') else 1
    check('immutable',tests['immutable'] and child('readonly',sandboxed)==0)
    meter.charge(log=len(dump([first,sample,tests])))
    return dict(ok=first['error'] is None and all(tests.values()),first=first,controls=tests,
                samples=sample,exits=exits,bytes=meter.total,log=meter.log)


def no_links(folder):
    source=folder/'main/0'
    if source.stat().st_dev!=(folder/'race').stat().st_dev:
        return []
    errors=[]
    for op in (os.link,os.symlink):
        try:
            op(folder/'main/0',folder/'race/link')
            return []
        except OSError as exc:
            errors.append(exc.errno)
    return errors
