import fcntl
import os
from contextlib import contextmanager
from pathlib import Path
from policy import require

GIB = 1 << 30


@contextmanager
def exclusive(directory):
    fd = os.open(directory, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield
    finally:
        os.close(fd)


def identity(pid):
    stat = Path(f'/proc/{int(pid)}/stat').read_text().rsplit(')',1)[1].split()
    require(stat[0] != 'Z', 'dead process')
    return [pid,int(stat[19]),Path('/proc/sys/kernel/random/boot_id').read_text().strip()]


def sample(paths):
    mem = {k:int(v.split()[0])*1024 for k,v in
           (line.split(':',1) for line in Path('/proc/meminfo').read_text().splitlines())}
    devices, volumes = {}, {}
    for p in paths:
        st = os.statvfs(p)
        key = str(os.stat(p).st_dev)
        devices[str(p)] = key
        volumes[key] = dict(free=st.f_bavail*st.f_frsize, inodes=st.f_favail,
                            readonly=bool(st.f_flag & os.ST_RDONLY))
    psi = Path('/proc/pressure/memory')
    limits = {}
    cg = Path('/sys/fs/cgroup'+Path('/proc/self/cgroup').read_text().split('::')[1].strip())
    available = mem['MemAvailable']
    for d in (cg,*cg.parents):
        if d == Path('/sys/fs/cgroup'):
            break
        if (d/'memory.max').exists():
            cap = (d/'memory.max').read_text().strip()
            limits[str(d)] = [cap,(d/'cpu.max').read_text().strip() if (d/'cpu.max').exists() else None]
            if cap != 'max':
                available = min(available,int(cap)-int((d/'memory.current').read_text()))
    return dict(available=available,mem_available=mem['MemAvailable'],
                swap_used=mem['SwapTotal']-mem['SwapFree'],swap=mem['SwapTotal'],
                psi=psi.read_text() if psi.exists() else None, load=list(os.getloadavg()),
                cgroup=limits, devices=devices, volumes=volumes, pid=identity(os.getpid()))


def budget(now, expected, peaks, runtime=False):
    require(now['devices']==expected and set(expected)==set(peaks) and expected, 'filesystem changed')
    require(now['available'] >= (8 if runtime else 1)*GIB, 'low RAM')
    require(not now['swap'] or now['swap_used'] < now['swap']*0.8, 'swap pressure')
    for dev in set(expected.values()):
        fs = now['volumes'][dev]
        values = [peaks[p] for p in expected if expected[p]==dev]
        require(all(type(n) is int and n>=0 and (not runtime or n>0) for n in values),
                'peak unknown')
        require(not fs['readonly'] and fs['inodes']>=1024, 'inode/readonly')
        require(fs['free'] >= 8*GIB+sum(values), 'disk reserve + peak')
    return True
