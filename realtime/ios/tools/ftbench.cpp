// Test harness: raw BGR frames on stdin -> trail JSON, to compare the C++
// core with the Python tracker on the same clips.
//   python3 ftpipe.py clip.mp4 | ./ftbench W H FPS FIRST_SEQ model.json out.json
#include "../FingaTracer/Core/FingaCore.hpp"
#include <chrono>
#include <cstdlib>
#include <cstdio>
#include <fstream>
#include <sstream>
#include <vector>
using namespace finga;
int main(int argc, char** argv) {
    if (argc < 7) { fprintf(stderr, "usage\n"); return 1; }
    int W = atoi(argv[1]), H = atoi(argv[2]); double fps = atof(argv[3]); long long seq = atoll(argv[4]);
    std::ifstream mf(argv[5]); std::stringstream ss; ss << mf.rdbuf();
    FingaCore core(W, H, fps);
    std::string err;
    if (!core.loadModel(ss.str(), &err)) { fprintf(stderr, "model: %s\n", err.c_str()); return 1; }
    // FT_SET="pMin=0.4,pTrack=0.8": try other tracker settings
    if (const char* e = getenv("FT_SET")) {
        std::stringstream es(e); std::string kv;
        while (std::getline(es, kv, ',')) {
            size_t q = kv.find('=');
            if (q == std::string::npos || !core.setParam(kv.substr(0, q), atof(kv.c_str() + q + 1))) { fprintf(stderr, "bad setting %s\n", kv.c_str()); return 1; }
        }
    }
    std::vector<uint8_t> buf((size_t)W * H * 3);
    // FT_BGRA=1: feed the core padded BGRA rows, as an iPhone camera does
    bool bgra = getenv("FT_BGRA") != nullptr;
    int st4 = (W * 4 + 63) / 64 * 64 + 64;
    std::vector<uint8_t> b4(bgra ? (size_t)st4 * H : 0, 255);
    double tot = 0, mx = 0; int n = 0;
    while (fread(buf.data(), 1, buf.size(), stdin) == buf.size()) {
        auto t0 = std::chrono::steady_clock::now();
        if (bgra) {
            for (int y = 0; y < H; y++)
                for (int x = 0; x < W; x++)
                    for (int c = 0; c < 3; c++) b4[(size_t)y * st4 + x * 4 + c] = buf[((size_t)y * W + x) * 3 + c];
        }
        if (bgra) core.process(b4.data(), st4, 4, seq++);
        else core.process(buf.data(), W * 3, 3, seq++);
        double ms = std::chrono::duration<double, std::milli>(std::chrono::steady_clock::now() - t0).count();
        tot += ms; mx = std::max(mx, ms); n++;
    }
    core.finish(seq - 1);
#ifdef FT_PROFILE
    { extern double prof[4]; } 
#endif
    FILE* f = fopen(argv[6], "w");
    fprintf(f, "{\"frames\": %d, \"mean_ms\": %.2f, \"max_ms\": %.2f, \"trail\": [", n, n ? tot / n : 0, mx);
    bool firstSeg = true;
    for (auto& shot : core.allShots()) for (auto& seg : shot) {
        fprintf(f, "%s[", firstSeg ? "" : ","); firstSeg = false;
        for (size_t i = 0; i < seg.size(); i++) fprintf(f, "%s[%lld,%.1f,%.1f]", i ? "," : "", (long long)seg[i].seq, seg[i].x, seg[i].y);
        fprintf(f, "]");
    }
    fprintf(f, "], \"events\": [");
    for (size_t i = 0; i < core.events().size(); i++) fprintf(f, "%s[%lld,\"%s\"]", i ? "," : "", (long long)core.events()[i].first, core.events()[i].second.c_str());
    fprintf(f, "]}\n"); fclose(f);
    fprintf(stderr, "frames %d mean %.2f ms max %.2f ms\n", n, n ? tot / n : 0, mx);
    return 0;
}
