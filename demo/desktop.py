"""Giao diện chỉ đọc snapshot và ghi trạng thái điều khiển giữa các bước."""
import json
import os
import secrets
import subprocess as sp
import time
from PyQt5 import QtWidgets as W
from PyQt5.QtCore import QTimer, Qt
from .control import Player
from .data import Frame, PERIOD, catalog, require
from .episode import atomic
from .permission import PRESETS, issue, receipt, digest, LOCAL, sources, write
from .render import export
from .ui import Canvas, REPLAY_STYLE, SCENE_NAMES


class Desktop(W.QWidget):
    def __init__(self,mode):
        super().__init__()
        self.mode = mode
        self.caption = 'BASIC Python' if mode=='2d' else 'Gazebo LITE · vận tốc thân'
        self.setWindowTitle('Trực tiếp PPO  /  '+self.caption)
        self.setStyleSheet(REPLAY_STYLE)
        self.scenes = catalog()
        self.proc = self.handle = self.reader = self.folder = None
        self.frames = []
        self.paused = False
        self.seq = 0
        self.closing = False
        self.state = 'idle'
        box = W.QVBoxLayout(self)
        top = W.QHBoxLayout()
        box.addLayout(top)
        top.addWidget(W.QLabel('Trực tiếp PPO  ·  '+self.caption))
        top.addStretch()
        self.pick = W.QComboBox()
        for key in PRESETS:
            self.pick.addItem(key+' – '+SCENE_NAMES[self.scenes[key].kind],key)
        top.addWidget(self.pick)
        self.pick.currentIndexChanged.connect(self.clear)
        self.canvas = Canvas()
        self.canvas.setMinimumSize(420,320)
        stack = W.QStackedLayout()
        self.message = W.QLabel('Chọn cảnh rồi nhấn Bắt đầu.\n\nMỗi lượt dùng seed gốc của cảnh.')
        self.message.setAlignment(Qt.AlignCenter)
        stack.addWidget(self.message)
        stack.addWidget(self.canvas)
        self.stack = stack
        box.addLayout(stack,1)
        self.clock = W.QLabel()
        box.addWidget(self.clock)
        bar = W.QHBoxLayout()
        box.addLayout(bar)
        self.buttons = {}
        for key,label in [('play','Bắt đầu'),('pause','Tạm dừng'),('resume','Tiếp tục'),
                          ('stop','Dừng'),('reset','Đặt lại')]:
            b = self.buttons[key] = W.QPushButton(label)
            b.clicked.connect(lambda _,k=key:self.command(k))
            bar.addWidget(b)
        self.speed = W.QComboBox()
        for speed in Player.speeds:
            self.speed.addItem(f'{speed:g} ×',speed)
        self.speed.setCurrentIndex(2)
        self.speed.setToolTip('Tốc độ hiển thị tối đa, giữ nguyên bước mô phỏng')
        bar.addWidget(self.speed)
        self.details = W.QPushButton('Chi tiết')
        self.details.clicked.connect(self.info)
        bar.addWidget(self.details)
        self.save = W.QPushButton('Xuất')
        menu = W.QMenu(self.save)
        menu.addAction('Bản đồ PNG, đồ thị và CSV',lambda:self.save_files(False))
        menu.addAction('Video bản đồ 2D',lambda:self.save_files(True))
        if mode=='3d':
            self.capture = menu.addAction('Ảnh cửa sổ Gazebo',self.shot)
        self.save.setMenu(menu)
        bar.addWidget(self.save)
        self.status = W.QLabel()
        self.status.setWordWrap(True)
        box.addWidget(self.status)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.poll)
        self.clear()
        screen = self.screen().availableGeometry()
        if mode=='2d':
            self.resize(min(1366,screen.width()),min(900,screen.height()-48))
        else:
            self.resize(min(600,screen.width()),min(660,screen.height()-60))
            self.message.setText('Chọn cảnh và nhấn Bắt đầu.\nGazebo sẽ mở cửa sổ riêng.')
            self.move(screen.right()-self.width()-16,screen.top()+32)

    def clear(self):
        self.scene = self.scenes[self.pick.currentData()]
        self.frames.clear()
        self.stack.setCurrentIndex(0)
        self.canvas.content = None
        self.clock.setText(f'Seed {self.scene.seed}  ·  tailFK CP1792  ·  DEMO_NEW')
        self.status.setText('Chờ  ·  Chỉ mô phỏng trên laptop')
        self.refresh()

    def refresh(self):
        idle = self.proc is None
        self.pick.setEnabled(idle)
        for k,b in self.buttons.items():
            b.setVisible(k in ('stop','reset') or (k=='play' and idle)
                         or (k=='pause' and self.state=='play') or (k=='resume' and self.state=='pause'))
            b.setEnabled(k!='stop' or self.state in ('play','pause'))
        self.save.setEnabled(bool(self.frames) and (idle or self.paused))
        if self.mode=='3d':
            self.capture.setEnabled(not idle and self.paused)

    def send(self):
        atomic(self.folder/'control.json',dict(id=self.binding['id'],state=self.state,
               speed=self.speed.currentData(),seq=self.seq,mono=time.monotonic()))

    def command(self, key):
        try:
            if key=='play' and not self.proc:
                self.handle,self.folder,cmd = issue(self.mode,self.scene)
                self.binding = json.loads((self.folder/'binding.json').read_bytes())
                self.clear()
                self.state = 'play'
                self.send()
                with (self.folder/'session.log').open('xb') as log:
                    self.proc = sp.Popen(cmd,cwd=self.folder,stdout=log,stderr=sp.STDOUT,
                                         stdin=sp.DEVNULL,env={k:v for k,v in os.environ.items()
                                         if k in ('XDG_RUNTIME_DIR','DBUS_SESSION_BUS_ADDRESS','LANG','PATH')})
                self.timer.start(80)
                self.status.setText('Đang mở phiên…')
            elif key=='reset' and not self.proc:
                self.clear()
            elif self.proc:
                self.paused = False
                self.seq += 1
                self.state = 'play' if key=='resume' else key
                self.send()
                self.status.setText('Đang tạm dừng…' if key=='pause' else
                                    'Đang chạy' if key=='resume' else 'Đang đóng phiên…')
            self.refresh()
        except Exception as exc:
            if self.handle and not self.proc:
                self.handle.close()
                self.handle = None
            self.state = 'stop' if self.proc else 'idle'
            self.refresh()
            W.QMessageBox.warning(self,'Không thể điều khiển',str(exc))

    def read(self):
        path = self.folder/'frames.jsonl'
        if not self.reader and path.exists():
            self.reader = path.open('rb')
        if not self.reader:
            return
        while True:
            pos = self.reader.tell()
            row = self.reader.readline()
            if not row.endswith(b'\n'):
                self.reader.seek(pos)
                break
            f = Frame(**json.loads(row))
            require(len(f.rays)==360 and f.epoch==self.binding['epoch'] and len(self.frames)<1231
                    and (not self.frames or f.ns==self.frames[-1].ns+PERIOD),'Dữ liệu hiển thị không hợp lệ')
            self.frames.append(f)
            self.canvas.content = (self.scene,tuple(self.frames),len(self.frames)-1,
                                   'DEMO_NEW '+self.mode.upper(), True)
            self.stack.setCurrentIndex(1)
            self.canvas.update()
            self.clock.setText(f'{(f.ns-self.frames[0].ns)/1e9:.1f} s   ·   Cách đích {f.distance:.3f} m'
                               f'   ·   {self.scene.key}   ·   DEMO_NEW')
            if self.state=='play':
                self.status.setText('Đang chạy  ·  '+f.state)

    def poll(self):
        try:
            rc = self.proc.poll()
            if rc is None:
                require(digest(receipt())==self.binding['authority'],LOCAL)
                self.send()
                if self.state=='pause' and (self.folder/'paused.json').exists():
                    ack = json.loads((self.folder/'paused.json').read_bytes())
                    if ack['seq']==self.seq:
                        self.paused = True
                        self.status.setText('Đã tạm dừng')
            self.read()
            if rc is not None:
                self.finish(rc)
        except Exception as exc:
            self.status.setText('Lỗi · '+str(exc))
            if self.proc and self.proc.poll() is None:
                self.state = 'stop'
                try:
                    self.send()
                except OSError:
                    pass
            elif self.proc:
                self.finish(1)
        self.refresh()

    def finish(self,rc):
        self.timer.stop()
        self.paused = False
        if self.reader:
            self.reader.close()
            self.reader = None
        self.proc = None
        try:
            require(sources()==self.binding['source'], 'Nguồn thay đổi trong phiên')
            write(self.folder/'exit.json',dict(rc=rc, binding=digest(self.binding)))
            require(rc==0, 'Phiên bị chặn hoặc lỗi. Xem '+str(self.folder/'session.log'))
            r = json.loads((self.folder/'result.json').read_bytes())
            text = {'goal':'Đạt T5','collision':'Va chạm','stuck':'Mắc kẹt','horizon':'Hết thời gian',
                    'OOB':'Ngoài biên','stop':'Đã dừng','reset':'Đặt lại'}[r['reason']]
            if r['reason']=='goal' and 'hold' in r:
                text += ' · giữ 3 s đạt' if r['hold'] else ' · giữ 3 s không đạt'
            if 'distance' in r:
                text += f" · cuối {r['distance']:.3f} m"
            self.status.setText(text)
            if self.state=='reset':
                self.clear()
        except Exception as exc:
            self.status.setText('INFRA_ABORT · '+str(exc))
            self.status.setToolTip(str(self.folder/'session.log'))
        finally:
            self.handle.close()
            self.handle = None
            self.state = 'idle'
        if self.closing:
            self.close()

    def shot(self):
        (self.folder/'capture').touch()

    def info(self):
        f = self.frames[-1] if self.frames else None
        text = f'Seed {self.scene.seed}\nĐầu {self.scene.start}\nĐích {self.scene.goal}\n'
        if f:
            text += f'FK {f.measured}\nĐã phát {f.issued}\nThưởng {f.reward}\n{self.folder}'
        W.QMessageBox.information(self,'Chi tiết · '+self.caption,text)

    def save_files(self,movie):
        try:
            require(not movie or self.proc is None,'Dừng phiên trước khi mã hóa video')
            out = self.folder/('export-'+secrets.token_hex(5))
            mode = 'DEMO_NEW '+self.mode.upper()
            export(out,self.scene,tuple(self.frames),len(self.frames)-1,mode,full=True)
            if movie:
                from .render import video
                video(out,self.scene,tuple(self.frames),True,False,False,None,mode)
            W.QMessageBox.information(self,'Đã lưu',str(out))
        except Exception as exc:
            W.QMessageBox.warning(self,'Không thể xuất',str(exc))

    def closeEvent(self,event):
        if self.proc:
            self.closing = True
            self.command('stop')
            event.ignore()
        else:
            event.accept()


def show(mode):
    app = W.QApplication([])
    try:
        window = Desktop(mode)
        window.show()
        app.exec()
    except Exception as exc:
        W.QMessageBox.critical(None,'Lỗi mở giao diện',str(exc))
        raise
