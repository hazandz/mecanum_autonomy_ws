# Nạp trong shell con của từng script; profile bench domain 0/Cyclone.
set -e
# Hai máy của profile bench này đã được đối chiếu ở domain 0.
# Dừng trước khi tạo participant nếu terminal còn giữ domain khác.
if [[ "${ROS_DOMAIN_ID:-0}" != 0 ]]; then
    echo "DỪNG: ROS_DOMAIN_ID=${ROS_DOMAIN_ID}; Pi của profile này dùng domain 0. Chạy lại script với ROS_DOMAIN_ID=0." >&2
    exit 2
fi
if [[ "${ROS_AUTOMATIC_DISCOVERY_RANGE:-SUBNET}" != SUBNET || "${ROS_LOCALHOST_ONLY:-0}" == 1 || -n "${CYCLONEDDS_URI:-}" ]]; then
    echo 'DỪNG: profile bench đã đo dùng SUBNET, không ROS_LOCALHOST_ONLY=1 hoặc CYCLONEDDS_URI tùy chỉnh.' >&2
    exit 2
fi
# Chỉ đặt cho tiến trình script và con của nó, không sửa môi trường terminal.
export RMW_IMPLEMENTATION=rmw_cyclonedds_cpp
SLAM_WS="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
source /opt/ros/jazzy/setup.bash
if [[ "$1" == pi ]]; then
    SLAM_VENV="${SLAM_VENV:-$(dirname -- "$SLAM_WS")/venv}"
    [[ -x "$SLAM_VENV/bin/python" ]] || { echo "Thiếu venv: $SLAM_VENV" >&2; exit 1; }
    [[ -r "$HOME/ydlidar_ros2_ws/install/local_setup.bash" ]] || {
        echo "Chưa có overlay LiDAR $HOME/ydlidar_ros2_ws/install" >&2; exit 1;
    }
    source "$HOME/ydlidar_ros2_ws/install/local_setup.bash"
fi
[[ -r "$SLAM_WS/install/local_setup.bash" ]] || { echo "Workspace chưa build: $SLAM_WS" >&2; exit 1; }
source "$SLAM_WS/install/local_setup.bash"
if [[ "$1" == pi ]]; then
    source "$SLAM_VENV/bin/activate"
    # Console script ROS đã build có thể vẫn dùng /usr/bin/python3 trong shebang.
    SLAM_SITE="$("$SLAM_VENV/bin/python" -c 'import sysconfig; print(sysconfig.get_path("purelib"))')"
    export PYTHONPATH="$SLAM_SITE${PYTHONPATH:+:$PYTHONPATH}"
    /usr/bin/python3 -c 'import rfc8785, rclpy, mecanum_base_bridge.hardware_config' || exit 1
fi
# Dùng interpreter của ROS để giữ các gói apt như PyYAML; rfc8785 đã có qua PYTHONPATH.
SLAM_PYTHON=/usr/bin/python3
export SLAM_WS SLAM_PYTHON
"$SLAM_PYTHON" -c 'from rclpy.utilities import get_rmw_implementation_identifier; assert get_rmw_implementation_identifier() == "rmw_cyclonedds_cpp"' || {
    echo 'Thiếu RMW Cyclone đã chọn cho profile bench; cần ros-jazzy-rmw-cyclonedds-cpp trên cả Pi và laptop.' >&2
    exit 1
}

slam_launch() {
    local role="$1" launch_file="$2"
    shift 2
    local lock_root="${XDG_RUNTIME_DIR:-/tmp/mecanum-slam-$UID}"
    mkdir -p -- "$lock_root"
    # Giữ khóa suốt thời gian ros2 launch còn sống; không đụng tiến trình có sẵn.
    exec 9>"$lock_root/manual-slam-$role.lock"
    flock -n 9 || { echo "Entry point $role đang chạy" >&2; exit 1; }
    if [[ "$role" == hardware || "$role" == rviz ]]; then
        # Daemon chỉ phục vụ tra cứu graph; đóng trước khi tạo participant mới
        # để không giữ RMW của một phiên ros2 CLI cũ trong profile hiện hành.
        timeout --signal=TERM --kill-after=2s 5s ros2 daemon stop
    fi
    local probe_status=0
    # Chỉ giới hạn tiến trình kiểm tra read-only; không đổi freshness/safety gate.
    timeout --signal=TERM --kill-after=2s 10s \
        "$SLAM_PYTHON" -m mecanum_nav_bringup.manual_slam_tools check-graph "$role" || probe_status=$?
    if (( probe_status != 0 )); then
        echo "DỪNG: kiểm tra graph $role thất bại (status=$probe_status); chưa khởi chạy launch." >&2
        return "$probe_status"
    fi
    exec ros2 launch mecanum_nav_bringup "$launch_file" "$@"
}
