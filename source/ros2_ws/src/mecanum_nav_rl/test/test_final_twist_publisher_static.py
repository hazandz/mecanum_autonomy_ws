"""Static ownership and publication-order contract for final command output."""
from pathlib import Path
import os
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[4]


def test_final_publisher_is_the_only_declared_ros_cmd_vel_publisher() -> None:
    source = (ROOT / "ros2_ws/src/mecanum_nav_rl/mecanum_nav_rl/runtime_safety/final_twist_publisher_node.py").read_text()
    assert source.count('self.create_publisher(Twist, "/cmd_vel", command_qos)') == 1
    assert 'create_subscription(CommandEnvelope, "/mecanum/safety_accepted_cmd"' in source
    assert "create_publisher(Twist, \"/cmd_vel\"" not in (
        ROOT / "ros2_ws/src/mecanum_nav_rl/mecanum_nav_rl/runtime_safety/safety_supervisor_node.py"
    ).read_text()
    assert source.index("self._cmd_pub.publish(final_command)") < source.index("self._receipt_pub.publish(receipt)")
    assert "history=HistoryPolicy.KEEP_LAST, depth=1" in source
    assert "reliability=ReliabilityPolicy.RELIABLE" in source
    assert "durability=DurabilityPolicy.VOLATILE" in source
    assert "durability=DurabilityPolicy.TRANSIENT_LOCAL" in source


def test_receipt_identity_is_mirrored_from_validated_envelope() -> None:
    source = (ROOT / "ros2_ws/src/mecanum_nav_rl/mecanum_nav_rl/runtime_safety/final_twist_publisher_node.py").read_text()
    assert 'create_subscription(SafetyLifecycleState, "/mecanum/safety_lifecycle_state"' in source
    assert "receipt.episode_generation = envelope.episode_generation" in source
    assert "receipt.reset_epoch = envelope.reset_epoch" in source
    assert "receipt.runtime_generation = envelope.runtime_generation" in source
    assert "envelope_identity != lifecycle_identity" in source
    failure_block = source.split("except Exception as error:", 1)[1].split("return", 1)[0]
    assert "_receipt_pub.publish" not in failure_block


