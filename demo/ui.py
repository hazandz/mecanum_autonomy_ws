"""Giao diện chỉ nhận snapshot. Qt tuần tự hóa phím, nút bấm và bước tiếp."""
from datetime import datetime
from pathlib import Path
from PyQt5 import QtWidgets as W
from PyQt5.QtCore import Qt, QTimer
from PyQt5.QtGui import QPainter, QPixmap
from .control import Player
from .data import replay
from .overview import timing
from .render import REPLAY, LIVE, draw, export, title, sprite, image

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


REPLAY_STYLE = """
QWidget {background:#f3f3f3; color:#24272a}
QPushButton, QComboBox {padding:4px 8px; background:white; border:1px solid #b9bdc1; border-radius:3px}
QPushButton:hover, QComboBox:hover, QMenu::item:selected {background:#e3edf7}
QPushButton:focus, QComboBox:focus {border-color:#2063a0}
QPushButton:disabled, QComboBox:disabled {color:#73777b; background:#ededed}
QMenu {background:white; border:1px solid #bbb}
QMenu::item {padding:5px 16px}
QSlider::groove:horizontal {background:#c5c9cd; height:4px}
QSlider::sub-page:horizontal {background:#356995}
QSlider::handle:horizontal {width:14px; margin:-5px 0; border-radius:7px; background:#245b8d}
QSlider:focus {outline:1px solid #245b8d}
"""


SCENE_NAMES = {'open': 'Phòng trống', 'static': 'Vật cản tĩnh', 'wide': 'Vòng tránh'}


class Canvas(W.QWidget):
    def __init__(self):
        super().__init__()
        sprite()
        self.content = None
        self.tilted = False
        self.setMinimumSize(840, 492)
        self.setAccessibleName('Bản đồ, vận tốc và thời gian mô phỏng')

    def paintEvent(self, event):
        if self.content:
            p = QPainter(self)
            try:
                draw(p, self.width(), self.height(), *self.content, tilted=self.tilted)
            finally:
                p.end()


