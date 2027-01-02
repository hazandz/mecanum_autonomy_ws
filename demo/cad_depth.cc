// Chiếu trực giao theo -Z. Tọa độ đầu vào theo mét trong base_link.
// Ghi độ cao bề mặt gần mắt nhất và độ sáng, không dùng lưới va chạm.
#include <algorithm>
#include <cmath>
#include <string>
#include <cstdio>
#include <vector>

struct Point { float x, y, z; };
struct Pixel { float z = -1, grey = 0; };

int main(int argc, char **argv) {
    if (argc != 3) return 1;
    const int n = std::stoi(argv[1]);
    const float scale = n / std::stof(argv[2]);
    std::vector<Pixel> pixels(n*n);
    Point tri[3];
    float grey;
    while (std::fread(&grey, sizeof grey, 1, stdin)) {
        if (std::fread(tri, sizeof(Point), 3, stdin) != 3) return 2;
        for (auto &p : tri) {
            p.x = (n-1)*0.5f + p.x*scale;
            p.y = (n-1)*0.5f - p.y*scale;
        }
        auto [a,b,c] = tri;
        const float dx=b.x-a.x, dy=b.y-a.y, ex=c.x-a.x, ey=c.y-a.y;
        const float det=dx*ey-dy*ex;
        if (std::abs(det)<1e-8f) continue;
        const int left=std::ceil(std::min({a.x,b.x,c.x}));
        const int top=std::ceil(std::min({a.y,b.y,c.y}));
        const int right=std::floor(std::max({a.x,b.x,c.x}));
        const int bottom=std::floor(std::max({a.y,b.y,c.y}));
        if (left<0 || right>=n || top<0 || bottom>=n) return 3;
        for (int y=top; y<=bottom; ++y) {
            for (int x=left; x<=right; ++x) {
                const float u=((x-a.x)*ey-(y-a.y)*ex)/det;
                const float v=((y-a.y)*dx-(x-a.x)*dy)/det;
                if (u<0 || v<0 || u+v>1) continue;
                const float z=a.z+u*(b.z-a.z)+v*(c.z-a.z);
                Pixel &p=pixels[y*n+x];
                if (z>p.z) p={z,grey};
            }
        }
    }
    return std::fwrite(pixels.data(),sizeof(Pixel),pixels.size(),stdout)==pixels.size()?0:4;
}
