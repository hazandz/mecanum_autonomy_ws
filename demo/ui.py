"""Giao diện chỉ nhận snapshot. Qt tuần tự hóa phím, nút bấm và bước tiếp."""
from datetime import datetime
from pathlib import Path
from PyQt5 import QtWidgets as W
from PyQt5.QtCore import Qt, QTimer
from PyQt5.QtGui import QPainter
from .control import Player
from .data import Stream, replay
from .render import REPLAY, LIVE, draw, export, title

STYLE = """
QWidget {background:#edf2f7; color:#142f46; font:15px 'DejaVu Sans'}
QPushButton, QComboBox {padding:7px 12px; background:white; border:1px solid #aabfd1; border-radius:6px}
QPushButton:hover, QComboBox:hover {background:#def2ee}
QPushButton:focus, QComboBox:focus {border:2px solid #2058c9}
QPushButton#go {color:white; background:#007866; font-weight:bold}
QPushButton:disabled, QPushButton#go:disabled {color:#647283; background:#e1e7ed}
QLabel#brand {font-weight:bold; font-size:18px}
QSlider::groove:horizontal {background:#ccdae8; height:6px}
QSlider::sub-page:horizontal {background:#007866}
QSlider::handle:horizontal {width:16px; margin:-5px 0; border-radius:8px; background:#007866}
"""


class Canvas(W.QWidget):
    def __init__(self):
        super().__init__()
        self.content = None
        self.setMinimumSize(840, 492)
        self.setAccessibleName('Bản đồ, vận tốc và thời gian mô phỏng')

    def paintEvent(self, event):
        if self.content:
            p = QPainter(self)
            try:
                draw(p, self.width(), self.height(), *self.content)
            finally:
                p.end()