def test_receipt_publication_contract_in_isolated_ros_python_process(tmp_path) -> None:
    script = r'''
from types import SimpleNamespace
from geometry_msgs.msg import Twist
from mecanum_nav_rl_interfaces.msg import CommandEnvelope, SafetyLifecycleState
from mecanum_nav_rl.runtime_safety.final_twist_publisher_node import FinalTwistPublisherNode

class Publisher:
    def __init__(self, events, name, fail=False):
        self.events, self.name, self.fail, self.messages = events, name, fail, []
    def publish(self, message):
        self.events.append(self.name)
        if self.fail:
            raise RuntimeError("publish failed")
        self.messages.append(message)

def stamp(sec, nanosec=0):
    return SimpleNamespace(sec=sec, nanosec=nanosec)

def identity(episode=7, reset=8, runtime=9, ready=True):
    value = SafetyLifecycleState()
    value.header.stamp = stamp(10)
    value.episode_generation, value.reset_epoch, value.runtime_generation = episode, reset, runtime
    value.motion_permitted = ready
    return value

def envelope(source, episode=7, reset=8, runtime=9, command=(0.1, -0.2, 0.3)):
    value = CommandEnvelope()
    value.source, value.sequence = source, 41
    value.episode_generation, value.reset_epoch, value.runtime_generation = episode, reset, runtime
    value.source_instance_id = 1234
    value.twist.linear.x, value.twist.linear.y, value.twist.angular.z = command
    return value

def node(current_identity, events, fail=False):
    now = SimpleNamespace(nanoseconds=10_100_000_000, to_msg=lambda: stamp(10, 100_000_000))
    value = SimpleNamespace(
        _identity=current_identity, _final_publish_sequence=0, _publisher_instance_id=77,
        _cmd_pub=Publisher(events, "cmd", fail), _receipt_pub=Publisher(events, "receipt"),
        get_clock=lambda: SimpleNamespace(now=lambda: now),
        get_logger=lambda: SimpleNamespace(error=lambda _message: None),
    )
    return value

events=[]; n=node(identity(), events); e=envelope(CommandEnvelope.SOURCE_NAV2)
FinalTwistPublisherNode._on_accepted(n,e)
assert events == ["cmd", "receipt"] and len(n._receipt_pub.messages) == 1
r=n._receipt_pub.messages[0]
assert (r.episode_generation,r.reset_epoch,r.runtime_generation)==(e.episode_generation,e.reset_epoch,e.runtime_generation)
assert r.sequence == r.step_index == e.sequence and r.source_instance_id == e.source_instance_id
assert (r.final_command.linear.x,r.final_command.linear.y,r.final_command.angular.z)==(e.twist.linear.x,e.twist.linear.y,e.twist.angular.z)

events=[]; n=node(None,events); e=envelope(CommandEnvelope.SOURCE_SAFE_STOP,0,0,0,(0.0,0.0,0.0))
FinalTwistPublisherNode._on_accepted(n,e)
assert events == ["cmd", "receipt"] and len(n._receipt_pub.messages)==1
r=n._receipt_pub.messages[0]
assert (r.episode_generation,r.reset_epoch,r.runtime_generation)==(0,0,0)
assert (r.final_command.linear.x,r.final_command.linear.y,r.final_command.angular.z)==(0.0,0.0,0.0)

events=[]; n=node(identity(),events,True)
FinalTwistPublisherNode._on_accepted(n,envelope(CommandEnvelope.SOURCE_NAV2))
assert events == ["cmd"] and not n._receipt_pub.messages

events=[]; n=node(identity(episode=7),events)
FinalTwistPublisherNode._on_accepted(n,envelope(CommandEnvelope.SOURCE_NAV2,episode=6))
assert events == [] and not n._cmd_pub.messages and not n._receipt_pub.messages
'''
    env = os.environ.copy()
    env["ROS_HOME"] = str(tmp_path / "ros-home")
    env["ROS_LOG_DIR"] = str(tmp_path / "ros-log")
    Path(env["ROS_HOME"]).mkdir()
    Path(env["ROS_LOG_DIR"]).mkdir()
    subprocess.run([sys.executable, "-c", script], env=env, check=True, capture_output=True, text=True)


