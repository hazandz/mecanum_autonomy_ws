"""Một chủ sở hữu trên vòng sự kiện Qt. Chỉ nhận thao tác giữa hai bước."""
from .data import Frame, PERIOD, require


class Player:
    speeds = (.25, .5, 1., 2., 4.)

    def __init__(self, frames, advance=None):
        require(isinstance(frames, tuple) and frames and len(frames) <= 1231, 'Dữ liệu')
        self.frames = frames
        self.advance = advance
        self.index = 0
        self.speed = 1.
        self.state = 'Chờ'
        self.error = ''

    @property
    def current(self):
        return self.frames[self.index]

    def pace(self, speed):
        require(speed in self.speeds, 'Tốc độ phát')
        self.speed = speed

    @property
    def delay(self):
        return round(PERIOD / 1e6 / self.speed)

    def request(self, action):
        if action == 'reset':
            if self.advance:
                # Reset live kết thúc lượt. Không tự cấp lần reset mới.
                self.state = 'Đã đóng'
            else:
                self.index, self.state, self.error = 0, 'Chờ', ''
            return
        transitions = {('Chờ', 'start'): 'Đang phát',
                       ('Đang phát', 'pause'): 'Tạm dừng',
                       ('Tạm dừng', 'resume'): 'Đang phát'}
        require((self.state, action) in transitions, 'Sai trạng thái')
        self.state = transitions[self.state, action]

    def tick(self):
        if self.state != 'Đang phát':
            return
        try:
            if self.advance:
                nxt, terminal = self.advance()
                require(len(self.frames) < 1231, 'Vượt giới hạn phiên')
            else:
                nxt = self.frames[self.index+1]
                terminal = self.index+2 == len(self.frames)
            require(isinstance(nxt, Frame) and nxt.epoch == self.current.epoch
                    and nxt.ns == self.current.ns+PERIOD, 'Mẫu cũ hoặc mất bước')
            if self.advance:
                self.frames += (nxt,)
            self.index += 1
            if terminal:
                self.state = 'Kết thúc'
        except Exception as exc:
            self.state, self.error = 'INVALID', str(exc)
