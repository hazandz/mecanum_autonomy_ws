"""Chỉ nhận đúng 324 byte mỗi yêu cầu. Không dùng ROS hoặc thông tin cảnh."""
from pathlib import Path
import os
import pwd
import sys
import sysconfig
from importlib.util import find_spec

# Phiên cũ dùng thư viện của tài khoản, HOME của Gazebo lại là thư mục riêng.
# Chỉ thêm đúng thư mục site của UID hiện hành, không thực thi tệp .pth.
if find_spec('torch') is None:
    base = Path(pwd.getpwuid(os.getuid()).pw_dir) / '.local'
    site = sysconfig.get_path('purelib', scheme='posix_user', vars={'userbase': str(base)})
    sys.path.insert(0, site)
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from adapter import *
p=load(sys.argv[1])
sys.stdout.buffer.write(b'OK');sys.stdout.flush()
while True:
 b=sys.stdin.buffer.read(324)
 if not b:break
 assert len(b)==324
 out=pack(*target(p,np.frombuffer(b,dtype='<f').copy()))
 sys.stdout.buffer.write(out);sys.stdout.flush()
