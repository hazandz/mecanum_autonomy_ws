from pathlib import Path
import importlib.util
import xml.etree.ElementTree as ET

import pytest
import yaml
from launch_ros.actions import Node
from mecanum_nav_bringup.manual_slam_description import viewer_description, WHEEL_JOINTS


ROOT = Path(__file__).resolve().parents[4]
PACKAGE = ROOT / "ros2_ws/src/mecanum_nav_bringup"
LAUNCH = PACKAGE / "launch/manual_slam_rviz.launch.py"
CONFIG = PACKAGE / "rviz/manual_slam_map.rviz"


def test_manual_slam_rviz_config_restores_three_displays_with_qos():
    config = yaml.safe_load(CONFIG.read_text())
    manager = config["Visualization Manager"]
    assert manager["Global Options"]["Fixed Frame"] == "map"
    displays = manager["Displays"]
    assert len(displays) == 3
    by_class = {d["Class"].split("/")[-1]: d for d in displays}
    assert by_class["Map"]["Topic"]["Value"] == "/map"
    assert by_class["Map"]["Topic"]["Durability Policy"] == "Transient Local"
    assert by_class["LaserScan"]["Topic"]["Value"] == "/scan"
    assert by_class["LaserScan"]["Topic"]["Reliability Policy"] == "Best Effort"
    assert by_class["RobotModel"]["Description Topic"]["Value"] == "/robot_description"
    assert by_class["RobotModel"]["Description Topic"]["Durability Policy"] == "Transient Local"
    assert manager["Views"]["Current"]["Class"] == "rviz_default_plugins/TopDownOrtho"


def test_manual_slam_rviz_launch_has_only_viewer_and_visual_tf(monkeypatch):
    spec = importlib.util.spec_from_file_location("manual_slam_rviz_launch", LAUNCH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(
        module,
        "get_package_share_directory",
        lambda package: str(ROOT / "ros2_ws/src" / package),
    )

    actions = module.generate_launch_description().entities

    assert len(actions) == 2
    assert all(isinstance(action, Node) for action in actions)
    assert {action._Node__package for action in actions} == {"rviz2", "robot_state_publisher"}
    assert actions[0]._Node__node_name == "manual_slam_robot_state_publisher"
    assert actions[1]._Node__node_name == "manual_slam_map_viewer"
    assert actions[1]._Node__arguments == ["-d", str(CONFIG)]


def test_visual_model_preserves_cad_but_cannot_publish_hardware_or_localization_tf():
    import xacro
    share = ROOT / "ros2_ws/src/ROBOT_URDF_final_description"
    original = ET.fromstring(xacro.process_file(str(share / "urdf/ROBOT_URDF_final.xacro")).toxml())
    model = ET.fromstring(viewer_description(str(share)))
    joints = model.findall("joint")
    assert len(joints) == 5
    assert all(j.get("type") == "fixed" for j in joints)
    assert {j.get("name") for j in joints} == WHEEL_JOINTS | {"Camera_Joint"}
    children = {j.find("child").get("link") for j in joints}
    assert not children & {"base_link", "map", "odom", "lidar_frame", "imu_link"}
    for joint in joints:
        before = original.find(f"joint[@name='{joint.get('name')}']")
        assert joint.find("origin").attrib == before.find("origin").attrib
    assert [m.attrib for m in model.iter("mesh")] == [m.attrib for m in original.iter("mesh")]
    assert model.find("gazebo") is None
    assert model.find("ros2_control") is None


def test_missing_mesh_aborts_before_robot_state_publisher(monkeypatch):
    monkeypatch.setattr(Path, "is_file", lambda _: False)
    with pytest.raises(ValueError, match="mesh"):
        viewer_description(str(ROOT / "ros2_ws/src/ROBOT_URDF_final_description"))
