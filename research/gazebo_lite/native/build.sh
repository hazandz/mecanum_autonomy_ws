#!/usr/bin/env bash
# Chỉ biên dịch thư viện, không khởi tạo Gazebo.
set -eo pipefail
mkdir -p "${1:?Cần đường dẫn thư mục build}"
out=$(realpath "$1")
cd "$(dirname "$0")"
source /opt/ros/jazzy/setup.bash
export PKG_CONFIG_PATH=$(find /opt/ros/jazzy/opt -type d -name pkgconfig -printf "%p:")
for plugin in Direct ContactTrace MecanumDrive VelocityControl Fresh Monitor StopAtPause; do
    deps=(gz-sim8 gz-plugin2-register gz-common5-events)
    flags=(-O0)
    libs=()
    if [[ "$plugin" == Direct ]]; then
        deps+=(gz-transport13 gz-msgs10 gz-rendering8-ogre2 OGRE-Next gz-common5-graphics)
        flags=(-O2 -I/usr/include/vtk-9.1)
        libs=(-lvtkCommonDataModel-9.1 -lvtkCommonCore-9.1)
    fi
    echo "$plugin"
    options=$(pkg-config --cflags --libs "${deps[@]}")
    g++ -std=c++17 -g0 -fPIC -shared -Wl,-z,defs "${flags[@]}" "$plugin.cc" -o "$out/$plugin.so" $options "${libs[@]}"
done
