"""Ca kiểm offline, không cấp quyền runtime."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from .session import BASE, JOB, DIGEST, check_record, consume, resources, pins, isolation
from unittest.mock import patch


class Guard(TestCase):
    def test_binding(self):
        r = dict(target='BASIC', mode='show', job=JOB, authority=DIGEST, id='pf03-'+'a'*32,
                 issued=3, expires=5, seed=671200000, epoch=1, scene='fk00', capacity=1)
        path = BASE/r['id']/'research/gazebo_lite/fk00'
        r['cwd'] = str(path)
        check_record(r, 'BASIC', path, 4)
        for k,v in dict(target='LITE', mode='manual', job='wrong', authority='', id='pf03-x', issued=5,
                        expires=4, seed=1, epoch=501, scene='fk01', capacity=2, cwd='/tmp').items():
            with self.subTest(k=k), self.assertRaises(ValueError):
                check_record(dict(r, **{k:v}), 'BASIC', path, 4)

    def test_reuse(self):
        with TemporaryDirectory() as tmp:
            consume(Path(tmp), 'test')
            with self.assertRaises(FileExistsError):
                consume(Path(tmp), 'test')

    def test_resources(self):
        with self.assertRaises(ValueError):
            resources(1 << 60)
        with self.assertRaises(ValueError):
            isolation('pf03-'+'0'*32)

    def test_pin(self):
        self.assertGreaterEqual(len(pins()), 162)

    def test_lite(self):
        from .lite import originals, change, ALLOWED
        self.assertEqual(len(originals()),32)
        self.assertEqual(len(ALLOWED),3)
        with self.assertRaises(ValueError):
            change('aa','a','b')
        with self.assertRaises(ValueError):
            change('','a','b')

    def test_no_guard_before_import(self):
        from . import session
        with TemporaryDirectory() as tmp, patch.object(Path,'cwd',return_value=Path(tmp)), \
                patch('demo.session.bridge') as gate, patch('subprocess.Popen') as launch:
            with self.assertRaises(FileNotFoundError):
                session.validate('wrong','BASIC','monitor')
            gate.assert_not_called()
            launch.assert_not_called()

    def test_wrong_config(self):
        from .session import sha, verify
        with TemporaryDirectory() as tmp:
            path = Path(tmp)/'case.json'
            path.write_bytes(b'{}')
            value = sha(path)
            path.write_bytes(b'[]')
            with self.assertRaises(ValueError):
                verify(path, value)

    def test_teardown(self):
        from unittest.mock import Mock
        from subprocess import TimeoutExpired
        from .lite import Viewer
        view = Viewer(None, None, None)
        view.proc = Mock(pid=123)
        view.proc.wait.side_effect = [TimeoutExpired('observer',4), -15]
        with patch('os.killpg') as stop:
            view.finish()
            stop.assert_called_once_with(123, 15)
        with self.assertRaises(ValueError):
            view.confirm()
