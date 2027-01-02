"""Điểm vào nội bộ. Mỗi vai trò phải chứng minh đúng phiên trước import runtime."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from demo.session import validate, require


def main():
    role, target, stamp = sys.argv[1:]
    require(role in ('monitor', 'live', 'observer') and (role == 'monitor' or target == 'LITE'),
            'Vai trò ngoài phạm vi')
    record, cg = validate(stamp, target, role)
    if target == 'BASIC':
        from demo.basic import show
        show(record, cg)
    else:
        from demo.lite import execute
        execute(role, record, stamp, cg)


if __name__ == '__main__':
    main()
