"""Chạy pytest một lượt trong thư mục riêng. Chặn ghi Python ra ngoài bằng chứng."""
import os, pathlib, sys
HERE = pathlib.Path(__file__).parent.resolve()
OUT = pathlib.Path(os.environ["TMPDIR"]).resolve().parent
ROUND, MODE = sys.argv[1:]
assert ROUND in ("round1","round2") and MODE in ("before","after","tests")
assert OUT==HERE.parent/"evidence"/("PPO-C2-01-R1-"+HERE.name.split("_")[-1])/ROUND
ROOT=HERE
HERE=ROOT/("base" if MODE=="before" else ROUND)
assert sys.flags.isolated and sys.dont_write_bytecode
sys.path.insert(0,str(HERE))


def guard(event,args):
    if event in ("socket.connect","socket.bind","os.system","subprocess.Popen"):
        raise PermissionError(event)
    if event=="open" and not args[2] & (os.O_CREAT|os.O_WRONLY|os.O_RDWR|os.O_TRUNC):
        return
    if event in ("open","os.rename","os.mkdir","os.rmdir","os.remove","os.symlink","os.link","os.chmod"):
        for name in args[:2 if event in ("os.rename","os.link","os.symlink") else 1]:
            if isinstance(name,int) or name=="/dev/null":
                continue
            path = pathlib.Path(os.fsdecode(name))
            if event in ("os.remove","os.rmdir") and not path.is_absolute() and args[1]>=0:
                path = pathlib.Path(os.readlink(f"/proc/self/fd/{args[1]}"))/path
            if not path.resolve().is_relative_to(OUT):
                raise PermissionError(event,name)


sys.addaudithook(guard)
import time
print(time.monotonic(),sys.argv,sys.path)
if MODE!="tests":
    import runpy
    runpy.run_path(str(ROOT/"repro.py"),run_name="__main__")
else:
    import pytest
    sys.exit(pytest.main(["-p","no:cacheprovider","-s","-vv","--tb=long","--strict-markers",
                          "--rootdir",str(HERE),"-c","/dev/null",str(HERE/"test_proxy.py"),
                          str(HERE/"test_r1.py")]))
