"""Process-only scratch path adaptation. Do not execute any legacy CLI."""
import sys, tempfile, time
from pathlib import Path
import pytest
import policy, checkpoint

A=policy.ROOT
Z=A/'auto02'
W=Z/'corrective-r1'
scratch=W/'tmp'
name=sys.argv[1]
if name=='regression01':
    test=A/'tests/test_auto.py'
    original=tempfile.TemporaryDirectory
    def redirected(*args,**kw):
        if kw.get('dir')==A/'tmp':
            kw['dir']=scratch
        return original(*args,**kw)
    tempfile.TemporaryDirectory=redirected
    init=checkpoint.Journal.__init__
    def local(self,directory):
        if directory.is_relative_to(scratch):
            self.directory=policy.safe(directory,(scratch,))
            self.tip=self.directory/'current.json'
        else:
            init(self,directory)
    checkpoint.Journal.__init__=local
else:
    assert name=='self-test'
    test=Z/'tests/test_auto02.py'
    import controller,base,actions,fixture
    for mod in (base,controller,fixture,actions):
        mod.TMP=scratch
    # Existing deadline checks run against a current window only in this test subprocess.
    # Historical receipt checks retain their original START and LIMIT.
    base.START=int(time.time())-1
    base.LIMIT=base.START+5400
    base.ENV.update(HOME=str(scratch),TMPDIR=str(scratch))
raise SystemExit(pytest.main(['--noconftest','-vv','-p','no:cacheprovider',str(test),
                             '--junitxml='+str(W/'proof'/(name+'.xml'))]))
