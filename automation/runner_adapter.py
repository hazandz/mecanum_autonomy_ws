"""Fixture protocol only. Production prepare_packet/launch_packet stay unreachable."""
import time
from uuid import uuid5, NAMESPACE_URL
from evidence_index import BINDING
from pathlib import Path
from policy import (SHA, TREE, LABEL, CAMPAIGN, CAM_HASH, safe, sha, REPO, parse,
                    require, digest, canonical)


def campaign():
    require(sha(safe(CAMPAIGN,(REPO,))) == CAM_HASH, 'acceptance changed')
    c = parse(CAMPAIGN.read_bytes())
    require(c['phase_order']==['offline','smoke','fault_task','soak'] and
            len(c['cases'])==29 and list(c['cases'])[::28]==['R01a','R08'], 'phase order')
    return c


def uid(*parts):
    return str(uuid5(NAMESPACE_URL, LABEL+':'.join(map(str,parts))))


def soak(run, spec):
    episodes = []
    for seed,count in zip(spec['episode_seeds'],spec['steps_per_episode'],strict=True):
        episode = uid(run, seed)
        rows = []
        for slot in range(count):
            transition = uid(episode, slot)
            rows.append(dict(run=run, episode=episode, slot=slot, issued=transition,
                             published=transition, applied=transition, committed=transition))
        episodes.append(dict(seed=seed, reset=episode, backend_confirmed=True, steps=rows))
    windows = {axis:dict(run=run, samples=11, duration_ns=100000000, verified=True)
               for axis in ('forward','reverse','lateral','rotation','diagonal','mixed')}
    return dict(spec=parse(canonical(spec)), episodes=episodes, motion=windows, continuous=True)


def fixture(task, case, issued, c):
    run = uid(task,case)
    row = dict(label=LABEL, sha=SHA, tree=TREE, binding=BINDING, campaign=CAM_HASH,
               run=run, case=case, issued=issued, capacity=1, trigger=c['cases'][case]['trigger'],
               phase={'R01a':'smoke','R08':'soak'}.get(case,'fault_task'))
    if case=='R08':
        row['soak'] = soak(run,c['soak'])
    row['packet_hash'] = digest(row)
    row['terminal'] = dict(run=run, packet=row['packet_hash'], cleanup=True,
                           trigger_observed=True, complete=True, timeout=False)
    return row


class MockRunner:
    def __init__(self, task, binding, junit, offline, disk, simulated_approvals=()):
        require(binding==BINDING and type(junit) is dict and junit and
                all(type(n) is int and n>0 for n in junit.values()) and
                offline is True and disk is True, 'mock preflight')
        self.task = task
        self.c = campaign()
        self.contract = digest(self.c)
        self.order = list(self.c['cases'])
        self.done = []
        self.consumed = set()
        self.active = None
        self.approvals = set(simulated_approvals)

    def consume(self, row):
        require(self.active is None and len(self.done)<29, 'busy or complete')
        require(digest(self.c)==self.contract and self.order==list(self.c['cases']), 'contract drift')
        case = self.order[len(self.done)]
        require(case not in ('R07b','R09b') or case in self.approvals, 'pending specific authorization')
        require(row['run'] not in self.consumed and row['case']==case, 'duplicate or wrong case')
        require(type(row['issued']) is int and 0<=time.time()-row['issued']<120, 'stale')
        expected = fixture(self.task,case,row['issued'],self.c)
        require(canonical({k:v for k,v in row.items() if k!='terminal'}) ==
                canonical({k:v for k,v in expected.items() if k!='terminal'}), 'fixture drift')
        self.active = expected
        self.consumed.add(row['run'])

    def reconcile(self, row):
        require(self.active is not None and canonical(row)==canonical(self.active),
                'terminal/cleanup/trigger missing')
        self.done.append(digest(row))
        self.active = None

    def complete(self):
        require(len(self.done)==len(self.consumed)==29 and self.active is None,'incomplete campaign')
        return dict(label=LABEL, synthetic_cases=29, ordered_digests=self.done, runtime_acceptance=None)


def replay_digest(task, issued):
    """Rebuild expected synthetic ledger without replaying consumption or freshness."""
    c = campaign()
    return dict(label=LABEL, synthetic_cases=29, runtime_acceptance=None,
                ordered_digests=[digest(fixture(task,case,issued,c)) for case in c['cases']])


def simulate(task, junit, issued):
    r = MockRunner(task,BINDING,junit,True,True,('R07b','R09b'))
    for case in r.order:
        row = fixture(task,case,issued,r.c)
        r.consume(row)
        r.reconcile(row)
    return r.complete()
