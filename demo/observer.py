"""Client gz-gui và cửa sổ dữ liệu, không có đầu phát điều khiển."""
import ctypes as c
import json
import os
from pathlib import Path
import re
import subprocess as sp
import time
from .backend import available, check_view
from .data import Stream
from .lite import ALLOWED, PLUGINS, VENDOR, server
from .session import catalog, isolation, require, write


def window(pid):
    tree = sp.check_output(['xwininfo','-root','-tree'], text=True)
    for row in tree.splitlines():
        match = re.match(r'\s*(0x[\da-f]+) .*?\s(\d+)x(\d+)[+-]', row)
        if match and int(match[2]) >= 400 and int(match[3]) >= 300:
            prop = sp.run(['xprop','-id',match[1],'_NET_WM_PID'], capture_output=True, text=True)
            if prop.stdout.strip().endswith('= '+str(pid)):
                return int(match[1],16), int(match[2]), int(match[3])


def pixels(wid):
    # Đọc trực tiếp drawable của đúng PID, không thu màn hình nền hay ứng dụng khác.
    import numpy as np

    class XImage(c.Structure):
        _fields_ = [('w',c.c_int), ('h',c.c_int), ('offset',c.c_int), ('format',c.c_int),
                    ('data',c.c_void_p), ('order',c.c_int), ('unit',c.c_int), ('bit',c.c_int),
                    ('pad',c.c_int), ('depth',c.c_int), ('stride',c.c_int), ('bpp',c.c_int)]

    x = c.CDLL('libX11.so.6')
    x.XOpenDisplay.restype = c.c_void_p
    x.XGetImage.restype = c.POINTER(XImage)
    display = c.c_void_p(x.XOpenDisplay(None))
    require(display.value, 'Mất X11')
    try:
        pixmap = c.c_ulong(wid)
        geom = [c.c_uint() for _ in range(6)]
        root = c.c_ulong()
        require(x.XGetGeometry(display, pixmap, c.byref(root),
                              *(c.byref(v) for v in geom)), 'Thiếu pixmap')
        width, height = geom[2].value, geom[3].value
        require(0 < width*height <= 16384**2, 'Sai kích thước cửa sổ')
        im = x.XGetImage(display, pixmap, 0, 0, width, height, c.c_ulong(-1), 2)
        require(im, 'Không đọc được cửa sổ')
        try:
            raw = im.contents
            require(raw.bpp == 32 and raw.stride == 4*width and raw.order == 0, 'Sai định dạng X')
            return np.frombuffer(c.string_at(raw.data, raw.stride*height),
                                 'u1').reshape(height,width,4)[:,:,:3].copy()
        finally:
            x.XDestroyImage(im)
    finally:
        x.XCloseDisplay(display)


def plugins(pid):
    mapped = Path(f'/proc/{pid}/maps').read_text().splitlines()
    return {Path(s.split()[-1]) for s in mapped if '/gz-gui-8/plugins/' in s}


def watch(r, cg):
    from PyQt5.QtWidgets import QApplication
    import cv2
    from .ui import Canvas
    from .render import LIVE, export
    cv2.setNumThreads(1)
    app = QApplication([])
    scene = catalog()['fk00']
    check_view()
    live = json.loads(Path('server.json').read_bytes())
    p = server(cg, r['id'])
    require(live['runner'] == os.getppid() and live['server'] == int(p.name)
            and live['net'] == os.readlink('/proc/self/ns/net'), 'Sai phiên cha')
    home = Path.cwd()/'gui'
    require(not any(home.iterdir()), 'HOME GUI không sạch')
    env = {k:os.environ[k] for k in ('DISPLAY','XAUTHORITY','LANG','LD_LIBRARY_PATH','GZ_IP',
           'GZ_PARTITION','ROS_DOMAIN_ID','ROS_NAMESPACE','ROS_AUTOMATIC_DISCOVERY_RANGE',
           'QT_QPA_PLATFORM','QT_X11_NO_MITSHM','LP_NUM_THREADS','LIBGL_ALWAYS_SOFTWARE')}
    env.update(HOME=str(home), PATH='/usr/bin:/bin', GZ_CONFIG_PATH=str(VENDOR/'gz_gui_vendor/share/gz'),
               GZ_GUI_PLUGIN_PATH=str(PLUGINS))
    cmd = [str(Path.cwd()/'view')]
    with Path('gui.log').open('xb') as log:
        gui = sp.Popen(cmd, env=env, cwd=home, stdin=sp.DEVNULL, stdout=log, stderr=sp.STDOUT)
    video = None
    try:
        limit = time.monotonic()+10
        while True:
            require(gui.poll() is None and time.monotonic()<limit, 'Không mở được GUI hoặc plugin')
            win = window(gui.pid)
            loaded = plugins(gui.pid)
            require(loaded <= ALLOWED, 'Plugin GUI lạ')
            if win and loaded == ALLOWED and 'Ánh sáng cục bộ' in Path('gui.log').read_text(errors='replace'):
                break
            time.sleep(.15)
        first = pixels(win[0])
        size = first.shape[1]//2*2, first.shape[0]//2*2
        view = Canvas()
        view.move(30,80)
        view.setWindowTitle('SIM DEMO_NEW   /   Gazebo LITE   /   Chỉ xem')
        view.show()
        stream = Stream(scene)
        frames = []
        mode = LIVE+' 3D'
        video = cv2.VideoWriter('gazebo.mp4',cv2.VideoWriter_fourcc(*'mp4v'),10,size)
        require(video.isOpened(), 'Lỗi MP4')
        Path('gui.pulse').touch()
        write(Path('ready.json'), dict(pid=gui.pid, cmd=cmd, plugins=sorted(map(str,loaded)),
                                       window=win, partition=r['id']))
        last = 0
        with Path('samples.jsonl').open('rb') as file, Path('capture.csv').open('x') as trace:
            print('ns,wall_ns', file=trace)
            while True:
                app.processEvents()
                require(gui.poll() is None and view.isVisible() and not Path('stop').exists(),
                        'Mất GUI hoặc dừng')
                if time.monotonic()-last > .5:
                    require(isolation(r['id']) == cg and plugins(gui.pid) == ALLOWED
                            and server(cg,r['id']) == p, 'Mất cô lập GUI')
                    last = time.monotonic()
                Path('gui.pulse').touch()
                for event in available(file):
                    frame = stream.add(event)
                    if frame:
                        require(len(frames)<1231, 'Vượt số mẫu')
                        frames.append(frame)
                        view.content = (scene, tuple(frames), len(frames)-1, mode, False)
                        view.repaint()
                        im = pixels(win[0])
                        video.write(cv2.resize(im,size) if (im.shape[1],im.shape[0]) != size else im)
                        print(frame.ns,time.time_ns(),sep=',',file=trace,flush=True)
                        if len(frames) in (1,50,100,163):
                            require(cv2.imwrite(f'gazebo-{len(frames)}.png',im), 'Lỗi PNG')
                    if event['kind'] == 'outcome':
                        export(Path('display'), *view.content)
                        write(Path('view.json'),dict(samples=len(frames), ns=frame.ns))
                        return
                require(not Path('closing').exists() or file.tell()<Path('samples.jsonl').stat().st_size,
                        'Đóng trước outcome')
                time.sleep(.024)
    finally:
        if video is not None:
            video.release()
        if gui.poll() is None:
            gui.terminate()
            try:
                gui.wait(timeout=2)
            except sp.TimeoutExpired:
                gui.kill()
                gui.wait()
                raise
        print('gz gui rc',gui.returncode,flush=True)
        require(gui.returncode in (0,-15), 'Lỗi đóng GUI')
