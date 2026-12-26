set -euxo pipefail
r=/opt/ros/jazzy
paths=$r/lib
for dir in "$r"/opt/*/lib;do paths+=":$dir";done
g++ -std=c++17 -O1 -Wall -Wextra -isystem "$r/opt/gz_transport_vendor/include/gz/transport13" partition/name.cpp "$(readlink -f "$LIB")" -Wl,--disable-new-dtags,-rpath,"$paths" -o partition/name
sha256sum partition/name.cpp partition/name "$(readlink -f "$LIB")"
readelf -d partition/name
nm -DC partition/name
