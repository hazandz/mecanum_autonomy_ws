set -euo pipefail
r=/opt/ros/jazzy
out=$1
mkdir "$out"
opts=(-std=c++20 -O1 -g0 -Wall -Wextra -fPIC -pthread)
for i in "$r"/include/* "$r"/opt/*/include/gz/* /usr/include/eigen3; do
 if test -d "$i";then opts+=(-isystem "$i");fi
done
paths="$r/lib"
for p in "$r"/opt/*/lib;do paths+=":$p";done
for p in ${paths//:/ };do opts+=("-L$p");done
opts+=(-Wl,-z,defs,--disable-new-dtags,-rpath,"$paths")
set -x
for name in host probe ingress; do
 g++ "${opts[@]}" -shared "src/$name.cpp" -o "$out/lib$name.so" -Wl,--as-needed -lgz-sim8 -lgz-plugin2 -lsdformat14 -lgz-transport13 -lgz-msgs10 -lgz-math7 -lgz-utils2 -lgz-common5 -lprotobuf -lrclcpp -lrcl -lrmw -lsensor_msgs__rosidl_typesupport_cpp -lrosgraph_msgs__rosidl_typesupport_cpp -lrcutils -lrosidl_runtime_c -llibstatistics_collector -ltracetools -lstatistics_msgs__rosidl_typesupport_cpp -lros_gz_bridge
 readelf -d "$out/lib$name.so"
 nm -DC "$out/lib$name.so" > "$out/$name.symbols"
done
