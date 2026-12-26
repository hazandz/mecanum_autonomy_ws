set -euo pipefail
umask 077
b=baseline/src
out=$1
mkdir "$out"
{
 sed -n '2,45p;61p' "$b/wire.hpp"
 sed -n '3,25p' "$b/mock.cpp"
 sed -n '2,5p' "$b/checks.cpp"
 echo 'struct Matcher {long long begin=0;'
 sed -n '284,299p' "$b/wire.hpp"
 echo '};'
 echo 'void regression(){Matcher a;'
 sed -n '52,69p' "$b/checks.cpp"
 cat src/synthetic.cpp
} >"$out/synthetic.cpp"
r=/opt/ros/jazzy
inc=()
for p in "$r"/include/* "$r"/opt/gz_{msgs,utils,math}_vendor/include/gz/*; do
 if test -d "$p"; then inc+=("-isystem" "$p"); fi
done
paths="$r/lib"
for p in "$r"/opt/gz_{msgs,utils,math}_vendor/lib; do paths+=":$p"; done
libs=()
for p in ${paths//:/ };do libs+=("-L$p");done
g++ -std=c++20 -O1 -Wall -Wextra "${inc[@]}" "$out/synthetic.cpp" -o "$out/generate" "${libs[@]}" "-Wl,--disable-new-dtags,-rpath,$paths" -lsensor_msgs__rosidl_typesupport_fastrtps_cpp -lfastcdr -lgz-msgs10 -lprotobuf
readelf -d "$out/generate" | grep NEEDED
