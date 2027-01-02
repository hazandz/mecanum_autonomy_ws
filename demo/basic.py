"""Phiên BASIC trong một tiến trình riêng, chốt dữ liệu tại biên bước."""
import json
from fractions import Fraction
import os
import signal
import sys
import time
from pathlib import Path
from .session import bridge, resources, isolation, require, write, catalog


def exact(value):
    if isinstance(value, Fraction):
        return [value.numerator, value.denominator]
    raise TypeError(type(value).__name__)


class Session:
    def __init__(self, record, cg):
        self.r, self.cg = record, cg
        self.engine = None
        self.log = Path('events.jsonl').open('x', buffering=1)

    def record(self, event, **fields):
        print(json.dumps(dict(event=event, time=time.time(), **fields), allow_nan=False, default=exact),
              file=self.log)

    def check_resources(self, stage):
        require(bridge() == self.r['worker'] and isolation(self.r['id']) == self.cg
                and self.cg.joinpath('cgroup.procs').read_text().split() == [str(os.getpid())],
                'Mất cô lập BASIC')
        self.record(stage, resources=resources(), peak=int((self.cg/'memory.peak').read_text()))


def show(record, cg):
    from .backend import basic
    from PyQt5.QtWidgets import QApplication
    from PyQt5.QtCore import QTimer
    from .ui import Window
    from .render import export
    sys.path.append('/home/hazan/.local/lib/python3.12/site-packages')
    app = QApplication([])
    session = Session(record, cg)
    scene = catalog()[record['scene']]
    mode = record['mode']
    try:
        engine = basic(scene, session)
        window = Window({scene.key: scene}, scene.key, None, engine)
        window.show()
        player = window.player
        window.save.hide()
        state = 'closed'
        last = time.monotonic()
        index = -1
        paused = None
        timer = QTimer(window)
        movie = size = None
        import cv2
        import numpy as np
        cv2.setNumThreads(1)

        def capture():
            nonlocal movie, size
            shot = window.grab().toImage()
            w,h = shot.width(), shot.height()
            if movie is None:
                size = (w//2*2, h//2*2)
                movie = cv2.VideoWriter('basic.mp4', cv2.VideoWriter_fourcc(*'mp4v'), 10, size)
                require(movie.isOpened(), 'Encoder MP4')
            raw = shot.constBits().asstring(shot.sizeInBytes())
            frame = np.frombuffer(raw, 'u1').reshape(h,w,4)[:,:,:3]
            movie.write(frame if size == (w,h) else cv2.resize(frame, size))
            if player.index in (0, 50) or player.state == 'Kết thúc':
                require(shot.save(f'basic-{player.index}.png'), 'Ảnh GUI')

        def command(key):
            session.record(key, ns=player.current.ns)
            window.buttons[key].click()

        def poll():
            nonlocal state, index, last, paused
            try:
                if player.state == 'Đã đóng':
                    state = 'reset'
                    app.quit()
                    return
                require(not player.error and player.state != 'INVALID', player.error or 'INVALID')
                if index != player.index:
                    last = time.monotonic()
                    index = player.index
                    capture()
                if player.state == 'Kết thúc':
                    state = 'terminal'
                    app.quit()
                    return
                if time.monotonic()-last > 2:
                    session.check_resources('idle')
                    require(player.state != 'Đang phát', 'GUI không tiến')
                    last = time.monotonic()
                if mode != 'manual':
                    if player.state == 'Chờ':
                        command('start')
                    elif index >= 6 and paused is None:
                        command('pause')
                        paused = time.monotonic(), player.current.ns
                    elif player.state == 'Tạm dừng' and time.monotonic()-paused[0] > .5:
                        require(player.current.ns == paused[1] and not window.timer.isActive(),
                                'Clock tiến trong khi dừng')
                        command('reset' if mode == 'reset' else 'resume')
            except Exception as exc:
                print('INVALID', repr(exc))
                state = 'INVALID'
                app.quit()

        timer.timeout.connect(poll)
        timer.start(20)
        signal.signal(signal.SIGINT, lambda *_: app.quit())
        signal.signal(signal.SIGTERM, lambda *_: app.quit())
        try:
            app.exec()
        finally:
            timer.stop()
            window.timer.stop()
            if movie is not None:
                movie.release()
        export(Path('display'), *window.canvas.content)
        session.check_resources('end')
        write(Path('result.json'), dict(state=state, reason=player.current.state, ns=player.current.ns,
              distance=player.current.distance, margin=session.engine.margin, length=session.engine.length,
              epoch=player.current.epoch, steps=player.index))
        require(mode == 'manual' or state == ('reset' if mode == 'reset' else 'terminal'),
                'Dừng trước khi kiểm đủ thao tác')
        require(state != 'INVALID' and (state != 'terminal' or player.current.state == 'goal'),
                'BASIC không đạt')
    finally:
        if session.engine is not None:
            session.engine.close()
        session.log.close()
