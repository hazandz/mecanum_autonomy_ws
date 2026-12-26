import os,sys,hashlib,pathlib,json
from pathlib import Path
root=Path.cwd()
folder=Path('logs')/os.environ['R3_GROUP']
from_control=root.parent/'auto03-r01a-combined-candidate-offline-20261223-01'
calls=[]
def check_path(p):
    if isinstance(p,(str,bytes,os.PathLike)):
        real=Path(os.fsdecode(p)).resolve()
        if real!=root and root not in real.parents and str(real)!='/dev/null':
            raise PermissionError("Ngoài ứng viên: "+str(real))
def isolated(event,args):
    if event=='open' and args[2] & (os.O_WRONLY|os.O_RDWR|os.O_CREAT|os.O_TRUNC):
        check_path(args[0])
    elif event in ('os.mkdir','os.remove','os.rmdir','os.chmod','os.utime','os.truncate'):
        check_path(args[0])
    elif event=='os.rename':
        check_path(args[0]);check_path(args[1])
    elif event=='subprocess.Popen':
        argv=args[1]
        if not (args[0]=='/bin/bash' and argv[3]=='b23-owned-env' and argv[-3:-1]==['/bin/bash','-c'] and argv[-1].startswith('printf ')):
            raise PermissionError('Tiến trình ngoài phạm vi')
        calls.append('bash -> env -> bash printf (không nạp Python)')
    elif event in ('socket.connect','os.system','os.kill','os.killpg'):
        raise PermissionError(event)
sys.addaudithook(isolated)
import pytest
from mecanum_nav_rl.runtime_simulation import b23_runner as runner
import mecanum_nav_rl_interfaces
from rclpy import executors
target=root/'ros2_ws/src/mecanum_nav_rl/mecanum_nav_rl/runtime_simulation/b23_runner.py'
def imports():
    assert Path(runner.__file__).resolve()==target
    assert Path(runner.spin_backend_status_executor_until_stopped.__code__.co_filename).resolve()==target
    assert sys.modules[runner.__name__] is runner
    from mecanum_nav_rl.runtime_simulation.local_training_ingress import LocalTrainingIngress as ing
    with open(folder/'origins.log','a') as f:
        for fn in (runner.TrainingWorkerIO.observed_callback,
                runner.TrainingWorkerIO._deliver_future_receipts_after_clock,
                ing.on_receipt,ing._on_receipt_wire,ing._accept_receipt,ing._resolve_application,
                ing.application_for_receipt):
            p=Path(fn.__code__.co_filename).resolve()
            assert p==target.with_name('local_training_ingress.py') if fn.__qualname__.startswith('LocalTrainingIngress.') else p==target
            print(fn.__qualname__,p,hashlib.sha256(p.read_bytes()).hexdigest(),file=f)
    with open(folder/'imports.txt','a') as out:
        for k,m in sorted(sys.modules.copy().items()):
            if k.split('.')[0] in ['mecanum_nav_rl','mecanum_nav_bringup','mecanum_nav_rl_interfaces','rclpy','pydantic','numpy','pytest'] or k.startswith('test_'):
                f=getattr(m,'__file__',None)
                if not f or not Path(f).is_file():continue
                p=Path(f).resolve()
                if k in ('mecanum_nav_rl.runtime_simulation.combined_b23_runner','mecanum_nav_rl.runtime_simulation.combined_local_training_ingress'):
                    assert from_control in p.parents and os.environ['R3_GROUP']=='target'
                elif k.split('.')[0] in ['mecanum_nav_rl','mecanum_nav_bringup'] or k.startswith('test_'): assert root in p.parents,(k,p)
                if k.startswith('mecanum_nav_rl_interfaces'):assert '/auto03-m2-r3-controlled-integration-v1/install/' in str(p)
                print(k,p,hashlib.sha256(p.read_bytes()).hexdigest(),file=out)
        for func in (runner.spin_ready_callback_batch,runner._R01aBackendScope.allow_wait,runner.spin_backend_status_executor_until_stopped):
            print(func.__qualname__,func.__code__.co_filename,file=out)
            assert Path(func.__code__.co_filename).resolve()==target
        print('PID',os.getpid(),'subprocess',calls,file=out)
imports()
class Audit:
    def pytest_deselected(self,items):
        with open(folder/'deselected.ids','a') as out:
            for item in items:print(item.nodeid,file=out)
    def pytest_collection_finish(self,session):
        with open(folder/'selected.ids','x') as out:
            for item in session.items:print(item.nodeid,file=out)
res=pytest.main(sys.argv[1:],plugins=[Audit()])
imports()
print('exit pytest',int(res),flush=True)
sys.exit(int(res))
