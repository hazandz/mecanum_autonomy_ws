"""Tiện ích khởi động/lưu bản đồ MANUAL_SLAM, không phát lệnh chuyển động."""
import argparse
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import time

import yaml


SENSOR_KEYS = tuple(f"{sensor}_{axis}" for sensor in ("lidar", "imu")
                    for axis in ("x", "y", "z", "roll", "pitch", "yaw"))


class _UniqueKeyLoader(yaml.SafeLoader):
    pass


def _unique_mapping(loader, node):
    result = {}
    for key_node, value_node in node.value:
        key = loader.construct_object(key_node)
        if not isinstance(key, str) or key in result:
            raise ValueError("Extrinsic có khóa không phải chuỗi hoặc khóa trùng")
        result[key] = loader.construct_object(value_node)
    return result


_UniqueKeyLoader.add_constructor("tag:yaml.org,2002:map", _unique_mapping)


def sensor_arguments(path: Path) -> list[str]:
    """Chỉ đọc giá trị đã lưu; không suy ra extrinsic từ CAD hoặc giá trị mẫu."""
    values = yaml.load(path.read_text(), Loader=_UniqueKeyLoader)
    if not isinstance(values, dict) or set(values) != set(SENSOR_KEYS):
        raise ValueError(f"{path}: cần đúng 12 khóa: {', '.join(SENSOR_KEYS)}")
    for key, value in values.items():
        if type(value) not in (int, float) or not math.isfinite(value):
            raise ValueError(f"{path}: {key} cần số hữu hạn đã xác nhận, đơn vị m/rad")
    return [f"{key}:={values[key]}" for key in SENSOR_KEYS]


def check_graph(role: str) -> None:
    """Kiểm tra graph trong cửa sổ discovery; không gọi service thay đổi trạng thái."""
    import rclpy
    rclpy.init()
    node = rclpy.create_node(f"manual_slam_{role}_startup_probe_{os.getpid()}")
    forbidden = {
        "hardware": {"mecanum_uart_bridge", "ekf_filter_node", "joy_node", "slam_manual_joy"},
        "mapping": {"slam_toolbox", "manual_slam_orchestrator"},
        "rviz": {"manual_slam_robot_state_publisher", "manual_slam_map_viewer"},
    }[role]
    try:
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline:
            rclpy.spin_once(node, timeout_sec=0.1)
            present = {name for name, _ in node.get_node_names_and_namespaces()}
            duplicate = present & forbidden
            if duplicate:
                raise RuntimeError(f"Stack đã có node {sorted(duplicate)}; không khởi động thêm")
            if role == "rviz" and node.count_publishers("/robot_description"):
                raise RuntimeError("Đã có publisher /robot_description; cần review TF trước khi mở viewer")
            if role == "hardware" and node.count_publishers("/cmd_vel"):
                raise RuntimeError("Đã có publisher /cmd_vel; không khởi động thêm hardware")
    finally:
        node.destroy_node()
        rclpy.shutdown()


def save_map(name: str, maps_root: Path | None = None) -> Path:
    """Dành thư mục mới bằng mkdir độc quyền; giữ output dở nếu lưu thất bại."""
    from ament_index_python.packages import get_package_prefix
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,79}", name):
        raise ValueError("Tên map chỉ gồm chữ, số, _ hoặc -, bắt đầu bằng chữ/số (tối đa 80)")
    tool = Path(get_package_prefix("nav2_map_server")) / "lib/nav2_map_server/map_saver_cli"
    if not tool.is_file() or not os.access(tool, os.X_OK):
        raise RuntimeError(f"Chưa có công cụ lưu map: {tool}")
    root = maps_root if maps_root is not None else Path.home() / "maps"
    root.mkdir(parents=True, exist_ok=True)
    destination = root / name
    destination.mkdir()  # Không ghi đè kể cả hai lệnh được gọi đồng thời.
    subprocess.run([
        str(tool), "-f", str(destination / "map"), "--fmt", "pgm",
        "--ros-args", "-p", "use_sim_time:=false", "-p", "save_map_timeout:=5.0",
        "-p", "map_subscribe_transient_local:=true",
    ], check=True, timeout=20)
    map_yaml = destination / "map.yaml"
    metadata = yaml.safe_load(map_yaml.read_text())
    image = Path(metadata["image"])
    image = image if image.is_absolute() else map_yaml.parent / image
    if image.resolve().parent != destination.resolve() or image.stat().st_size == 0:
        raise RuntimeError(f"Đường dẫn ảnh không hợp lệ: {image}")
    if image.read_bytes()[:2] not in (b"P5", b"P2"):
        raise RuntimeError(f"Ảnh không phải PGM: {image}")
    if not math.isfinite(float(metadata["resolution"])) or metadata["resolution"] <= 0:
        raise RuntimeError("Độ phân giải map không hợp lệ")
    print(f"Đã lưu occupancy map nháp: {map_yaml}\nẢnh: {image.resolve()}")
    print("Đây là YAML/ảnh, không phải pose graph và chưa phải artifact navigation được phê duyệt.")
    return map_yaml


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    sensors = commands.add_parser("sensor-arguments")
    sensors.add_argument("path", type=Path)
    graph = commands.add_parser("check-graph")
    graph.add_argument("role", choices=("hardware", "mapping", "rviz"))
    save = commands.add_parser("save-map")
    save.add_argument("name")
    args = parser.parse_args()
    try:
        if args.command == "sensor-arguments":
            print("\n".join(sensor_arguments(args.path)))
        elif args.command == "check-graph":
            check_graph(args.role)
        else:
            save_map(args.name)
    except (OSError, ValueError, TypeError, RuntimeError, subprocess.SubprocessError,
            LookupError, yaml.YAMLError) as error:
        print(f"DỪNG: {error}", file=sys.stderr)
        raise SystemExit(1) from error


if __name__ == "__main__":
    main()
