import asyncio
import json
from types import SimpleNamespace as NS
import pytest
import mecanum_nav_rl.runtime_simulation.b23_runner as runner_module
from mecanum_nav_rl.runtime_simulation.b23_runner import TrainingWorkerIO

def test_r01a_latest_output_avoids_stale_receipt_work(tmp_path, monkeypatch):
    initial_ros_ns, target_cutoff_ns = 3_420_000_000, 3_500_000_000
    from mecanum_nav_rl.core.issued_command_cutoff import (
        IssuedCommandReceiptView, ReceiptSource,
    )
    from mecanum_nav_rl.core.lifecycle_types import EpisodeLifecycleIdentity
    from mecanum_nav_rl_interfaces.msg import FinalIssuedCommandReceipt

    worker = object.__new__(TrainingWorkerIO)
    clock = {'ros_ns':initial_ros_ns, 'steady_ns':50}
    status = NS(fault_flags=0, paused=False, local_zero_override=False,
        applied_receipt_valid=True, applied_final_publisher_instance_id=77,
        applied_final_publish_sequence=3, backend_instance_id=99,
        session_id='session', config_hash='a'*64,
        episode_generation=1, reset_epoch=2, runtime_generation=3)
    life = EpisodeLifecycleIdentity(1, 2, 3)
    def receipt(sequence, stamp):
        return IssuedCommandReceiptView(stamp,77,sequence,ReceiptSource.SAFE_STOP,
            88,sequence,0,'',life,'session','a'*64,(0.,0.,0.),sequence,'base_link',True)
    old = receipt(1,3_420_000_000)
    prior_window_same_phase = receipt(2,3_550_000_000)
    aligned = receipt(3,3_640_000_000)
    publications = {
        sequence:NS(final_publisher_instance_id=77,final_publish_sequence=sequence,
            source=FinalIssuedCommandReceipt.SOURCE_SAFE_STOP,
            final_command=NS(linear=NS(x=0.,y=0.),angular=NS(z=0.)))
    for sequence in (2,3)
    }
    native_path=tmp_path/'native-events.jsonl'
    applied_state = NS(fault_flags=0, paused=False, local_zero_override=False,
        applied_receipt_valid=True, applied_final_publisher_instance_id=77,
        applied_final_publish_sequence=3, backend_instance_id=99,
        session_id='session', config_hash='a'*64,
        episode_generation=1, reset_epoch=2, runtime_generation=3,
        applied_physics_iteration=365, applied_sim_stamp=NS(sec=3,nanosec=650_000_000))
    ingress = NS(receipts=[old], backend_state=status, lifecycle=life,
        application_for_receipt=lambda receipt: ({'state':applied_state,'received_ns':205}
            if receipt.final_publish_sequence == 3 else None),
        receipt_for_publication_sequence=lambda sequence: aligned if sequence == 3 else None)
    publication_calls=[]
    def publication_for_source_sequence(*,source,sequence):
        publication_calls.append(sequence)
        return publications.get(sequence) if source == FinalIssuedCommandReceipt.SOURCE_SAFE_STOP else None
    worker.ingress, worker.final = ingress, NS(publisher_instance_id=77,
        publication_for_source_sequence=publication_for_source_sequence)
    worker.descriptor={'run_id':'B23_TEST','session_id':'session','config_hash':'a'*64,'backend_instance_id':99,
        'native_events_path':str(native_path),'server_leader_pid':777,
        'invocation_id':'inv-1'}
    worker._native_offset, worker._native_partial = 0, b''
    worker._native_input_watermark = 0
    worker._native_safe_stop_ingress = {}
    output=NS(source=4,SOURCE_SAFE_STOP=4,sequence=3,source_instance_id=88,
        episode_generation=1,reset_epoch=2,runtime_generation=3,
        twist=NS(linear=NS(x=0.,y=0.),angular=NS(z=0.)))
    worker.safety = NS(local_training=NS(scan_period_ns=100_000_000,last_output=output))
    worker.ros_now = lambda:clock['ros_ns']
    worker.now = lambda:clock['steady_ns']
    events=[]
    worker.emit=lambda name,facts:events.append((name,facts))
    waits=[]
    samples=[
        # Same modulo phase as the current clock, but one scan interval old.
        (3_650_000_000,100,prior_window_same_phase),
        (3_650_000_000,200,aligned),
    ]

    async def until(predicate, *, deadline_ns, phase, poll_interval_s=0.002):
        waits.append((deadline_ns,phase))
        if phase == 'post-cutoff native SAFE_STOP ingress with POLICY bind window':
            for stamp,steady,view in samples:
                clock.update(ros_ns=stamp,steady_ns=steady)
                ingress.receipts.append(view)
                if view is aligned:
                    ingress.receipts.extend(receipt(i, 3_640_000_000) for i in range(4,104))
                fields={'publisher':'77','key':str(view.final_publish_sequence),
                    'source_sequence':str(view.source_sequence),'stamp_ns':str(view.publish_stamp_ns),
                    'receive_ns':str(steady)}
                with native_path.open('a') as stream:
                    stream.write(json.dumps({'kind':'B23_SAFE_STOP_RECEIPT_INGRESS',
                        'run_id':'B23_TEST',
                        'server_leader_pid':777,'invocation_id':'inv-1',
                        'fields':fields})+'\n')
                value=predicate()
                if value is not None:
                    return value
            raise AssertionError('eligible native-ingress receipt was not selected')
        assert phase == 'exact post-cutoff SAFE_STOP application in POLICY bind window'
        assert poll_interval_s == 0.0005
        clock['steady_ns']=210
        return predicate()

    worker.until=until
    monkeypatch.setattr(runner_module, 'complete_jsonl_rows',
        lambda _path: pytest.fail('POLICY bind polling must not reparse the full native log'))
    witness={'receipt':old,'state':status,'received_ns':90}
    import inspect
    kwargs = ({'require_current_output_match': True}
        if 'require_current_output_match' in inspect.signature(worker.align_policy_step_launch_window).parameters else {})
    result=asyncio.run(worker.align_policy_step_launch_window(
        deadline_ns=2_000_000_000,zero_witness=witness,
        launch_window_ns=(40_000_000,60_000_000), **kwargs))
    assert result['receipt'] is aligned
    assert len(publication_calls) <= 2, f'stale lookup count={len(publication_calls)}'
