from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch_ros.actions import Node
from mecanum_nav_bringup.manual_slam_description import viewer_description
import os


def generate_launch_description():
    robot_description = viewer_description(
        get_package_share_directory("ROBOT_URDF_final_description"))
    rviz_config = os.path.join(
        get_package_share_directory("mecanum_nav_bringup"),
        "rviz",
        "manual_slam_map.rviz",
    )

    return LaunchDescription([
        Node(
            package="robot_state_publisher",
            executable="robot_state_publisher",
            name="manual_slam_robot_state_publisher",
            parameters=[{"robot_description": robot_description, "use_sim_time": False}],
            output="screen",
        ),
        Node(
            package="rviz2",
            executable="rviz2",
            name="manual_slam_map_viewer",
            arguments=["-d", rviz_config],
            output="screen",
        ),
    ])
