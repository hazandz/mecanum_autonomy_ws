 start('gazebo','ros2','launch','ros_gz_sim','gz_sim.launch.py','gz_args:=-s --headless-rendering --seed ' + str(json.load(open('seed.json'))) + ' -v 4 '+world,'gz_version:=8','on_exit_shutdown:=true')
 start('bridge',lib+'ros_gz_bridge/parameter_bridge','/scan@sensor_msgs/msg/LaserScan[gz.msgs.LaserScan','/clock@rosgraph_msgs/msg/Clock[gz.msgs.Clock','/ground_truth/odom@nav_msgs/msg/Odometry[gz.msgs.Odometry','/odom@nav_msgs/msg/Odometry[gz.msgs.Odometry')
 start('rsp',lib+'robot_state_publisher/robot_state_publisher',os.path.abspath('model.urdf'),'--ros-args','-p','use_sim_time:=true')
