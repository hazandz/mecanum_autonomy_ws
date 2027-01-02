"""Biên bước và dấu vết riêng của một lần Bắt đầu."""
from dataclasses import asdict
import json
import os
from pathlib import Path
import sys
import time

from .basic import exact
from .control import Player
from .data import PERIOD, require
from .permission import consume, LOCAL
from .session import digest, resources, write


def atomic(name, value):
    tmp = Path(name).with_suffix('.new')
    tmp.write_text(json.dumps(value, allow_nan=False))
    os.replace(tmp, name)


class Halt(Exception):
    pass


class Episode:
    def __init__(self, r, scene):
        self.r, self.scene = r, scene
        self.engine = None
        self.last = None
        self.start = time.monotonic()
        self.due = self.start
        self.path = []
        self.log = Path('events.jsonl').open('x', buffering=1)
        self.trace = Path('frames.jsonl').open('x', buffering=1)

    def confirm(self, target, scene):
        from .permission import PYTHON, isolated
        stamp = digest(self.r)
        require(sys.orig_argv==PYTHON+['worker',stamp] and self.scene==scene
                and self.r['target']==target and self.r['scene']==scene.key
                and time.time()<self.r['expires']
                and Path.cwd()==Path(self.r['cwd']), 'Sai quyền chạy')
        isolated(self.r['id'],self.r['host'])
        write(Path('entered.json'),dict(binding=stamp,target=target))

    def record(self, event, **kw):
        print(json.dumps(dict(event=event, mono=time.monotonic_ns(), **kw),
                         allow_nan=False, default=exact), file=self.log)

    def check_resources(self, stage):
        require(time.time()<self.r['expires'],LOCAL)
        require(time.monotonic()-self.start < 1770, 'Hết thời gian kỹ thuật')
        resources()

    def pace(self):
        acknowledged = None
        while True:
            self.check_resources('pace')
            if self.r.get('target')=='3d':
                require(time.time()-Path('gui.pulse').stat().st_mtime < 2, 'Mất GUI Gazebo')
            control = json.loads(Path('/run/ui/control.json').read_bytes())
            now = time.monotonic()
            mode, speed = control['state'], control['speed']
            require(0 <= now-control['mono'] < 2 and speed in Player.speeds
                    and control['id']==self.r['id'] and mode in ('play','pause','stop','reset'),
                    'Mất nhịp GUI hoặc lệnh sai')
            if mode in ('stop','reset'):
                raise Halt(mode)
            if mode == 'play' and now >= self.due:
                self.due = now + PERIOD/1e9/speed
                return
            if mode == 'pause' and acknowledged != control['seq']:
                acknowledged = control['seq']
                atomic('paused.json',dict(ns=self.last, seq=control['seq']))
            time.sleep(.04 if mode=='pause' else .005)

    def frame(self, f):
        require(len(f.rays)==360 and any(v is not None for v in f.rays)
                and (self.last is None or f.ns==self.last+PERIOD)
                and len(self.path)<1231 and f.epoch==self.r['epoch'], 'Mất scan, epoch hoặc bước')
        self.last = f.ns
        self.path.append(f.pose[:2])
        print(json.dumps(asdict(f),allow_nan=False,default=exact),file=self.trace)

    def terminal(self, f, **details):
        require(self.last is not None and 0 <= f.ns-self.last <= PERIOD
                and f.epoch == self.r['epoch'] and not f.observation, 'Sai mốc cuối')
        self.record('terminal', frame=asdict(f), **details)
        atomic('terminal.json', dict(frame=json.loads(json.dumps(asdict(f),default=exact)),
                                     **details))

    def basic(self):
        from .backend import basic
        f, advance = basic(self.scene,self)
        self.frame(f)
        while True:
            self.pace()
            f, done = advance()
            if f.hit:
                self.terminal(f, reason='collision', logical_tick=self.engine.state.tick,
                              contact_s=self.engine.state.contact[0])
                return dict(reason='collision', ns=f.ns, hit=True, distance=f.distance)
            self.frame(f)
            if done:
                return dict(reason=f.state,ns=f.ns,hit=f.hit,distance=f.distance)


def run(stamp):
    r,scene = consume(stamp)
    episode = Episode(r,scene)
    try:
        if r['target']=='2d':
            result = episode.basic()
        else:
            from .native import run_lite
            result = run_lite(episode)
        episode.check_resources('end')
    except Halt as exc:
        result = dict(reason=str(exc), ns=episode.last)
    finally:
        if episode.engine is not None:
            episode.engine.close()
        episode.log.close()
        episode.trace.close()
    write(Path('result.json'),result)
