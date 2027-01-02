"""Hồi quy ngoại tuyến. Không nạp actor, không tạo quyền hay mở phiên."""
import io
import json
import os
import socket
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
import unittest

from . import permission as gate
from .issuer import request, reserve
from .episode import Episode
from .native import Display


class Correction(unittest.TestCase):
    def test_actual_sweep(self):
        # Env gắn hàm trên module, cần tiến trình riêng như trong BASIC.
        subprocess.run([sys.executable,'-B','-m','demo.test_correction'],check=True)

    def test_terminal_between_scans(self):
        from contextlib import chdir
        scene = gate.catalog()['fk16']
        for gap in range(20_000_000,100_000_001,20_000_000):
            with self.subTest(gap=gap), TemporaryDirectory() as tmp, chdir(tmp):
                e = Episode.__new__(Episode)
                e.scene,e.last,e.path,e.log,e.r = scene,1_200_000_000,[],io.StringIO(),{}
                e.r['epoch'] = scene.epoch
                t = e.last+gap
                pose = NS(position=NS(x=.5,y=.7,z=.1),orientation=NS(x=0,y=0,z=0,w=1))
                ctx = dict(epoch=scene.epoch,finish=t,hit=True,success=0,reason='collision',fault=False,
                           odoms={'gt':{t:NS(pose=NS(pose=pose))}},readfk=lambda k:(0.,0.,0.),
                           issued=(scene.epoch,t-20_000_000,(0.,0.,0.)),L=NS(velocity=lambda x:x),
                           collision=lambda k:[['body','wall']] if k==t-10_000_000 else [],
                           state_at=lambda k:((.5,.7),0.,0.),
                           raw={t:NS(ranges=[1.]*360)} if gap==100_000_000 else {})
                d = Display(e)
                d.end(ctx)
                f = json.loads(Path('terminal.json').read_bytes())['frame']
                self.assertEqual((f['pose'],f['ns'],f['hit'],f['observation']),([.5,.7,0.],t,True,[]))
                self.assertEqual(d.result['contacts'][0]['ns'],t-10_000_000)
                self.assertEqual(f['rays'],[1. if gap==100_000_000 else None]*360)
                self.assertEqual(json.loads(e.log.getvalue())['event'],'terminal')
                self.assertFalse(d.result['hold'])
                with self.assertRaises(ValueError):
                    d.end(dict(ctx,hit=False))
                print('LITE fixture',gap,t,d.result['contacts'],f['pose'])

    def test_no_activation_or_peer(self):
        with self.assertRaises(ValueError):
            gate.consume('0'*64)
        with self.assertRaises(ValueError):
            gate.receipt()
        a,b = socket.socketpair(socket.AF_UNIX,socket.SOCK_SEQPACKET)
        with a,b:
            self.assertEqual(gate.peer(b,os.getuid()),os.getpid())
            with self.assertRaises(ValueError):
                gate.peer(b,os.getuid()+1)
            a.close()
            with self.assertRaises(ValueError):
                gate.packet(b)

    def test_policy_fields(self):
        # Chỉ kiểm hàm thuần với dữ liệu giả trong RAM. Không ghi receipt.
        x = dict(profile=gate.PROFILE,decision='ACTIVE_SIM_ONLY',base=gate.BASE,
                 host='fixture',uid=1000,issuer=9876,root=str(gate.IMAGE/'app'),ref=gate.BRANCH,
                 presets=list(gate.PRESETS),targets=list(gate.TARGETS),
                 commands=['./scripts/live_2d.sh','./scripts/live_3d.sh'],
                 capacity=1,model=gate.MODEL,activated=1,expires=2,
                 candidate='1'*40,amendment='2'*40,canonical='4'*40)
        x.update(dict.fromkeys(('source','audit','decision_sha256','image','pins','acr','host_tools','proposal'),'3'*64))
        gate.validate(x,1,'fixture')
        for field,value in dict(uid=0,issuer=1000,host='wrong',model=['wrong'],source='bad',
                                expires=1,activated=2,capacity=2,commands=[],presets=['fk01']).items():
            with self.subTest(field=field),self.assertRaises(ValueError):
                gate.validate(dict(x,**{field:value}),1,'fixture')
        x.update(targets=['2d'],commands=['./scripts/live_2d.sh'])
        gate.validate(x,1,'fixture')
        q = dict(authority=gate.digest(x),scene='fk44',target='2d',nonce='0'*32,requested=1)
        self.assertEqual(request(q,x,1),('2d',gate.catalog()['fk44']))
        for change in [dict(scene='fk01'),dict(target='3d'),dict(requested=-5),dict(authority=''),
                       dict(argv='other'),dict(nonce='')]:
            with self.assertRaises(ValueError):
                request(dict(q,**change),x,1)

    def test_session_scope(self):
        from .issuer import local_session
        fields = dict(Scope='session-2.scope',Active='yes',Remote='no',User='1000',
                      LockedHint='no',Seat='seat0',Class='user',State='active',Type='wayland')
        cg = '0::/user.slice/user-1000.slice/session-2.scope'
        local_session('2',fields,cg)
        for k,v in dict(Seat='',User='0',Remote='yes',LockedHint='yes',Active='no',
                        Class='greeter',Type='tty',Scope='session-3.scope',State='closing').items():
            with self.subTest(champ=k),self.assertRaises(ValueError):
                local_session('2',dict(fields,**{k:v}),cg)
        for path in (cg+'/session-2.scope',cg.replace('session-2.scope','user@1000.service')):
            with self.assertRaises(ValueError):
                local_session('2',fields,path)

    def test_passed_socket(self):
        a,b = socket.socketpair(socket.AF_UNIX,socket.SOCK_SEQPACKET)
        with a,b:
            a.setsockopt(socket.SOL_SOCKET,socket.SO_PASSCRED,1)
            gate.send(b,dict(ok=True))
            self.assertEqual(gate.packet(a),dict(ok=True))
            pid = os.fork()
            if not pid:
                gate.send(b,dict(ok=True))
                os._exit(0)
            self.assertEqual(os.waitpid(pid,0)[1],0)
            with self.assertRaises(ValueError):
                gate.packet(a)

    def test_no_early_reuse(self):
        with TemporaryDirectory() as tmp:
            d = Path(tmp)
            name = 'pf03-'+'0'*32
            reserve(d,'1'*32,name)
            with self.assertRaises(ValueError):
                reserve(d,'2'*32,'pf03-'+'3'*32)
            (d/(name+'.empty')).touch()
            with self.assertRaises(ValueError):
                reserve(d,'2'*32,'pf03-'+'3'*32)
            (d/(name+'.ok')).touch()
            with self.assertRaises(ValueError):
                reserve(d,'2'*32,'pf03-'+'3'*32)
            with TemporaryDirectory() as other:
                gate.write(Path(other)/('1'*32),dict(id=name))
                with self.assertRaises(FileExistsError):
                    reserve(Path(other),'1'*32,'pf03-'+'3'*32)
            lock = d/'capacity'
            lock.touch()
            with gate.lock(lock):
                code = """from demo.permission import lock
from pathlib import Path
import sys
try: lock(Path(sys.argv[1]))
except ValueError: sys.exit(0)
sys.exit(1)"""
                subprocess.run([sys.executable,'-B','-c',code,str(lock)],check=True)

    def test_hold_needs_clear_sweep(self):
        from .native import confirm_hold
        result = dict(reason='goal',origin=0,ns=4*10**9,t5_ns=10**9,hit=False,hold_motion=True)
        rows = [dict(t=i*10**7,join='clear',segment='clear',ecm='[]') for i in range(1,401)]
        self.assertTrue(confirm_hold(result,rows)['hold'])
        for bad in (dict(join='hit'),dict(segment='unknown'),dict(ecm='[5]'),dict(t=1)):
            with self.assertRaises(ValueError):
                confirm_hold(result,[dict(rows[0],**bad),*rows[1:]])
        with self.assertRaises(ValueError):
            confirm_hold(result,rows[:-1])

    def test_image_must_be_trusted(self):
        with TemporaryDirectory() as tmp:
            p = Path(tmp)/'extra.py'
            p.write_text('pass')
            with self.assertRaises(ValueError):
                gate.closure(Path(tmp))


if __name__=='__main__':
    import numpy as np
    from .backend import fixture_type, step_end
    factory = fixture_type(lambda stage:None)
    for start_x in (3.79995,0.):
        engine = factory([dict(start=[start_x,0.,0.],goal=[-1.,0.],blocks=[],motion=[],
                              kind='open',seed=77,bias=[0.,0.,0.])])
        engine.reset()
        obs,_,done,truncated,info = engine.step(np.array([1.,0.,0.],np.float32))
        event = step_end(engine,info,done,truncated,0)
        print('BASIC fixture',engine.k,info['tick'],info['reason'],event)
        assert obs.shape==(81,) and obs.dtype==np.float32
        if start_x:
            assert engine.k==6 and info['tick']==10 and info['reason']=='collision'
            assert event['ns']==54166667 and event['pose']==(3.8,0.,0.) and event['pair']=='x+'
        else:
            assert event is None and engine.k==10
            engine.k -= 1
            try:
                step_end(engine,info,done,truncated,0)
            except ValueError:
                pass
            else:
                raise AssertionError('Thiếu tick không tiếp xúc')
        engine.close()
