set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p build
v=${TEST_ID:?}
r=/opt/ros/jazzy
inc=()
for p in "$r"/include/* "$r"/opt/gz_{msgs,transport,utils,math}_vendor/include/gz/*;do
 if test -d "$p"; then inc+=("-isystem" "$p"); fi
done
libs=()
paths="$r/lib"
for p in "$r"/opt/gz_*_vendor/lib; do paths+=":$p"; done
export LD_LIBRARY_PATH="$paths"
for p in ${paths//:/ };do libs+=("-L$p");done
libs+=("-Wl,--disable-new-dtags,-rpath,$paths" -lsensor_msgs__rosidl_typesupport_fastrtps_cpp -lfastcdr -lgz-msgs10 -lprotobuf -lcrypto)
g++ --version
protoc --version
python3 -I -B --version
ls "$r"/lib/libfastcdr.so.* "$r"/opt/gz_{msgs,transport}_vendor/lib/libgz*.so.*
set -x
for t in "$@";do
 timeout 100s g++ -DVERSION=\"$v\" -std=c++20 -O0 -pthread -Wall -Wextra "${inc[@]}" "src/$t.cpp" -o "build/$t" "${libs[@]}" -lrclcpp -lrcl -lrmw -lrcutils -ltracetools -lgz-transport13 -lrosidl_typesupport_cpp
 readelf -d "build/$t" | grep NEEDED
done
