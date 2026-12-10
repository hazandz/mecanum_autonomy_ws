"""Mô hình chỉ để xem trên laptop; TF định vị/cảm biến vẫn thuộc Pi."""
from pathlib import Path
import xml.etree.ElementTree as ET

import xacro


WHEEL_JOINTS = {
    "Wheel_LF_Joint", "Wheel_RF_Joint", "Wheel_RB_Joint", "Wheel_LB_Joint",
}


def viewer_description(description_share: str) -> str:
    """Giữ hình học CAD, cố định bánh ở góc 0, bỏ nhánh LiDAR không có visual.

    Không phát base_link, lidar_frame hoặc imu_link làm child. Không sửa Xacro
    gốc, extrinsic phần cứng, hoặc tạo joint state giả từ encoder.
    """
    share = Path(description_share)
    model = ET.fromstring(xacro.process_file(
        str(share / "urdf/ROBOT_URDF_final.xacro")).toxml())
    joints = {joint.get("name"): joint for joint in model.findall("joint")}
    expected = WHEEL_JOINTS | {"Camera_Joint", "base_link_to_lidar_frame"}
    if set(joints) != expected:
        raise ValueError("Cấu trúc Xacro đã đổi; cần review quyền sở hữu TF trước khi xem")
    lidar = model.find("link[@name='lidar_frame']")
    lidar_joint = joints["base_link_to_lidar_frame"]
    if (lidar is None or len(lidar) or
            lidar_joint.find("parent").get("link") != "base_link" or
            lidar_joint.find("child").get("link") != "lidar_frame"):
        raise ValueError("Nhánh lidar_frame không còn là nhánh rỗng đã review")
    model.remove(lidar_joint)
    model.remove(lidar)
    for name in WHEEL_JOINTS:
        joint = joints[name]
        if joint.get("type") != "continuous":
            raise ValueError(f"Loại khớp bánh đã đổi: {name}")
        joint.set("type", "fixed")
        for axis in joint.findall("axis"):
            joint.remove(axis)
    for tag in ("gazebo", "ros2_control"):
        for element in model.findall(tag):
            model.remove(element)
    children = {j.find("child").get("link") for j in model.findall("joint")}
    links = {link.get("name") for link in model.findall("link")}
    if links - children != {"base_link"} or children & {"map", "odom", "base_link", "lidar_frame", "imu_link"}:
        raise ValueError("Mô hình viewer vi phạm quyền sở hữu TF")
    for mesh in model.iter("mesh"):
        filename = mesh.get("filename", "")
        if not filename.startswith("file://") or not Path(filename[7:]).is_file():
            raise ValueError(f"Không tìm thấy mesh cục bộ: {filename}")
    return ET.tostring(model, encoding="unicode")
