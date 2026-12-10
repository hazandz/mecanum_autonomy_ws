"""Khóa BNO055 vào I2C trên Pi, tách khỏi cổng USB của LiDAR."""
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node
from mecanum_nav_bringup.manual_slam_orchestration import BNO055_NODE_NAME


def generate_launch_description():
    return LaunchDescription([
        DeclareLaunchArgument("i2c_bus", default_value="1"),
        DeclareLaunchArgument("i2c_addr", default_value="41"),
        DeclareLaunchArgument("frame_id", default_value="imu_link"),
        DeclareLaunchArgument("use_sim_time", default_value="false"),
        Node(package="bno055", executable="bno055", name=BNO055_NODE_NAME, output="screen",
             parameters=[{
                 "connection_type": "i2c",
                 "i2c_bus": LaunchConfiguration("i2c_bus"),
                 "i2c_addr": LaunchConfiguration("i2c_addr"),
                 "frame_id": LaunchConfiguration("frame_id"),
                 "data_query_frequency": 50,
                 "use_sim_time": LaunchConfiguration("use_sim_time"),
             }]),
    ])
