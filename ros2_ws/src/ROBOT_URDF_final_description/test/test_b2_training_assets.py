"""Static checks for Roadmap B source assets; never start Gazebo."""
from __future__ import annotations

import json
import os
import re
import xml.etree.ElementTree as ET
from pathlib import Path


_ROOT = Path(__file__).resolve().parents[1]


def test_b2_world_and_models_are_versioned_local_assets() -> None:
    """B2 world/model source files have the approved static identities."""
    world = ET.parse(_ROOT / 'worlds/b2_training_arena.sdf').getroot()
    assert world.attrib['version'] == '1.11'
    world_node = world.find('world')
    assert (
        world_node is not None
        and world_node.attrib['name'] == 'b2_training_arena'
    )
    physics = world_node.find('physics')
    assert physics is not None
    assert float(physics.findtext('max_step_size', '0')) == 0.01
    assert float(physics.findtext('real_time_factor', '0')) == 1.0
    model = (
        ET.parse(_ROOT / 'models/mecanum_b2/model.sdf')
        .getroot()
        .find('model')
    )
    assert model is not None and model.attrib['name'] == 'mecanum_b2'
    serialized = ET.tostring(model, encoding='unicode')
    for prohibited in (
        'VelocityControl', 'MecanumDrive', 'ros2_control', 'FollowPath',
    ):
        assert prohibited not in serialized
    assert 'mecanum_sim_backend::BackendSystem' in serialized
    assert 'NATIVE_B2_BACKEND_PENDING' not in serialized
    assert (
        'REQUIRED_RESOLVED_CONFIG_HASH' in serialized
    )  # launcher binds before spawn


def test_b2_sensor_geometry_and_extrinsic_match_approved_profile() -> None:
    """The LiDAR and static transform match the approved profile."""
    model = ET.parse(_ROOT / 'models/mecanum_b2/model.sdf').getroot()
    sensor = model.find(".//sensor[@type='gpu_lidar']")
    assert sensor is not None and sensor.attrib['name'] == 'B2_GENERIC_2D_V1'
    assert float(sensor.findtext('update_rate', '0')) == 10.0
    assert sensor.findtext('topic') == '/b2/scan'
    assert sensor.findtext('./lidar/scan/horizontal/samples') == '500'
    assert float(sensor.findtext('./lidar/range/min', '0')) == 0.1
    assert float(sensor.findtext('./lidar/range/max', '0')) == 8.0
    urdf = ET.parse(_ROOT / 'urdf/mecanum_b2_static.urdf').getroot()
    origin = urdf.find('joint/origin')
    assert origin is not None
    assert origin.attrib == {'xyz': '-0.031765 0 0.140', 'rpy': '0 0 0'}
    for expected in ('0.4 0.28 0.10', '0.0485', '0.04'):
        assert expected in ET.tostring(model, encoding='unicode')


def test_b2_ground_truth_publisher_matches_approved_100_hz_contract() -> None:
    """Ground Truth cadence matches the approved 100 Hz simulation contract."""
    robot_gazebo = ET.parse(
        _ROOT / 'urdf/ROBOT_URDF_final.gazebo',
    ).getroot()
    publisher = robot_gazebo.find(
        "gazebo/plugin[@name='gz::sim::systems::OdometryPublisher']",
    )
    assert publisher is not None
    assert publisher.findtext('odom_topic') == '/ground_truth/odom'
    assert float(publisher.findtext('odom_publish_frequency', '0')) == 100.0


def test_contact_probe_is_an_installed_asset_not_a_runtime_claim() -> None:
    """The probe source is an asset and makes no runtime claim."""
    probe = ET.parse(_ROOT / 'models/b2_contact_probe/model.sdf').getroot()
    collision = probe.find(".//collision[@name='collision']")
    assert collision is not None
    assert collision.findtext('geometry/box/size') == '0.10 0.10 0.10'
    sensor = probe.find(".//sensor[@name='contact_sensor'][@type='contact']")
    assert sensor is not None
    assert sensor.findtext('contact/collision') == 'collision'
    assert sensor.findtext('update_rate') == '100'
    assert sensor.findtext('always_on') == 'true'
    from mecanum_nav_rl.simulation.training_asset_binding import (
        build_training_asset_bundle,
    )

    repository_root = _ROOT.parents[2]
    manifest = json.loads(
        build_training_asset_bundle(repository_root).manifest_bytes,
    )
    probe_contract = manifest['contact_capability_probe']
    assert probe_contract['source_model_name'] == 'b2_contact_probe'
    assert probe_contract['runtime_entity_name'] == 'b2_capability_probe'
    assert probe_contract['collision_size_m'] == [0.1, 0.1, 0.1]
    assert probe_contract['mass_kg'] == 1.0
    assert probe_contract['contact_sensor_name'] == 'contact_sensor'
    assert probe_contract['required_contact_samples'] == 3
    assert probe_contract['required_covered_empty_samples'] == 3
    scenarios = manifest['scenario_artifacts']
    assert scenarios['B2_CONTACT_V1']['active_contact_probe'] is True
    assert all(
        scenarios[name]['active_contact_probe'] is False
        for name in ('B2_SOAK_V1', 'B2_GOAL_SETTLE_V1')
    )


