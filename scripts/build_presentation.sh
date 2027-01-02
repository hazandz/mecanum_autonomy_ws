#!/bin/bash
# Biên dịch ngoại tuyến, không mở GUI, server hoặc phiên.
set -eo pipefail
cd "$(dirname "$0")/.."
out=$(realpath -m "${1:?Cần thư mục mới cho hai binary}")
mkdir "$out"
source /opt/ros/jazzy/setup.bash
export PKG_CONFIG_PATH=$(find /opt/ros/jazzy/opt -type d -name pkgconfig -printf "%p:")
sed 's/std::string(part).rfind("b23-lite-b2edc5a8-",0)!=0/std::string(part).rfind("pf03-",0)!=0/' research/gazebo_lite/native/StopAtPause.cc |
    g++ -std=c++17 -O0 -g0 -fPIC -shared -Wl,-z,defs -x c++ - -o "$out/StopAtPause.so" $(pkg-config --cflags --libs gz-sim8 gz-plugin2-register gz-common5-events)
g++ -std=c++17 -O0 -g0 -fPIC -DPRESENTATION -DPF_CONFIG='"../presentation.config"' \
    -DPF_SHA="\"$(sha256sum demo/presentation.config | cut -d' ' -f1)\"" demo/view.cc -o "$out/view" $(pkg-config --cflags --libs gz-gui8 gz-rendering8)
sha256sum "$out"/{view,StopAtPause.so}
