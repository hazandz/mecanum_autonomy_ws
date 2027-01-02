"""Điểm vào giao diện SIM cục bộ."""
import os
import sys
from pathlib import Path

if __name__ == '__main__':
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    if sys.argv[1:]==['issuer']:
        if not (sys.flags.isolated and sys.flags.no_site and sys.flags.dont_write_bytecode):
            raise SystemExit('Issuer yêu cầu -I -S -B')
        sys.path.append('/usr/lib/python3/dist-packages')
        from demo.issuer import main
        main()
    elif len(sys.argv)==3 and sys.argv[1]=='worker':
        from demo.episode import run
        run(sys.argv[2])
    else:
        import argparse
        parser = argparse.ArgumentParser(description='Trực tiếp PPO · laptop SIM · DEMO_NEW')
        parser.add_argument('mode',choices=('2d','3d'),help='BASIC Python hoặc Gazebo Harmonic LITE')
        mode = parser.parse_args().mode
        if not (os.environ.get('DISPLAY') or os.environ.get('WAYLAND_DISPLAY')):
            parser.error('Cần mở terminal trên desktop B23 có X11 cục bộ.')
        from demo.desktop import show
        show(mode)