def test_mesh_uris_resolve_through_canonical_installed_description_share(
) -> None:
    """Mesh resource URIs use the description package share."""
    model = (_ROOT / 'models/mecanum_b2/model.sdf').read_text()
    uris = re.findall(r'<uri>(.*?)</uri>', model)
    assert uris
    for uri in uris:
        if uri.startswith('model://ROBOT_URDF_final_description/meshes/'):
            leaf = uri.rsplit('/', 1)[-1]
            assert (_ROOT / 'meshes' / leaf).is_file()


def test_b2_installed_world_models_urdf_and_manifest_are_byte_equal() -> None:
    """Installed B2 assets are byte-equal to their source files."""
    raw_base = os.environ.get('MECANUM_ROBOT_DESCRIPTION_INSTALL_BASE')
    assert raw_base, 'MECANUM_ROBOT_DESCRIPTION_INSTALL_BASE_REQUIRED'
    base = Path(raw_base).resolve(strict=True)
    from ament_index_python.packages import get_package_share_directory
    share = Path(
        get_package_share_directory('ROBOT_URDF_final_description'),
    ).resolve(strict=True)
    assert share.is_relative_to(base)
    repo_root = _ROOT.parents[2]
    assets = (
        (
            'worlds/b2_training_arena.sdf',
            'ros2_ws/src/ROBOT_URDF_final_description/worlds/'
            'b2_training_arena.sdf',
        ),
        (
            'models/mecanum_b2/model.config',
            'ros2_ws/src/ROBOT_URDF_final_description/models/'
            'mecanum_b2/model.config',
        ),
        (
            'models/mecanum_b2/model.sdf',
            'ros2_ws/src/ROBOT_URDF_final_description/models/'
            'mecanum_b2/model.sdf',
        ),
        (
            'models/b2_contact_probe/model.config',
            'ros2_ws/src/ROBOT_URDF_final_description/models/'
            'b2_contact_probe/model.config',
        ),
        (
            'models/b2_contact_probe/model.sdf',
            'ros2_ws/src/ROBOT_URDF_final_description/models/'
            'b2_contact_probe/model.sdf',
        ),
        (
            'urdf/mecanum_b2_static.urdf',
            'ros2_ws/src/ROBOT_URDF_final_description/urdf/'
            'mecanum_b2_static.urdf',
        ),
        (
            'manifests/b2/asset_manifest.json',
            'artifacts/simulation/roadmap_b_b2/asset_manifest.json',
        ),
    )
    for installed_rel, source_rel in assets:
        installed = share / installed_rel
        source = repo_root / source_rel
        assert installed.resolve().is_relative_to(base)
        assert installed.is_file() and source.is_file()
        assert installed.read_bytes() == source.read_bytes()


def test_production_binder_semantically_validates_b2_asset_sources():
    """The binder derives registry facts from source assets."""
    from mecanum_nav_rl.simulation.training_asset_binding import (
        validate_b2_asset_sources,
    )

    facts = validate_b2_asset_sources(_ROOT)
    assert facts['world_name'] == 'b2_training_arena'
    assert len(facts['collision_registry']) == 5
    assert {item['collision'] for item in facts['collision_registry']} == {
        (
            'b2_training_arena::mecanum_b2::base_link::'
            's3_d3_base_contact_collision'
        ),
        'b2_training_arena::mecanum_b2::Wheel_LF_1::Wheel_LF_1_collision',
        'b2_training_arena::mecanum_b2::Wheel_RF_1::Wheel_RF_1_collision',
        'b2_training_arena::mecanum_b2::Wheel_RB_1::Wheel_RB_1_collision',
        'b2_training_arena::mecanum_b2::Wheel_LB_1::Wheel_LB_1_collision',
    }


def test_arena_has_visual_directional_light_without_physics_changes():
    """Nguồn sáng giúp đọc scene; không thêm model hoặc collider."""
    world = ET.parse(_ROOT/'worlds/b2_training_arena.sdf').getroot().find('world')
    light = world.find("light[@name='b2_scene_sun'][@type='directional']")
    assert light is not None
    assert light.findtext('diffuse') == '1 1 1 1'
    assert light.findtext('direction') == '-0.5 0.1 -0.9'
    assert world.findtext('physics/max_step_size') == '0.01'
    assert {model.attrib['name'] for model in world.findall('model')} == {
        'ground_plane', 'arena_walls', 'obstacle_0',
    }


def test_static_arena_visuals_have_nonblack_diffuse_material():
    """Không phụ thuộc diffuse mặc định bằng không của SDFormat."""
    world = ET.parse(_ROOT/'worlds/b2_training_arena.sdf').getroot().find('world')
    visuals = world.findall('model/link/visual')
    assert len(visuals) == 6
    for visual in visuals:
        diffuse = [float(v) for v in visual.findtext('material/diffuse').split()]
        assert max(diffuse[:3]) > 0