class Window(W.QWidget):
    def __init__(self, scenes, selected, root, engine=None, *, tilted=False):
        super().__init__()
        self.setStyleSheet(STYLE if engine else REPLAY_STYLE)
        self.setWindowTitle('Mecanum   /   '+LIVE if engine else 'Mecanum — PPO tailFK')
        self.scenes, self.root, self.engine = scenes, root, engine
        self.mode = LIVE+' 2D' if engine else REPLAY
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.tick)
        layout = W.QVBoxLayout(self)
        header = W.QHBoxLayout()
        layout.addLayout(header)
        if engine:
            brand = W.QLabel('Mecanum   /   BASIC')
            brand.setObjectName('brand')
            header.addWidget(brand)
            header.addStretch()
        else:
            layout.setContentsMargins(0, 0, 0, 0)
            layout.setSpacing(0)
            header.setContentsMargins(12, 7, 12, 7)
            header.setSpacing(7)
            header.addWidget(W.QLabel('Cảnh'))
        self.selector = W.QComboBox()
        self.selector.setAccessibleName('Cảnh')
        for scene in scenes.values():
            name = title(scene) if engine else f'{scene.key} – {SCENE_NAMES[scene.kind]}'
            self.selector.addItem(name, scene.key)
        self.selector.setCurrentIndex(self.selector.findData(selected))
        self.selector.setEnabled(engine is None)
        header.addWidget(self.selector)
        self.projection = W.QComboBox()
        self.projection.addItems(['2D', '3D'])
        self.projection.setAccessibleName('Góc nhìn')
        self.projection.setToolTip('Bản đồ 2D hoặc dựng lại 3D từ bản ghi')
        self.projection.setCurrentIndex(int(tilted))
        self.projection.setVisible(engine is None)
        header.addWidget(self.projection)
        model = W.QComboBox()
        model.setAccessibleName('Mô hình cố định')
        model.addItem('tailFK  ·  CP1792')
        model.setVisible(engine is not None)
        header.addWidget(model)
        view = W.QCheckBox if engine else W.QRadioButton
        self.full = view('Toàn cảnh')
        if not engine:
            self.full.setChecked(True)
        if engine:
            self.full.setShortcut('M')
        else:
            W.QShortcut('M', self, activated=self.full.click)
        self.full.setToolTip('Trở về toàn cảnh (M)')
        self.follow = view('Bám xe')
        self.follow.setToolTip('Bám xe (F)')
        self.outline = W.QCheckBox('Biên va chạm')
        for check in (self.full, self.follow, self.outline):
            header.addWidget(check)
        if engine:
            self.full.toggled.connect(lambda on: on and self.follow.setChecked(False))
            self.follow.toggled.connect(lambda on: on and self.full.setChecked(False))
        else:
            header.addStretch()
            header.addWidget(W.QLabel('Phát lại FINAL48 · PPO'))
        self.follow.toggled.connect(self.refresh)
        self.outline.toggled.connect(self.refresh)
        self.canvas = Canvas()
        if not engine:
            self.canvas.setMinimumSize(760, 390)
            self.canvas.setAccessibleName('Bản đồ phát lại FINAL48')
        self.details = W.QPushButton('Chi tiết')
        self.details.setVisible(engine is None)
        self.details.setToolTip('Xem số liệu khi dừng (D)')
        self.details.clicked.connect(self.show_details)
        header.addWidget(self.details)
        self.projection.currentIndexChanged.connect(self.refresh)
        layout.addWidget(self.canvas, 1)
        self.slider = W.QSlider(Qt.Horizontal)
        self.slider.setAccessibleName('Mốc phát lại')
        self.slider.setVisible(engine is None)

        bar = W.QHBoxLayout()
        layout.addLayout(bar)
        if not engine:
            bar.setContentsMargins(12, 7, 12, 7)
            bar.setSpacing(12)
        self.buttons = {}
        for key, label in [('start', 'Bắt đầu'), ('pause', 'Tạm dừng'),
                           ('resume', 'Tiếp tục'), ('reset', 'Đặt lại')]:
            btn = self.buttons[key] = W.QPushButton(label)
            if not engine and key != 'reset':
                btn.setText('Tạm dừng' if key == 'pause' else 'Phát')
                btn.setFixedWidth(btn.fontMetrics().horizontalAdvance('Tạm dừng')+28)
                btn.setToolTip('Phát hoặc tạm dừng (Space)')
            btn.clicked.connect(lambda _, k=key: self.command(k))
            bar.addWidget(btn)
        self.buttons['start'].setObjectName('go')
        if not engine:
            self.clock = W.QLabel()
            self.buttons['reset'].setToolTip('Về đầu (R)')
            bar.addWidget(self.slider, 1)
            self.clock.setMinimumWidth(self.clock.fontMetrics().horizontalAdvance(
                '120.0 / 120.0 s     Cách đích 8.888 m'))
            bar.addWidget(self.clock)
        self.speed = W.QComboBox()
        self.speed.setAccessibleName('Tốc độ hiển thị')
        for n in Player.speeds:
            self.speed.addItem(f'{n:g} ×', n)
        self.speed.setCurrentIndex(2)
        bar.addWidget(self.speed)
        self.status = W.QLabel()
        if not engine:
            self.status.setMinimumWidth(self.status.fontMetrics().horizontalAdvance('Đang phát'))
        bar.addWidget(self.status)
        if engine:
            bar.addStretch()
            self.save = W.QPushButton('Xuất PNG + CSV')
            bar.addWidget(self.save)
            self.save.clicked.connect(lambda: self.save_files(False))
        else:
            self.save = W.QPushButton('Xuất')
            menu = W.QMenu(self.save)
            menu.addAction('PNG và CSV', lambda: self.save_files(False))
            menu.addAction('Video MP4', lambda: self.save_files(True))
            self.save.setMenu(menu)
            header.addWidget(self.save)
            W.QShortcut('Space', self, activated=self.toggle_play)
            W.QShortcut('R', self, activated=lambda: self.buttons['reset'].click())
            W.QShortcut('F', self, activated=self.follow.click)
            W.QShortcut('D', self, activated=self.details.click)
        self.full.toggled.connect(self.refresh)
        self.selector.currentIndexChanged.connect(self.load)
        self.speed.currentIndexChanged.connect(self.pace)
        self.slider.valueChanged.connect(self.seek)
        screen = self.screen().availableGeometry()
        if engine:
            self.resize(min(1140, screen.width()), min(780, screen.height()-50))
        else:
            self.resize(min(1366, screen.width()), min(900, screen.height()-48))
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
            if not self.engine:
                active = state == allowed or (key == 'start' and state not in ('Đang phát', 'Tạm dừng'))
                self.buttons[key].setVisible(active)
        self.buttons['reset'].setEnabled(player is not None and state != 'Đã đóng')
        self.save.setEnabled(state not in ('Đang phát', 'INVALID', 'Đã đóng'))
        self.slider.setEnabled(self.save.isEnabled())
        if not self.engine:
            self.clock.setText(timing(player.frames, player.index) if player else '')
        self.details.setEnabled(self.save.isEnabled())
        self.canvas.tilted = self.projection.currentIndex() == 1
        if self.canvas.tilted:
            try:
                from .mesh import renderer
                renderer()
            except Exception as exc:
                self.projection.setCurrentIndex(0)
                W.QMessageBox.warning(self, 'Không thể dựng 3D', str(exc))
                return
        self.status.setText(state)
        if player:
            self.status.setToolTip(player.error)
            self.slider.blockSignals(True)
            self.slider.setRange(0, len(player.frames)-1)
            self.slider.setValue(player.index)
            self.slider.blockSignals(False)
            self.canvas.content = (self.scene, player.frames, player.index,
                                   self.mode, self.full.isChecked(),
                                   self.follow.isChecked(), self.outline.isChecked())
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

    def toggle_play(self):
        for action in ('start', 'pause', 'resume'):
            if self.buttons[action].isEnabled():
                self.command(action)
                break

    def show_details(self):
        dialog = W.QDialog(self)
        dialog.setWindowTitle('Phát lại FINAL48 · Chi tiết '+self.scene.key)
        layout = W.QHBoxLayout(dialog)
        plot = W.QLabel()
        pix = image(*self.canvas.content, tilted=self.canvas.tilted, details=True)
        plot.setPixmap(QPixmap.fromImage(pix.copy(1498, 16, 718, 1280))
                       .scaled(380, min(610, self.screen().availableGeometry().height()-110),
                               Qt.KeepAspectRatio, Qt.SmoothTransformation))
        layout.addWidget(plot)
        frame = self.player.current
        values = W.QPlainTextEdit()
        values.setMinimumWidth(235)
        values.setLineWrapMode(W.QPlainTextEdit.NoWrap)
        values.setReadOnly(True)
        values.setAccessibleName('Quan sát 81D')
        values.setPlainText('Quan sát 81D đã ghi\n' + (
            '\n'.join(f'{i:02}   {v:+.7f}' for i, v in enumerate(frame.observation))
            if frame.observation else 'Không có tại outcome'))
        layout.addWidget(values)
        dialog.exec()
        dialog.deleteLater()
        self.activateWindow()

    def save_files(self, movie):
        base = W.QFileDialog.getExistingDirectory(self, 'Chọn nơi xuất')
        if base:
            folder = Path(base)/(self.scene.key+datetime.now().strftime('-%Y%m%d-%H%M%S-%f'))
            try:
                progress = W.QProgressDialog('Đang xuất bản ghi…', '', 0,
                                             len(self.player.frames), self)
                progress.setCancelButton(None)
                progress.setWindowModality(Qt.WindowModal)
                progress.setMinimumDuration(0)
                try:
                    export(folder, *self.canvas.content, tilted=self.canvas.tilted,
                           movie=movie, progress=progress.setValue)
                finally:
                    progress.close()
                W.QMessageBox.information(self, 'Đã lưu', str(folder))
            except Exception as exc:
                W.QMessageBox.warning(self, 'Xuất chưa đủ', str(exc))

    def closeEvent(self, event):
        self.timer.stop()
        super().closeEvent(event)
