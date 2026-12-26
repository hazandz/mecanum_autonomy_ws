from setuptools import find_packages, setup


package_name = 'mecanum_nav_rl'


_V3_CONFIG_DATA_FILES = [
    (
        'share/mecanum_nav_rl/config/v3',
        [
            'config/v3/base.yaml',
            'config/v3/topics.yaml',
            'config/v3/qos.yaml',
            'config/v3/frames.yaml',
            'config/v3/acceptance.yaml',
            'config/v3/measurements.yaml',
            'config/v3/sim_train_local_training.yaml',
        ],
    ),
    (
        'share/mecanum_nav_rl/config/v3/profiles',
        [
            'config/v3/profiles/sim_train.yaml',
            'config/v3/profiles/sim_eval.yaml',
            'config/v3/profiles/deploy_sim.yaml',
            'config/v3/profiles/deploy_real.yaml',
        ],
    ),
    (
        'share/mecanum_nav_rl/config/v3/modes',
        [
            'config/v3/modes/local_training.yaml',
            'config/v3/modes/mapping.yaml',
            'config/v3/modes/nav2_baseline.yaml',
            'config/v3/modes/hybrid_ai_local.yaml',
        ],
    ),
    (
        'share/mecanum_nav_rl/config/v3/local_training',
        [
            'config/v3/local_training/base.yaml',
            'config/v3/local_training/frames.yaml',
            'config/v3/local_training/topics_qos.yaml',
            'config/v3/local_training/state_localization.yaml',
            'config/v3/local_training/system_contracts.yaml',
        ],
    ),
    (
        'share/mecanum_nav_rl/config/v3/algorithms',
        ['config/v3/algorithms/ppo.yaml'],
    ),
    (
        'share/mecanum_nav_rl/config/v3/resolved',
        [
            'config/v3/resolved/sim_eval_nav2_baseline.resolved.json',
            'config/v3/resolved/sim_train_local_training_soak.resolved.json',
            'config/v3/resolved/sim_train_local_training_goal_settle.'
            'resolved.json',
            'config/v3/resolved/sim_train_local_training_contact.'
            'resolved.json',
        ],
    ),
    (
        'share/mecanum_nav_rl/config/v3',
        ['config/v3/step07_research_acceptance.yaml'],
    ),
    (
        'share/mecanum_nav_rl/config/safety',
        ['config/safety/sim_eval_nav2_baseline_safety.yaml'],
    ),
]


setup(
    name=package_name,
    version='0.1.0',

    packages=find_packages(
        exclude=[
            'test',
            'test.*',
        ]
    ),

    data_files=[
        (
            'share/ament_index/resource_index/packages',
            ['resource/' + package_name],
        ),
        (
            'share/' + package_name,
            ['package.xml'],
        ),
        *_V3_CONFIG_DATA_FILES,
        (
            'share/mecanum_nav_rl/scenarios/local_training',
            [
                'scenarios/local_training/B2_SOAK_V1.json',
                'scenarios/local_training/B2_GOAL_SETTLE_V1.json',
                'scenarios/local_training/B2_CONTACT_V1.json',
            ],
        ),
    ],

    install_requires=[
        'setuptools',
        'pydantic==2.10.6',
    ],

    zip_safe=True,

    maintainer='Ha Van Vu',
    maintainer_email='maintainer@example.invalid',

    description=(
        'ROS 2 package for Mecanum navigation using deep reinforcement '
        'learning, simulation, evaluation, deployment, and runtime safety.'
    ),

    license='Apache-2.0',

    tests_require=[
        'pytest',
    ],

    entry_points={
        'console_scripts': [
            'b23_campaign=mecanum_nav_rl.runtime_simulation.b23_runner:main',
            'safety_lifecycle='
            'mecanum_nav_rl.runtime_safety.safety_lifecycle_node:main',
            'safety_supervisor='
            'mecanum_nav_rl.runtime_safety.safety_supervisor_node:main',
            'final_twist_publisher='
            'mecanum_nav_rl.runtime_safety.final_twist_publisher_node:main',
        ],
    },
)