class Window(W.QWidget):
    def __init__(self, scenes, selected, root, engine=None):
        super().__init__()
        self.setStyleSheet(STYLE)
        self.setWindowTitle('Mecanum   /   '+(LIVE if engine else REPLAY))
        self.scenes, self.root, self.engine = scenes, root, engine
        self.mode = LIVE+' 2D' if engine else REPLAY
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.tick)
        layout = W.QVBoxLayout(self)
        header = W.QHBoxLayout()
        layout.addLayout(header)
        brand = W.QLabel('Mecanum   /   '+('BASIC' if engine else 'Phát lại FINAL48'))
        brand.setObjectName('brand')
        header.addWidget(brand)
        header.addStretch()
        self.selector = W.QComboBox()
        self.selector.setAccessibleName('Cảnh')
        for scene in scenes.values():
            self.selector.addItem(title(scene), scene.key)
        self.selector.setCurrentIndex(self.selector.findData(selected))
        self.selector.setEnabled(engine is None)
        header.addWidget(self.selector)
        model = W.QComboBox()
        model.setAccessibleName('Mô hình cố định')
        model.addItem('tailFK  ·  CP1792')
        header.addWidget(model)
        self.full = W.QCheckBox('Toàn cảnh')
        header.addWidget(self.full)
        self.canvas = Canvas()
        layout.addWidget(self.canvas, 1)
        self.slider = W.QSlider(Qt.Horizontal)
        self.slider.setAccessibleName('Mốc phát lại')
        self.slider.setVisible(engine is None)
        layout.addWidget(self.slider)
        bar = W.QHBoxLayout()
        layout.addLayout(bar)
        self.buttons = {}
        for key, label in [('start', 'Bắt đầu'), ('pause', 'Tạm dừng'),
                           ('resume', 'Tiếp tục'), ('reset', 'Đặt lại')]:
            btn = self.buttons[key] = W.QPushButton(label)
            btn.clicked.connect(lambda _, k=key: self.command(k))
            bar.addWidget(btn)
        self.buttons['start'].setObjectName('go')
        self.speed = W.QComboBox()
        self.speed.setAccessibleName('Tốc độ hiển thị')
        for n in Player.speeds:
            self.speed.addItem(f'{n:g} ×', n)
        self.speed.setCurrentIndex(2)
        bar.addWidget(self.speed)
        self.status = W.QLabel()
        bar.addWidget(self.status)
        bar.addStretch()
        self.save = W.QPushButton('Xuất PNG + CSV')
        bar.addWidget(self.save)
        self.save.clicked.connect(self.save_files)
        self.full.toggled.connect(self.refresh)
        self.selector.currentIndexChanged.connect(self.load)
        self.speed.currentIndexChanged.connect(self.pace)
        self.slider.valueChanged.connect(self.seek)
        screen = self.screen().availableGeometry()
        self.resize(min(1140, screen.width()), min(780, screen.height()-50))
        self.load()

    def load(self):
        self.timer.stop()
        self.scene = self.scenes[self.selector.currentData()]
        self.player = None
        self.canvas.content = None
        self.canvas.update()
        try:
            if self.engine:
                initial, step = self.engine
                self.player = Player((initial,), step)
            else:
                self.player = Player(replay(self.scene, self.root))
            self.player.pace(self.speed.currentData())
        except Exception as exc:
            self.status.setText('INVALID')
            W.QMessageBox.warning(self, 'Không thể nạp', str(exc))
        self.refresh()

    def refresh(self):
        player = self.player
        state = player.state if player else 'INVALID'
        for key, allowed in [('start', 'Chờ'), ('pause', 'Đang phát'), ('resume', 'Tạm dừng')]:
            self.buttons[key].setEnabled(state == allowed)
        self.buttons['reset'].setEnabled(player is not None and state != 'Đã đóng')
        self.save.setEnabled(state not in ('Đang phát', 'INVALID', 'Đã đóng'))
        self.slider.setEnabled(self.save.isEnabled())
        self.status.setText(state)
        if player:
            self.status.setToolTip(player.error)
            self.slider.blockSignals(True)
            self.slider.setRange(0, len(player.frames)-1)
            self.slider.setValue(player.index)
            self.slider.blockSignals(False)
            self.canvas.content = (self.scene, player.frames, player.index,
                                   self.mode, self.full.isChecked())
            self.canvas.update()

    def seek(self, index):
        if self.player and not self.engine and self.slider.isEnabled():
            self.player.index = index
            self.player.state = 'Kết thúc' if index == len(self.player.frames)-1 else 'Tạm dừng'
            self.refresh()

    def pace(self):
        if self.player:
            self.player.pace(self.speed.currentData())

    def command(self, key):
        self.timer.stop()
        self.player.request(key)
        self.refresh()
        if self.player.state == 'Đang phát':
            self.timer.start(self.player.delay)

    def tick(self):
        self.player.tick()
        self.refresh()
        if self.player.state == 'Đang phát':
            self.timer.start(self.player.delay)

    def save_files(self):
        base = W.QFileDialog.getExistingDirectory(self, 'Chọn nơi xuất')
        if base:
            folder = Path(base)/(self.scene.key+datetime.now().strftime('-%Y%m%d-%H%M%S-%f'))
            try:
                export(folder, *self.canvas.content)
                W.QMessageBox.information(self, 'Đã lưu', str(folder))
            except Exception as exc:
                W.QMessageBox.warning(self, 'Xuất chưa đủ', str(exc))

    def closeEvent(self, event):
        self.timer.stop()
        super().closeEvent(event)


def observe(scene, session, gui, file):
    """Cửa sổ phụ chỉ đọc qua kênh sự kiện riêng, không đụng lifecycle runner."""
    from .backend import available, check_isolation
    app = W.QApplication.instance() or W.QApplication([])
    view = Canvas()
    view.setWindowTitle('SIM DEMO_NEW   /   Gazebo LITE   /   Chỉ xem')
    view.show()
    stream = Stream(scene)
    timer = QTimer(view)
    frames = ()
    result = 1

    def poll():
        nonlocal frames, result
        try:
            check_isolation(scene, session)
            if gui.poll() is not None or session.stale:
                raise RuntimeError('Mất GUI hoặc dữ liệu')
            for event in available(file):
                frame = stream.add(event)
                if frame:
                    frames = (*frames[-1230:], frame)
                    view.content = (scene, frames, len(frames)-1, LIVE+' 3D', False)
                    view.update()
                if event['kind'] == 'outcome':
                    result = 0
                    app.quit()
        except Exception as exc:
            print('INVALID', exc)
            app.quit()
    timer.timeout.connect(poll)
    timer.start(50)
    app.exec()
    timer.stop()
    return result
