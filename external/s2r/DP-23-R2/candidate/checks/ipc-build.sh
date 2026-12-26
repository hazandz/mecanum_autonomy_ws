set -eo pipefail
mkdir "$1"
sed -e '/using S=std::string;/a inline S test_partition;' -e 's|return "/dp15_[^"]*"|return "/"+test_partition|' -e 's/return "bridge"/return "dp17_bridge"/' checks/include/mock.hpp >"$1/mock.hpp"
g++ -std=c++20 -O1 -Wall -Wextra -pthread -I"$1" -Ichecks/include -shared -fPIC checks/ipc.cpp -o "$1/ipc.so"
readelf -d "$1/ipc.so"|grep NEEDED
