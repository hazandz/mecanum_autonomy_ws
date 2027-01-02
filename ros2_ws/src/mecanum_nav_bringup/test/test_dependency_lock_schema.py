import json
from pathlib import Path
import xml.etree.ElementTree as ET

import yaml


ROOT = Path(__file__).resolve().parents[1]
REPOSITORY = ROOT.parents[2]
LOCK_PATH = REPOSITORY / "docs/governance/evidence/WP-05_NAVIGATION_V1_EXTERNAL_14_ROOT_DEPENDENCY_LOCK.json"
SOURCE_LOCK_TEMPLATE = ROOT / "config/navigation_v1_source_lock.template.yaml"
COMMON_NAVIGATION_V1_ROOTS = [
    "nav2_bringup", "nav2_amcl", "nav2_map_server", "nav2_lifecycle_manager",
    "nav2_planner", "nav2_controller", "nav2_bt_navigator", "nav2_costmap_2d",
    "robot_localization", "tf2_ros", "robot_state_publisher", "sensor_msgs",
    "nav_msgs", "geometry_msgs",
]
PROFILE_SPECIFIC_RUNTIME_EXEC_DEPENDS = [
    "ros_gz_bridge", "gz_transport_vendor", "rosgraph_msgs", "mecanum_nav_rl",
    "mecanum_base_bridge", "std_srvs", "mecanum_nav_rl_interfaces",
    "mecanum_sim_backend", "ROBOT_URDF_final_description", "rclpy",
    "ros_gz_interfaces", "ament_index_python", "nav2_msgs", "lifecycle_msgs",
    "nav2_behaviors", "nav2_navfn_planner", "nav2_dwb_controller",
    "nav2_behavior_tree", "rosbag2", "launch", "launch_ros",
]
PROFILE_SPECIFIC_NOT_COMMON_LOCK = PROFILE_SPECIFIC_RUNTIME_EXEC_DEPENDS


def _dependency_schema_is_exact(common_roots, profile_roots, exec_dependencies):
    return (
        common_roots == COMMON_NAVIGATION_V1_ROOTS
        and profile_roots == PROFILE_SPECIFIC_RUNTIME_EXEC_DEPENDS
        and len(common_roots) == len(set(common_roots))
        and len(profile_roots) == len(set(profile_roots))
        and not set(common_roots).intersection(profile_roots)
        and exec_dependencies == common_roots + profile_roots
        and len(exec_dependencies) == len(set(exec_dependencies))
    )


def test_wp05_lock_contains_only_the_fourteen_common_navigation_v1_roots():
    lock = json.loads(LOCK_PATH.read_text(encoding="utf-8"))
    assert lock["direct_dependency_roots"] == COMMON_NAVIGATION_V1_ROOTS
    entries = lock["external_package_locks"]
    assert [entry["ros_package_name"] for entry in entries] == COMMON_NAVIGATION_V1_ROOTS
    assert not set(PROFILE_SPECIFIC_NOT_COMMON_LOCK).intersection(
        lock["direct_dependency_roots"]
    )
    assert not set(PROFILE_SPECIFIC_NOT_COMMON_LOCK).intersection(
        entry["ros_package_name"] for entry in entries
    )

    template = yaml.safe_load(SOURCE_LOCK_TEMPLATE.read_text(encoding="utf-8"))
    assert template["required_direct_dependency_roots"] == COMMON_NAVIGATION_V1_ROOTS
    assert not set(PROFILE_SPECIFIC_NOT_COMMON_LOCK).intersection(
        template["required_direct_dependency_roots"]
    )


