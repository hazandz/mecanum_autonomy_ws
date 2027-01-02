"""Phát lại độc lập hoặc chuyển sang giám sát phiên SIM."""
import argparse
from pathlib import Path
import os
import sys
from .data import DEFAULT, catalog, replay, require


def main():
    parser = argparse.ArgumentParser(description='Mecanum · FINAL48 và SIM')
    parser.add_argument('view', choices=['2d', '3d', 'replay3d'])
    parser.add_argument('--case')
    parser.add_argument('--live', action='store_true', help='Yêu cầu BASIC trong job đã duyệt')
    parser.add_argument('--root', type=Path, default=DEFAULT)
    parser.add_argument('--export', type=Path)
    parser.add_argument('--frame', type=int)
    view = parser.add_mutually_exclusive_group()
    view.add_argument('--full', action='store_true')
    view.add_argument('--follow', action='store_true', help='Phóng to và bám xe')
    parser.add_argument('--outline', action='store_true', help='Vẽ biên va chạm 40 × 28 cm')
    parser.add_argument('--video', action='store_true')
    parser.add_argument('--list', action='store_true')
    parser.add_argument('--show', action='store_true', help='BASIC tự thao tác Start/Pause/Resume')
    parser.add_argument('--reset-check', action='store_true', help=argparse.SUPPRESS)
    args = parser.parse_args()
    tilted = args.view == 'replay3d'
    require(not (tilted and args.live), 'Chỉ phát lại 3D')
    if args.case is None:
        args.case = 'fk00' if args.live or args.view == '3d' else 'fk44'
    scenes = catalog()
    if args.list:
        for scene in scenes.values():
            print(scene.key, scene.kind, scene.seed, scene.world, 'REPLAY_ORIGINAL 2D / dựng lại 3D',
                  'start', scene.start, 'goal', scene.goal)
        return 0
    require(args.case in scenes, 'Chỉ chọn fk00…fk47')
    scene = scenes[args.case]
    engine = None
    if args.view == '3d' or args.live:
        from .session import run
        require(not (args.video or args.export or args.full or args.follow or args.outline or args.frame is not None)
                and args.root == DEFAULT and not (args.reset_check and args.show), 'Sai tùy chọn SIM')
        return run('LITE' if args.view == '3d' else 'BASIC', scene,
                   'reset' if args.reset_check else 'show' if args.show else 'manual')
    require(not (args.reset_check or args.show), 'Cần --live')
    if args.export:
        os.environ['QT_QPA_PLATFORM'] = 'offscreen'
    require(os.getenv('DISPLAY') or os.getenv('WAYLAND_DISPLAY') or args.export,
            'Cần màn hình Qt hoặc --export cho replay')
    from PyQt5.QtWidgets import QApplication
    app = QApplication([])
    if args.export:
        require(not engine, 'Chỉ xuất replay')
        from .render import export
        frames = replay(scene, args.root)
        index = len(frames)//2 if args.frame is None else args.frame
        require(0 <= index < len(frames), 'Mốc không có trong trace')
        export(args.export, scene, frames, index, full=args.full, follow=args.follow,
               outline=args.outline, movie=args.video, tilted=tilted)
        print('REPLAY_ORIGINAL', scene.key, len(frames), frames[index].ns, args.export)
        return 0
    require(not args.video and args.frame is None, 'Cần --export')
    from .ui import Window
    window = Window(scenes, args.case, args.root, engine, tilted=tilted)
    window.full.setChecked(args.full or not args.follow)
    window.follow.setChecked(args.follow)
    window.outline.setChecked(args.outline)
    window.show()
    return app.exec()


if __name__ == '__main__':
    try:
        sys.exit(main())
    except Exception as exc:
        sys.exit(f'Không thể tiếp tục · {exc}')