def test_final_publisher_uses_jazzy_predeclared_sim_clock_without_duplicate_declaration():
    script = r'''
from types import SimpleNamespace as NS
import rclpy.node
class Node:
    clock = True
    def __init__(self, name): self.parameters = {"use_sim_time": self.clock}
    def declare_parameter(self, name, value=None):
        assert name not in self.parameters, "PARAMETER_ALREADY_DECLARED"
        self.parameters[name] = value
    def get_parameter(self, name): return NS(value=self.parameters[name])
    def create_publisher(self, *args): return NS()
    def create_subscription(self, *args): return NS()
rclpy.node.Node = Node
from mecanum_nav_rl.runtime_safety.final_twist_publisher_node import FinalTwistPublisherNode
assert FinalTwistPublisherNode().get_parameter("use_sim_time").value is True
for value in (False, 1, "true"):
    Node.clock = value
    try: FinalTwistPublisherNode()
    except ValueError as error: assert str(error) == "SIM_EVAL_USE_SIM_TIME_MUST_BE_TRUE"
    else: raise AssertionError("clock sai vẫn được nhận")
'''
    env = dict(os.environ)
    env["PYTHONPATH"] = str(Path(__file__).parents[1]) + os.pathsep + env.get("PYTHONPATH", "")
    result = subprocess.run([sys.executable, "-c", script], env=env, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def test_local_training_publisher_preserves_policy_key_and_safe_stop_counter(monkeypatch):
    """Callback thật, generated messages; không tạo ROS context/publisher thật."""
    from types import SimpleNamespace as NS
    from geometry_msgs.msg import Twist
    from builtin_interfaces.msg import Time
    from mecanum_nav_rl_interfaces.msg import CommandEnvelope, SafetyLifecycleState
    from mecanum_nav_rl.runtime_safety import final_twist_publisher_node as module
    from mecanum_nav_rl.core.lifecycle_types import EpisodeLifecycleIdentity, policy_transition_identity
    monkeypatch.setattr(module.time, 'monotonic_ns', lambda: 2_000_000_000)
    events, receipts, commands, evidence = [], [], [], []

    def publish_cmd(msg):
        events.append('cmd'); commands.append(msg)

    def publish_receipt(msg):
        events.append('receipt'); receipts.append(msg)

    life = SafetyLifecycleState()
    life.header.stamp = Time(sec=10)
    life.primary_state, life.barrier_state = life.PRIMARY_ACTIVE, life.BARRIER_READY
    life.motion_permitted = True
    life.episode_generation, life.reset_epoch, life.runtime_generation = 1, 2, 3
    node = NS(_local_training=True, _local_admitted=True, _session_id='b23-test', _policy_source=123,
        _safe_stop_source=456, _identity=life, _identity_received_ns=1_900_000_000,
        _scan_period_ns=100_000_000, _physics_step_ns=10_000_000,
              _final_publish_sequence=0, _publisher_instance_id=789,
              _cmd_pub=NS(publish=publish_cmd), _receipt_pub=NS(publish=publish_receipt),
              _emit=lambda name, record: evidence.append((name, record)),
              get_clock=lambda: NS(now=lambda: NS(nanoseconds=10_150_000_000,
                                        to_msg=lambda: Time(sec=10, nanosec=150_000_000))),
              get_logger=lambda: NS(error=lambda message: evidence.append(('ERROR', message))))
    command = CommandEnvelope()
    command.header.stamp = Time(sec=10, nanosec=110_000_000)
    command.header.frame_id = 'base_link'
    command.source, command.sequence, command.source_instance_id = command.SOURCE_POLICY, 1, 123
    command.episode_generation, command.reset_epoch, command.runtime_generation = 1, 2, 3
    command.twist.linear.y = 0.1
    for value in (0.1, 0.12):
        command.twist.linear.y = value
        module.FinalTwistPublisherNode._on_accepted(node, command)
    assert events == ['cmd', 'receipt', 'cmd', 'receipt']
    expected = policy_transition_identity(identity=EpisodeLifecycleIdentity(1, 2, 3),
        session_id='b23-test', source_instance_id=123, source_sequence=1, step_index=1)
    assert [r.transition_id for r in receipts] == [expected.transition_id] * 2
    assert [r.sequence for r in receipts] == [1, 1]
    assert [r.final_publish_sequence for r in receipts] == [1, 2]
    assert receipts[-1].final_command.linear.y == 0.12
    ledger = [record for name, record in evidence if name == 'policy_final_published']
    assert len(ledger) == 2
    assert [record['publish_sequence'] for record in ledger] == [1, 2]
    assert len({record['transition_id'] for record in ledger}) == 1
    assert [r.step_index for r in receipts] == [1, 1]
    command.source, command.sequence, command.source_instance_id = command.SOURCE_SAFE_STOP, 7, 456
    command.twist = Twist()
    life.motion_permitted = False
    module.FinalTwistPublisherNode._on_accepted(node, command)
    assert receipts[-1].step_index == 0 and receipts[-1].transition_id == ''
    assert receipts[-1].sequence == 7 and receipts[-1].source_instance_id == 456
    assert receipts[-1].final_publish_sequence == 3
    for source, instance in ((command.SOURCE_POLICY, 123), (command.SOURCE_SAFE_STOP, 999),
                              (command.SOURCE_NAV2, 123)):
        command.source, command.source_instance_id = source, instance
        module.FinalTwistPublisherNode._on_accepted(node, command)
        assert len(receipts) == 3
    assert evidence[-1][0] == 'ERROR'


def test_local_final_publisher_rejects_stale_safe_stop_after_lifecycle_switch(monkeypatch):
    """Queued old-context zero must not emit a receipt after lifecycle advances."""
    from types import SimpleNamespace as NS
    from builtin_interfaces.msg import Time
    from geometry_msgs.msg import Twist
    from mecanum_nav_rl_interfaces.msg import CommandEnvelope, SafetyLifecycleState
    from mecanum_nav_rl.runtime_safety import final_twist_publisher_node as module
    monkeypatch.setattr(module.time, 'monotonic_ns', lambda: 2_000_000_000)
    life = SafetyLifecycleState()
    life.header.stamp = Time(sec=10)
    life.primary_state, life.barrier_state = life.PRIMARY_ACTIVE, life.BARRIER_READY
    life.episode_generation, life.reset_epoch, life.runtime_generation = 2, 2, 2
    commands, receipts, errors = [], [], []
    node = NS(_local_training=True, _local_admitted=False, _session_id='b23-stale-stop',
        _policy_source=123, _safe_stop_source=456, _identity=life,
        _identity_received_ns=1_900_000_000, _scan_period_ns=100_000_000,
        _physics_step_ns=10_000_000, _final_publish_sequence=7,
        _publisher_instance_id=789, _cmd_pub=NS(publish=commands.append),
        _receipt_pub=NS(publish=receipts.append),
        get_clock=lambda:NS(now=lambda:NS(nanoseconds=10_100_000_000,
            to_msg=lambda:Time(sec=10, nanosec=100_000_000))),
        get_logger=lambda:NS(error=errors.append))
    command = CommandEnvelope()
    command.header.frame_id = 'base_link'
    command.source, command.sequence, command.source_instance_id = command.SOURCE_SAFE_STOP, 8, 456
    command.episode_generation, command.reset_epoch, command.runtime_generation = 1, 1, 2
    command.twist = Twist()

    module.FinalTwistPublisherNode._on_accepted(node, command)

    assert not commands and not receipts
    assert errors[-1] == 'LOCAL_SAFE_STOP_LIFECYCLE_IDENTITY_MISMATCH'


def test_local_final_publisher_drops_queued_policy_crossing_scan_cutoff(monkeypatch):
    from types import SimpleNamespace as NS
    from builtin_interfaces.msg import Time
    from mecanum_nav_rl_interfaces.msg import CommandEnvelope, SafetyLifecycleState
    from mecanum_nav_rl.runtime_safety import final_twist_publisher_node as module
    monkeypatch.setattr(module.time, 'monotonic_ns', lambda: 2_000_000_000)
    now = {'ns':1_400_000_000}
    published, receipts, evidence = [], [], []
    life = SafetyLifecycleState()
    life.header.stamp = Time(sec=1, nanosec=300_000_000)
    life.primary_state, life.barrier_state, life.motion_permitted = (
        life.PRIMARY_ACTIVE, life.BARRIER_READY, True)
    life.episode_generation, life.reset_epoch, life.runtime_generation = 1, 2, 3
    node = NS(_local_training=True, _local_admitted=True, _session_id='b23-cutoff',
        _policy_source=11, _safe_stop_source=12, _identity=life,
        _identity_received_ns=1_900_000_000, _scan_period_ns=100_000_000,
        _physics_step_ns=10_000_000,
        _final_publish_sequence=0, _publisher_instance_id=13,
        _cmd_pub=NS(publish=published.append), _receipt_pub=NS(publish=receipts.append),
        _emit=lambda name, facts:evidence.append((name, facts)),
        get_clock=lambda:NS(now=lambda:NS(nanoseconds=now['ns'],
            to_msg=lambda:Time(sec=now['ns']//10**9,nanosec=now['ns']%10**9))),
        get_logger=lambda:NS(error=lambda _:None))
    command = CommandEnvelope()
    command.header.frame_id = 'base_link'
    command.header.stamp = Time(sec=1, nanosec=390_000_000)
    command.source, command.source_instance_id, command.sequence = command.SOURCE_POLICY, 11, 1
    command.episode_generation, command.reset_epoch, command.runtime_generation = 1, 2, 3
    command.twist.linear.x = .1

    module.FinalTwistPublisherNode._on_accepted(node, command)
    assert not published and not receipts
    assert evidence[-1] == ('FINAL_POLICY_PUBLICATION_DEFERRED_AT_SCAN_CUTOFF', {
        'source_stamp_ns':1_390_000_000, 'publisher_stamp_ns':1_400_000_000,
        'boundary_ns':1_400_000_000, 'source_sequence':1,
        'source_instance_id':11, 'identity':[1, 2, 3],
        'session_id':'b23-cutoff', 'publisher_instance_id':13,
        'scan_period_ns':100_000_000,
        'reason':'accepted envelope crossed or landed on scan cutoff'})

    now['ns'] = 1_420_000_000
    command.header.stamp = Time(sec=1, nanosec=420_000_000)
    module.FinalTwistPublisherNode._on_accepted(node, command)
    assert len(published) == len(receipts) == 1
    assert receipts[0].header.stamp == Time(sec=1, nanosec=420_000_000)


def test_local_final_publisher_defers_policy_with_one_physics_step_before_cutoff(monkeypatch):
    from types import SimpleNamespace as NS
    from builtin_interfaces.msg import Time
    from mecanum_nav_rl_interfaces.msg import CommandEnvelope, SafetyLifecycleState
    from mecanum_nav_rl.runtime_safety import final_twist_publisher_node as module
    tick = {'ns':2_000_000_000}
    def monotonic():
        tick['ns'] += 1
        return tick['ns']
    monkeypatch.setattr(module.time, 'monotonic_ns', monotonic)
    now = {'ns':1_190_000_000}
    published, receipts, evidence, publish_call_times = [], [], [], []
    def publish(command):
        publish_call_times.append(monotonic())
        published.append(command)
    life = SafetyLifecycleState()
    life.header.stamp = Time(sec=1, nanosec=100_000_000)
    life.primary_state, life.barrier_state, life.motion_permitted = (
        life.PRIMARY_ACTIVE, life.BARRIER_READY, True)
    life.episode_generation, life.reset_epoch, life.runtime_generation = 1, 2, 3
    node = NS(_local_training=True, _local_admitted=True, _session_id='b23-lead',
        _policy_source=11, _safe_stop_source=12, _identity=life,
        _identity_received_ns=1_900_000_000, _scan_period_ns=100_000_000,
        _physics_step_ns=10_000_000, _final_publish_sequence=0,
        _publisher_instance_id=13, _cmd_pub=NS(publish=publish),
        _receipt_pub=NS(publish=receipts.append),
        _emit=lambda name, facts:evidence.append((name, facts)),
        get_clock=lambda:NS(now=lambda:NS(nanoseconds=now['ns'], to_msg=lambda:
            Time(sec=now['ns']//10**9,nanosec=now['ns']%10**9))),
        get_logger=lambda:NS(error=lambda _:None))
    command = CommandEnvelope()
    command.header.frame_id = 'base_link'
    command.header.stamp = Time(sec=1, nanosec=170_000_000)
    command.source, command.source_instance_id, command.sequence = command.SOURCE_POLICY, 11, 1
    command.episode_generation, command.reset_epoch, command.runtime_generation = 1, 2, 3
    command.twist.linear.x = .1

    module.FinalTwistPublisherNode._on_accepted(node, command)
    assert not published and not receipts
    assert evidence[-1] == ('FINAL_POLICY_PUBLICATION_DEFERRED_BEFORE_SCAN_CUTOFF', {
        'source_stamp_ns':1_170_000_000, 'publisher_stamp_ns':1_190_000_000,
        'boundary_ns':1_200_000_000, 'source_sequence':1,
        'source_instance_id':11, 'identity':[1, 2, 3],
        'session_id':'b23-lead', 'publisher_instance_id':13,
        'remaining_ros_ns':10_000_000,
        'scan_period_ns':100_000_000, 'physics_step_ns':10_000_000,
        'reason':'native application could land after the next scan cutoff'})

    # SAFE_STOP giữ đường đóng tức thời trong cùng cửa sổ lead.
    stop = CommandEnvelope()
    stop.header.frame_id = 'base_link'
    stop.source, stop.source_instance_id, stop.sequence = stop.SOURCE_SAFE_STOP, 12, 1
    stop.episode_generation, stop.reset_epoch, stop.runtime_generation = 1, 2, 3
    module.FinalTwistPublisherNode._on_accepted(node, stop)
    assert len(published) == len(receipts) == 1
    assert receipts[0].source == receipts[0].SOURCE_SAFE_STOP
    assert evidence[-1][0] == 'FINAL_PUBLISHED'
    callback_facts = evidence[-1][1]
    assert callback_facts['callback_entry_ns'] <= callback_facts['cmd_publish_started_steady_ns']
    assert callback_facts['cmd_publish_started_steady_ns'] <= publish_call_times[0] <= callback_facts['receipt_publish_started_steady_ns']
    assert callback_facts['cmd_publish_started_steady_ns'] <= callback_facts['receipt_publish_started_steady_ns']
    assert callback_facts['callback_entry_ns'] <= callback_facts['publisher_callback_completed_ns']
    assert callback_facts['publisher_callback_completed_ns'] <= callback_facts['steady_ns']

    # Callback POLICY cũ đến sau cutoff vẫn bị loại bởi kiểm tra crossing;
    # một command mới sau boundary có thể phát và tạo receipt bình thường.
    now['ns'] = 1_210_000_000
    module.FinalTwistPublisherNode._on_accepted(node, command)
    assert len(published) == len(receipts) == 1
    command.header.stamp = Time(sec=1, nanosec=210_000_000)
    module.FinalTwistPublisherNode._on_accepted(node, command)
    assert len(published) == len(receipts) == 2
    assert receipts[-1].source == receipts[-1].SOURCE_POLICY


def test_local_training_final_publish_without_receipt_is_recorded(monkeypatch):
    from types import SimpleNamespace as NS
    from builtin_interfaces.msg import Time
    from mecanum_nav_rl_interfaces.msg import CommandEnvelope, SafetyLifecycleState
    from mecanum_nav_rl.runtime_safety import final_twist_publisher_node as module
    import pytest
    events = []
    msg = CommandEnvelope()
    msg.header.frame_id = 'base_link'
    msg.source, msg.source_instance_id, msg.sequence = msg.SOURCE_SAFE_STOP, 456, 1

    def fail(_):
        raise RuntimeError('receipt transport failure')

    node = NS(_local_training=True, _local_admitted=True, _identity=SafetyLifecycleState(), _policy_source=123, _safe_stop_source=456,
              _final_publish_sequence=0, _publisher_instance_id=789,
              _cmd_pub=NS(publish=lambda m: events.append('cmd')), _receipt_pub=NS(publish=fail),
              _emit=lambda name, record: events.append((name, record)),
              get_clock=lambda: NS(now=lambda: NS(to_msg=lambda: Time(sec=1))),
              get_logger=lambda: NS(error=lambda _: None))
    with pytest.raises(RuntimeError, match='receipt transport failure'):
        module.FinalTwistPublisherNode._on_accepted(node, msg)
    assert events[0] == 'cmd'
    assert events[1][0] == 'FINAL_PUBLISHED_WITHOUT_RECEIPT'
    assert node._final_publish_sequence == 1


def test_local_boot_binding_requires_actual_ack_and_is_immutable(monkeypatch):
    from types import SimpleNamespace as NS
    from builtin_interfaces.msg import Time
    from rclpy.serialization import serialize_message
    from mecanum_nav_rl_interfaces.msg import CommandEnvelope, SafetyLifecycleState
    from mecanum_nav_rl_interfaces.srv import LocalTrainingBackendControl as Control
    from mecanum_nav_rl.runtime_safety import final_twist_publisher_node as module
    from mecanum_nav_rl.runtime_simulation.local_training_coordinator import BackendControlAck, BackendSessionIdentity
    import pytest
    monkeypatch.setattr(module.time, 'monotonic_ns', lambda: 2_000_000_000)
    events = []
    life = SafetyLifecycleState()
    life.header.frame_id = 'b2_training_arena'
    life.header.stamp = Time(sec=1)
    life.barrier_stamp = Time(sec=1)
    life.sequence = 3
    life.episode_generation, life.reset_epoch, life.runtime_generation = 1, 2, 3
    node = NS(_local_training=True, _local_admitted=False, _binding_sha256=None,
        _session_id='session', _policy_source=0, _safe_stop_source=0,
        _publisher_instance_id=789, _identity=life,
        _emit=lambda name, record: events.append((name, record)),
        get_clock=lambda: NS(now=lambda: NS(nanoseconds=1_100_000_000)))
    msg = CommandEnvelope(); msg.source = msg.SOURCE_SAFE_STOP
    module.FinalTwistPublisherNode._on_accepted(node, msg)
    assert not events  # Chưa có nguồn: callback không chạm publisher.
    identity = BackendSessionIdentity('session', 'a'*64, 'b'*64, 7, 8)
    req, res = Control.Request(), Control.Response()
    req.schema_version = res.schema_version = 2
    req.operation = req.OP_BIND_SESSION
    req.session_id, req.config_hash, req.asset_manifest_sha256 = 'session', 'a'*64, 'b'*64
    req.coordinator_ingress_instance_id, req.expected_backend_instance_id = 7, 8
    req.request_sequence = res.request_sequence = 1
    req.final_publisher_instance_id, req.policy_source_instance_id, req.safe_stop_source_instance_id = 789, 123, 456
    req.episode_generation, req.reset_epoch, req.runtime_generation = 1, 2, 3
    req.lifecycle_sequence = life.sequence
    req.lifecycle_frame_id, req.barrier_stamp = life.header.frame_id, life.barrier_stamp
    res.result, res.backend_instance_id = res.RESULT_APPLIED, 8
    res.binding_revision = res.applied_binding_revision = 1
    res.applied_physics_iteration = 10
    res.applied_sim_stamp = Time(sec=1, nanosec=10_000_000)
    def ack(): return BackendControlAck(serialize_message(req), serialize_message(res), 1_990_000_000)
    module.FinalTwistPublisherNode.bind_backend_session(node, ack(), identity)
    assert node._local_admitted and (node._policy_source, node._safe_stop_source) == (123, 456)
    module.FinalTwistPublisherNode.bind_backend_session(node, ack(), identity)
    assert len(events) == 1
    with pytest.raises(ValueError, match='session/source'):
        module.FinalTwistPublisherNode.bind_backend_session(node, ack(),
            BackendSessionIdentity('other', 'a'*64, 'b'*64, 7, 8))
    req.policy_source_instance_id = 999
    with pytest.raises(ValueError, match='cannot change'):
        module.FinalTwistPublisherNode.bind_backend_session(node, ack(), identity)
    assert node._policy_source == 123
    req.policy_source_instance_id = 123
    node._binding_sha256, node._local_admitted = None, False
    with pytest.raises(ValueError, match='lifecycle/clock'):
        module.FinalTwistPublisherNode.bind_backend_session(node,
            BackendControlAck(serialize_message(req), serialize_message(res), 0), identity)
    assert not node._local_admitted
