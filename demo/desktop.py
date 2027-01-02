"""Giao diện chỉ đọc snapshot và ghi trạng thái điều khiển giữa các bước."""
import hashlib
import json
import os
import secrets
from pathlib import Path
import select
import stat
from PyQt5.QtGui import QImage, QPixmap
import time
from PyQt5 import QtWidgets as W
from PyQt5.QtCore import QTimer, Qt
from .control import Player
from .data import Frame, PERIOD, catalog, require
from .permission import packet, send
from .permission import PRESETS, issue, receipt, digest, LOCAL
from .render import export
from .ui import Canvas, REPLAY_STYLE, SCENE_NAMES


def read_file(path, limit=65536):
    fd = os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,'rb') as f:
        require(stat.S_ISREG(os.fstat(fd).st_mode),'Sai loại tệp')
        data = f.read(limit+1)
        require(len(data)<=limit,'Dữ liệu quá dài')
        return data


class Desktop(W.QWidget):
    def __init__(self,mode):
        super().__init__()
        self.mode = mode
        self.caption = 'BASIC Python' if mode=='2d' else 'Gazebo LITE · vận tốc thân'
        self.setWindowTitle('Trực tiếp PPO  /  '+self.caption)
        self.setStyleSheet(REPLAY_STYLE)
        self.scenes = catalog()
        self.proc = self.reader = self.folder = None
        self.viewer = W.QLabel()
        self.viewer.setWindowTitle('Gazebo Harmonic · LITE · vận tốc thân · DEMO_NEW')
        self.viewer.setFixedSize(720,720)
        self.viewer_ns = None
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
            b.setEnabled(self.state not in ('stop','reset') and
                         (k!='stop' or self.state in ('play','pause')))
        self.save.setEnabled(bool(self.frames) and (idle or self.paused))
        if self.mode=='3d':
            self.capture.setEnabled(not idle and self.paused)

    def send(self):
        send(self.proc,dict(id=self.binding['id'],state=self.state,
               speed=self.speed.currentData(),seq=self.seq,mono=time.monotonic()))

    def command(self, key):
        try:
            if key=='play' and not self.proc:
                self.proc,self.folder,self.binding = issue(self.mode,self.scene)
                self.clear()
                self.state = 'play'
                self.seq = 0
                self.viewer_ns = None
                self.send()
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
            if self.proc:
                self.finish(1)
            self.refresh()
            W.QMessageBox.warning(self,'Không thể điều khiển',str(exc))

    def read(self):
        path = self.folder/'frames.jsonl'
        if not self.reader and path.exists():
            self.reader = os.fdopen(os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK),'rb')
            require(stat.S_ISREG(os.fstat(self.reader.fileno()).st_mode),'Sai tệp khung')
        if not self.reader:
            return
        while True:
            pos = self.reader.tell()
            row = self.reader.readline(65537)
            require(len(row)<=65536,'Khung quá dài')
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

    def pixels(self):
        path = self.folder/'viewer.rgba'
        if self.mode!='3d' or not path.exists():
            return
        stamp = path.lstat().st_mtime_ns
        if self.viewer_ns is not None:
            require(self.viewer.isVisible(), 'Đã đóng cửa sổ Gazebo')
        if self.viewer_ns==stamp:
            return
        raw = read_file(path,720*720*4)
        require(len(raw)==720*720*4,'Sai ảnh native')
        self.viewer.setPixmap(QPixmap.fromImage(QImage(raw,720,720,QImage.Format_RGBA8888).copy()))
        self.viewer.show()
        self.viewer_ns = stamp

    def poll(self):
        try:
            require(digest(receipt())==self.binding['authority'],LOCAL)
            if select.select([self.proc],[],[],0)[0]:
                require(packet(self.proc)==dict(exit=0,id=self.binding['id']),LOCAL)
                self.read()
                self.finish(0)
                return
            self.send()
            if self.state=='pause' and (self.folder/'paused.json').exists():
                ack = json.loads(read_file(self.folder/'paused.json'))
                if ack['seq']==self.seq:
                    self.paused = True
                    self.status.setText('Đã tạm dừng')
            self.read()
            self.pixels()
        except Exception as exc:
            self.finish(1)
            self.status.setText('INFRA_ABORT · '+str(exc))
        self.refresh()

    def terminal(self, r):
        data = json.loads(read_file(self.folder/'terminal.json'))
        f = Frame(**data['frame'])
        require(data['reason']==r['reason'] and f.ns==r['ns'] and f.hit==r['hit']
                and f.epoch==self.binding['epoch'] and not f.observation and len(f.rays)==360
                and self.frames and 0<=f.ns-self.frames[-1].ns<=PERIOD,'Sai sự kiện cuối')
        self.frames.append(f)
        self.canvas.content = (self.scene,tuple(self.frames),len(self.frames)-1,
                               'DEMO_NEW '+self.mode.upper(),True)
        self.canvas.update()
        self.clock.setText(f'Kết thúc · {(f.ns-self.frames[0].ns)/1e9:.9f} s · {self.scene.key} · DEMO_NEW')

    def finish(self,rc):
        self.timer.stop()
        self.paused = False
        if self.reader:
            self.reader.close()
            self.reader = None
        channel,self.proc = self.proc,None
        self.viewer.hide()
        try:
            require(rc==0,'Phiên bị chặn hoặc lỗi. Xem '+str(self.folder.parents[2]/'session.log'))
            raw = read_file(self.folder/'result.json')
            r = json.loads(raw)
            if r.get('hit') or 'hold' in r:
                self.terminal(r)
            text = {'goal':'Đạt T5','collision':'Va chạm','stuck':'Mắc kẹt','horizon':'Hết thời gian',
                    'OOB':'Ngoài biên','stop':'Đã dừng','reset':'Đặt lại'}[r['reason']]
            if r['reason']=='goal' and self.mode=='3d':
                require(r['sweep']=='clear' and type(r['hold']) is bool,'Thiếu kiểm chứng giữ')
                text += ' · giữ 3 s đạt' if r['hold'] else ' · giữ 3 s không đạt'
            if 'distance' in r:
                text += f" · cuối {r['distance']:.3f} m"
            send(channel,dict(id=self.binding['id'],result=hashlib.sha256(raw).hexdigest()))
            self.status.setText(text)
            if self.state=='reset':
                self.clear()
        except Exception as exc:
            self.status.setText('INFRA_ABORT · '+str(exc))
            self.status.setToolTip(str(self.folder.parents[2]/'session.log'))
        finally:
            channel.close()
            self.state = 'idle'
            self.refresh()
        if self.closing:
            self.close()

    def shot(self):
        if self.viewer.isVisible() and self.paused:
            path = self.output()/('gazebo-'+secrets.token_hex(6)+'.png')
            if self.viewer.pixmap().save(str(path)):
                self.status.setText('Đã lưu '+str(path))

    def output(self):
        out = Path.home()/'codex-artifacts/B23/PROJECT-FINALIZATION/DEMO_NEW'/self.binding['id']
        out.mkdir(parents=True,exist_ok=True)
        return out

    def info(self):
        f = self.frames[-1] if self.frames else None
        text = f'Seed {self.scene.seed}\nĐầu {self.scene.start}\nĐích {self.scene.goal}\n'
        if f:
            text += f'FK {f.measured}\nĐã phát {f.issued}\nThưởng {f.reward}\n{self.folder}'
        W.QMessageBox.information(self,'Chi tiết · '+self.caption,text)

    def save_files(self,movie):
        try:
            require(not movie or self.proc is None,'Dừng phiên trước khi mã hóa video')
            out = self.output()/('export-'+secrets.token_hex(5))
            mode = 'DEMO_NEW '+self.mode.upper()
            export(out,self.scene,tuple(self.frames),len(self.frames)-1,mode,full=True)
            if (self.folder/'terminal.json').exists():
                (out/'terminal.json').write_bytes(read_file(self.folder/'terminal.json'))
            if movie:
                require(all(b.ns-a.ns==PERIOD for a,b in zip(self.frames,self.frames[1:])),
                        'Sự kiện lẻ bước. Xem thời gian thật trong CSV và terminal.json')
                from .render import video
                video(out,self.scene,tuple(self.frames),True,False,False,None,mode)
            W.QMessageBox.information(self,'Đã lưu',str(out))
        except Exception as exc:
            W.QMessageBox.warning(self,'Không thể xuất',str(exc))

    def closeEvent(self,event):
        if self.proc:
            self.closing = True
            if self.state not in ('stop','reset'):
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
