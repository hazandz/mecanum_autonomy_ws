"""Biên Linux x86_64 cho các tiến trình kiểm tra R1."""
import ctypes
import hashlib
import json
import os
import resource
import signal
import sys
import time
from pathlib import Path

D = Path(__file__).resolve().parent
LIB = ctypes.CDLL(None, use_errno=True)


def call(fn,*args):
    result = fn(*args)
    if result < 0:
        raise OSError(ctypes.get_errno(),fn.__name__)
    return result


def restrict(paths, writable=None):
    # Không cấp EXECUTE, tạo liên kết, thiết bị, socket, đổi tên xuyên thư mục.
    abi = call(LIB.syscall,444,0,0,1)
    if abi < 4 or os.uname().machine!='x86_64':
        raise RuntimeError('LANDLOCK')
    fs = (1 << (16 if abi>=5 else 15))-1
    fields = (ctypes.c_uint64*2)(fs,3)
    rules = call(LIB.syscall,444,ctypes.byref(fields),16,0)
    for p in [*paths,Path('/usr/lib/python3.12')]:
        if p.resolve()!=p or p.is_symlink():
            raise ValueError('ALIAS')
        rights = 12 if p.is_dir() else 4
        if p == writable:
            rights |= 2|32|256
        fd = os.open(p,os.O_PATH|os.O_NOFOLLOW)
        data = (ctypes.c_uint64*2)(rights,fd)
        call(LIB.syscall,445,rules,1,ctypes.byref(data),0)
        os.close(fd)
    call(LIB.prctl,38,1,0,0,0)
    call(LIB.syscall,446,rules,0)
    os.close(rules)
    return abi


def cap():
    for kind,n in [(resource.RLIMIT_CORE,0),(resource.RLIMIT_FSIZE,65536),
                   (resource.RLIMIT_AS,256<<20),(resource.RLIMIT_CPU,12),
                   (resource.RLIMIT_NOFILE,64)]:
        resource.setrlimit(kind,(n,n))
    signal.alarm(22)
    os.umask(0o077)


def digest(p):
    if p.resolve()!=p or p.stat().st_nlink!=1 or not p.is_file():
        raise ValueError('PATH')
    return hashlib.sha256(p.read_bytes()).hexdigest()


def check(manifest, expected):
    if digest(manifest)!=expected:
        raise ValueError('MANIFEST')
    for key,value in json.loads(manifest.read_bytes()).items():
        if not (D/key).is_relative_to(D) or digest(D/key)!=value:
            raise ValueError('DRIFT')
    return expected


def external_paths():
    p = D/'inputs.json'
    if digest(p)!='f710bae1276e9d8c7e22ad2f80782ae18ed6674027709728d5c6622118dd6329':
        raise ValueError('INPUTS')
    return list(map(Path,json.loads(p.read_bytes())))


def readonly():
    # Lớp bổ sung loại mọi quyền ghi cho bộ tính.
    restrict([D,*external_paths()])


if __name__=='__main__':
    cap()
    _,mode,number,revision,metadata = sys.argv
    if number not in ('0','1','2') or time.monotonic()>=277200:
        raise SystemExit(66)
    folder = D/'state'/number
    manifest = D/'history'/(number+'.json')
    check(manifest,revision)
    writable = folder if mode=='test' else None
    abi = restrict([D,*external_paths(),folder],writable)
    sys.path.insert(0,str(D/'candidate'))
    sys.path.insert(1,str(D))
    if mode=='test':
        import suite
        value = suite.execute(folder,manifest,revision,json.loads(metadata))
    elif mode=='verify':
        import verify
        value = verify.compare(number,revision)
    else:
        raise SystemExit(65)
    check(manifest,revision)
    value.update(abi=abi,revision=revision,pid=os.getpid())
    raw = json.dumps(value,sort_keys=True,separators=(',',':')).encode()
    if len(raw)>60000:
        raise SystemExit(64)
    sys.stdout.buffer.write(raw)
    sys.exit(0 if value['ok'] else 1)
