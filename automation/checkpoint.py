"""Write-ahead snapshots. A torn write, pending action or stale tip blocks replay."""
import os
import time
from policy import ROOT, safe, canonical, digest, parse, require, Blocked


def replace(path, value):
    tmp = safe(path.with_suffix('.pending'), new=True)
    safe(path,new=True)
    with tmp.open('xb') as f:
        f.write(canonical(value))
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp,path)
    fd = os.open(path.parent,os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


class Journal:
    def __init__(self, directory):
        self.directory = safe(directory,(ROOT/'state',ROOT/'tmp'))
        self.tip = self.directory/'current.json'

    def read(self):
        files = sorted(self.directory.glob('*.record'))
        require(not list(self.directory.glob('*.pending')), 'interrupted write')
        if not files and not self.tip.exists():
            return None
        last = None
        for i,f in enumerate(files):
            require(f.name==f'{i:06}.record','missing generation')
            row = parse(safe(f).read_bytes())
            require(row['prev']==last and row['hash']==digest([last,row['state']]), 'broken chain')
            last = row['hash']
        require(last and canonical(parse(safe(self.tip).read_bytes()))==canonical(row),'checkpoint missing or rolled back')
        return row['state']

    def save(self,state):
        # Caller holds the directory lock and has reconciled the previous chain.
        count = len(list(self.directory.glob('*.record')))
        old = parse(safe(self.tip).read_bytes())['hash'] if count else None
        record = self.directory/f'{count:06}.record'
        require(not record.exists() and not record.is_symlink(),'duplicate checkpoint')
        value = dict(state=state,prev=old,hash=digest([old,state]))
        replace(record,value)
        replace(self.tip,value)
        require(parse(self.tip.read_bytes())==value,'checkpoint readback')


def reconcile(state, pins, consumed=False, unknown=False):
    require(state and state['pins']==pins,'missing checkpoint or identity drift')
    require(not consumed and not unknown and state['cleanup']=='CLEAR' and
            state['pending'] is None, 'ambiguous operation: no replay')
    require(state['phase'] not in ('FAILED','BLOCKED'), 'manual reconciliation required')


def limits(s, now):
    require(0<=now-s['progress']<5400,'90m without progress')
    require(s['blocker_since'] is None or 0<=now-s['blocker_since']<14400,'4h blocker')
    require(0<=s['recoveries']<=2,'infrastructure retry limit')


def recover_agent(s, proven_safe):
    require(proven_safe is True and s['pending'] is None and s['recoveries']<2,'no safe retry')
    s['recoveries']+=1


# Only Supervisor-classified causes. Unrecognized aliases require review.
CAUSES = {'checkpoint':'persistence','checkpoint-replay':'persistence',
          'evidence':'integrity','hash':'integrity','scope':'authorization',
          'isolation':'authorization','fixture':'mock-contract','adapter':'agent-protocol',
          'budget':'resource-control','audit':'audit-gate'}
SEVERITY = {'BLOCKER','MAJOR','MINOR','IMPROVEMENT','OUT_OF_SCOPE'}


def corrective(s, finding):
    require(finding['severity'] in SEVERITY and finding['severity'] in ('BLOCKER','MAJOR'),
            'not mandatory')
    keys = ('location','contract','reproduction','impact','expected','fix','root','candidate')
    require(all(type(finding.get(k)) is str and finding[k].strip() for k in keys),'unsupported finding')
    cause = CAUSES.get(finding['root'])
    require(cause and finding.get('id') not in ('H1','H2','H3','H4'), 'unapproved cause')
    n = s['counters'].get(cause,0)
    if n>=2:
        s.update(phase='BLOCKED',failure='BLOCKED_CORRECTIVE_LIMIT',next='Workspace')
        raise Blocked(s['failure'])
    s['counters'][cause]=n+1
    s['hypothesis']=dict(finding,stable_id=cause,attempt=n+1,actual='PENDING',stop=2)
    s.update(phase='CORRECTIVE',next='IMPLEMENTATION')


def control(directory, event, payload):
    """Trusted coordinator only. Serialize a cross-snapshot corrective reservation before work."""
    from resource_monitor import exclusive
    from policy import policy
    policy('SUPERVISOR','resume','SUPERVISOR_IMPLEMENTATION')
    j = Journal(directory)
    with exclusive(j.directory):
        s = j.read() or dict(phase='INITIALIZED', counters={}, recoveries=0, pending=None,
                             progress=time.time(), blocker_since=None, hypothesis=None,
                             failure=None,next='REVIEW')
        require(s['phase']!='BLOCKED','BLOCKED_CORRECTIVE_LIMIT')
        if event=='reserve':
            require(s['phase']!='CORRECTIVE','attempt already pending')
            limits(s,time.time())
            try:
                corrective(s,payload)
            except Blocked:
                if s['phase']=='BLOCKED':
                    j.save(s)
                raise
            s['blocker_since']=s['blocker_since'] or time.time()
        elif event=='result':
            require(s['phase']=='CORRECTIVE' and isinstance(payload,str) and payload.strip(),
                    'unbound corrective result')
            s['hypothesis']['actual']=payload
            s.update(phase='FREEZE',next='AUDIT',progress=time.time())
        elif event=='recovery':
            recover_agent(s,payload)
        else:
            raise Blocked('unknown control operation')
        j.save(s)
        return s