def test_package_exec_dependencies_are_common_roots_then_profile_specific_runtime_roots():
    package = ET.parse(ROOT / "package.xml").getroot()
    exec_dependencies = [node.text for node in package.findall("exec_depend")]
    assert COMMON_NAVIGATION_V1_ROOTS == [
        "nav2_bringup", "nav2_amcl", "nav2_map_server", "nav2_lifecycle_manager",
        "nav2_planner", "nav2_controller", "nav2_bt_navigator", "nav2_costmap_2d",
        "robot_localization", "tf2_ros", "robot_state_publisher", "sensor_msgs",
        "nav_msgs", "geometry_msgs",
    ]
    assert PROFILE_SPECIFIC_RUNTIME_EXEC_DEPENDS == [
        "ros_gz_bridge", "gz_transport_vendor", "rosgraph_msgs", "mecanum_nav_rl",
        "mecanum_base_bridge", "std_srvs", "mecanum_nav_rl_interfaces",
        "mecanum_sim_backend", "ROBOT_URDF_final_description", "rclpy",
        "ros_gz_interfaces", "ament_index_python", "nav2_msgs", "lifecycle_msgs",
        "nav2_behaviors", "nav2_navfn_planner", "nav2_dwb_controller",
        "nav2_behavior_tree", "rosbag2", "launch", "launch_ros",
    ]
    assert exec_dependencies.count("rosgraph_msgs") == 1
    assert _dependency_schema_is_exact(
        COMMON_NAVIGATION_V1_ROOTS,
        PROFILE_SPECIFIC_RUNTIME_EXEC_DEPENDS,
        exec_dependencies,
    )
    assert exec_dependencies[len(COMMON_NAVIGATION_V1_ROOTS):] == PROFILE_SPECIFIC_NOT_COMMON_LOCK


def test_rosgraph_msgs_is_profile_specific_only_and_exact_schema_rejects_mutations():
    package = ET.parse(ROOT / "package.xml").getroot()
    exec_dependencies = [node.text for node in package.findall("exec_depend")]
    assert "rosgraph_msgs" not in COMMON_NAVIGATION_V1_ROOTS
    assert "rosgraph_msgs" in PROFILE_SPECIFIC_NOT_COMMON_LOCK

    missing = [item for item in exec_dependencies if item != "rosgraph_msgs"]
    assert not _dependency_schema_is_exact(
        COMMON_NAVIGATION_V1_ROOTS, PROFILE_SPECIFIC_RUNTIME_EXEC_DEPENDS, missing
    )

    duplicate = exec_dependencies + ["rosgraph_msgs"]
    assert not _dependency_schema_is_exact(
        COMMON_NAVIGATION_V1_ROOTS, PROFILE_SPECIFIC_RUNTIME_EXEC_DEPENDS, duplicate
    )

    common_with_clock = COMMON_NAVIGATION_V1_ROOTS + ["rosgraph_msgs"]
    assert not _dependency_schema_is_exact(
        common_with_clock,
        PROFILE_SPECIFIC_RUNTIME_EXEC_DEPENDS,
        common_with_clock + PROFILE_SPECIFIC_RUNTIME_EXEC_DEPENDS,
    )


def test_bringup_direct_launch_dependencies_are_profile_specific_and_order_locked():
    package = ET.parse(ROOT / "package.xml").getroot()
    actual = [node.text for node in package.findall("exec_depend")]
    required_profile_roots = [
        "ros_gz_bridge", "gz_transport_vendor", "rosgraph_msgs", "mecanum_nav_rl",
        "mecanum_base_bridge", "std_srvs", "mecanum_nav_rl_interfaces",
        "mecanum_sim_backend", "ROBOT_URDF_final_description", "rclpy",
        "ros_gz_interfaces", "ament_index_python", "nav2_msgs", "lifecycle_msgs",
        "nav2_behaviors", "nav2_navfn_planner", "nav2_dwb_controller",
        "nav2_behavior_tree", "rosbag2", "launch", "launch_ros",
    ]
    additions = [
        "mecanum_base_bridge", "std_srvs", "gz_transport_vendor",
        "mecanum_sim_backend", "ROBOT_URDF_final_description", "rclpy",
        "ros_gz_interfaces", "ament_index_python",
        "mecanum_nav_rl",
        "mecanum_nav_rl_interfaces",
        "nav2_msgs",
        "lifecycle_msgs",
        "nav2_behaviors",
        "nav2_navfn_planner",
        "nav2_dwb_controller",
        "nav2_behavior_tree",
        "rosbag2",
    ]
    expected_profile_roots = required_profile_roots
    assert actual == COMMON_NAVIGATION_V1_ROOTS + expected_profile_roots
    for missing in additions:
        assert not _dependency_schema_is_exact(
            COMMON_NAVIGATION_V1_ROOTS,
            [item for item in expected_profile_roots if item != missing],
            actual,
        )
    assert not _dependency_schema_is_exact(
        COMMON_NAVIGATION_V1_ROOTS,
        expected_profile_roots + ["mecanum_nav_rl"],
        actual,
    )
    assert not _dependency_schema_is_exact(
        COMMON_NAVIGATION_V1_ROOTS,
        list(reversed(expected_profile_roots)),
        actual,
    )
