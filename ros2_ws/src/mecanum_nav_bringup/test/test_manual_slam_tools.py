"""Kiểm tra fail-closed của extrinsic và bảo vệ bản đồ cũ, không dùng hardware."""
from pathlib import Path
import os
import subprocess

import pytest
import yaml

from mecanum_nav_bringup.manual_slam_tools import SENSOR_KEYS, sensor_arguments, save_map


def test_startup_rejects_domain_42_before_loading_ros():
    environment = Path(__file__).resolve().parents[3] / "scripts/_slam_environment.bash"
    result = subprocess.run(
        ["bash", "--noprofile", "--norc", "-c", 'source "$1" laptop', "bash", str(environment)],
        env=dict(os.environ, ROS_DOMAIN_ID="42"), capture_output=True, text=True, timeout=3,
    )
    assert result.returncode == 2
    assert "ROS_DOMAIN_ID=42" in result.stderr
    assert "ROS_DOMAIN_ID=0" in result.stderr


def test_startup_selects_the_same_rmw_for_the_viewer_profile():
    environment = Path(__file__).resolve().parents[3] / "scripts/_slam_environment.bash"
    variables = dict(os.environ, ROS_DOMAIN_ID="0", RMW_IMPLEMENTATION="rmw_fastrtps_cpp",
                     ROS_AUTOMATIC_DISCOVERY_RANGE="SUBNET", ROS_LOCALHOST_ONLY="0")
    variables.pop("CYCLONEDDS_URI", None)
    result = subprocess.run(
        ["bash", "--noprofile", "--norc", "-c",
         'source "$1" laptop; printf "%s" "$RMW_IMPLEMENTATION"', "bash", str(environment)],
        env=variables, capture_output=True, text=True, timeout=5,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "rmw_cyclonedds_cpp"


@pytest.mark.parametrize("invalid", [None, True, float("nan"), float("inf"), "0"])
def test_extrinsic_rejects_unresolved_or_nonfinite_values(tmp_path, invalid):
    values = dict.fromkeys(SENSOR_KEYS, 0.0)
    values["lidar_x"] = invalid
    path = tmp_path / "sensors.yaml"
    path.write_text(yaml.safe_dump(values))
    with pytest.raises(ValueError):
        sensor_arguments(path)


def test_extrinsic_preserves_confirmed_values_and_requires_all_axes(tmp_path):
    values = {key: i / 100 for i, key in enumerate(SENSOR_KEYS)}
    path = tmp_path / "sensors.yaml"
    path.write_text(yaml.safe_dump(values))
    assert sensor_arguments(path) == [f"{key}:={values[key]}" for key in SENSOR_KEYS]
    del values["imu_yaw"]
    path.write_text(yaml.safe_dump(values))
    with pytest.raises(ValueError):
        sensor_arguments(path)


def test_extrinsic_rejects_duplicate_coordinates(tmp_path):
    path = tmp_path / "sensors.yaml"
    path.write_text(yaml.safe_dump(dict.fromkeys(SENSOR_KEYS, 0.0)) + "lidar_x: 1.0\n")
    with pytest.raises(ValueError, match="trùng"):
        sensor_arguments(path)


def fake_saver(arguments, **kwargs):
    assert kwargs == {"check": True, "timeout": 20}
    assert "--fmt" in arguments and "pgm" in arguments
    destination = Path(arguments[arguments.index("-f") + 1]).parent
    (destination / "map.yaml").write_text("image: map.pgm\nresolution: 0.05\norigin: [0, 0, 0]\n")
    (destination / "map.pgm").write_bytes(b"P5\n2 2\n255\n\x00\xff\xcd\xff")


def test_save_map_calls_installed_tool_and_resolves_image_without_overwrite(tmp_path, monkeypatch):
    monkeypatch.setattr(subprocess, "run", fake_saver)
    output = save_map("new_scan", tmp_path)
    assert output == tmp_path / "new_scan/map.yaml"
    before = output.read_bytes()
    with pytest.raises(FileExistsError):
        save_map("new_scan", tmp_path)
    assert output.read_bytes() == before


@pytest.mark.parametrize("name", ["../old", "/tmp/map", "", "a b", "-x", "x" * 81])
def test_map_name_cannot_escape_or_inject_cli_arguments(name, tmp_path):
    with pytest.raises(ValueError):
        save_map(name, tmp_path)
    assert not list(tmp_path.iterdir())


def test_save_failure_keeps_partial_output_and_blocks_reuse(tmp_path, monkeypatch):
    def fail(arguments, **kwargs):
        fake_saver(arguments, **kwargs)
        raise subprocess.CalledProcessError(1, arguments)
    monkeypatch.setattr(subprocess, "run", fail)
    with pytest.raises(subprocess.CalledProcessError):
        save_map("incomplete", tmp_path)
    assert (tmp_path / "incomplete/map.yaml").exists()
    with pytest.raises(FileExistsError):
        save_map("incomplete", tmp_path)


def test_saver_rejects_yaml_pointing_outside_reserved_directory(tmp_path, monkeypatch):
    def invalid_image(arguments, **kwargs):
        fake_saver(arguments, **kwargs)
        destination = Path(arguments[arguments.index("-f") + 1]).parent
        (destination / "map.yaml").write_text("image: ../another.pgm\nresolution: 0.05\n")
    monkeypatch.setattr(subprocess, "run", invalid_image)
    with pytest.raises(RuntimeError, match="ảnh"):
        save_map("bad_image", tmp_path)
