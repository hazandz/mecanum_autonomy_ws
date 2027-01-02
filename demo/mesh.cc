// Bộ đệm chiều sâu trực giao, dùng lại định dạng tam giác của build_cad.py.
#include <algorithm>
#include <cmath>
#include <cstdint>
#include <vector>

struct Point { float x, y, z; };

extern "C" void raster(const float *mesh, int count, const float *m,
                       int n, float scale, uint32_t *out) {
    std::vector<float> depth(n*n, -1.f);
    for (int i=0; i<count; ++i, mesh+=10) {
        Point p[3];
        for (int k=0; k<3; ++k) {
            const float *v = mesh+1+3*k;
            auto dot = [&](int j) {
                return v[0]*m[j]+v[1]*m[j+1]+v[2]*m[j+2];
            };
            p[k] = {(n-1)*.5f+scale*dot(0), (n-1)*.5f-scale*dot(3), dot(6)};
        }
        auto [a,b,c] = p;
        float dx=b.x-a.x, dy=b.y-a.y, ex=c.x-a.x, ey=c.y-a.y;
        float det=dx*ey-dy*ex;
        if (std::abs(det)<1e-8f) continue;
        int left=std::max(0, int(std::ceil(std::min({a.x,b.x,c.x}))));
        int top=std::max(0, int(std::ceil(std::min({a.y,b.y,c.y}))));
        int right=std::min(n-1, int(std::floor(std::max({a.x,b.x,c.x}))));
        int bottom=std::min(n-1, int(std::floor(std::max({a.y,b.y,c.y}))));
        for (int y=top; y<=bottom; ++y) {
            for (int x=left; x<=right; ++x) {
                float u=((x-a.x)*ey-(y-a.y)*ex)/det;
                float v=((y-a.y)*dx-(x-a.x)*dy)/det;
                if (u<0 || v<0 || u+v>1) continue;
                float z=a.z+u*(b.z-a.z)+v*(c.z-a.z);
                int j=y*n+x;
                if (z>depth[j]) {
                    depth[j]=z;
                    uint32_t g=std::clamp(int(mesh[0]*255),0,245);
                    out[j]=0xff000000u | ((g*95/100)<<16) | (g<<8) | (g*104/100);
                }
            }
        }
    }
}
