// Finga Tracer Live core: see FingaCore.hpp. Port of realtime/fingatracer_live.
#include "FingaCore.hpp"

#include <algorithm>
#include <array>
#include <cmath>
#include <cstdlib>
#include <cstring>
#include <map>
#include <numeric>

namespace finga {

// ================================================================ small helpers
static inline int clampi(int v, int lo, int hi) { return v < lo ? lo : (v > hi ? hi : v); }

static double median(std::vector<double> v) {
    if (v.empty()) return 0.0;
    size_t n = v.size();
    std::nth_element(v.begin(), v.begin() + n / 2, v.end());
    double hi = v[n / 2];
    if (n % 2) return hi;
    double lo = *std::max_element(v.begin(), v.begin() + n / 2);
    return 0.5 * (lo + hi);
}

static double mean(const std::vector<double>& v) {
    if (v.empty()) return 0.0;
    double s = 0; for (double x : v) s += x;
    return s / v.size();
}

// least-squares polynomial (deg 1 or 2), evaluated at t
struct Poly { double c0 = 0, c1 = 0, c2 = 0, tc = 0; double at(double t) const { t -= tc; return c0 + c1 * t + c2 * t * t; } };

static Poly polyfit(const std::vector<double>& t, const std::vector<double>& y, int deg) {
    Poly p; size_t n = t.size();
    if (n == 0) return p;
    double tc = 0; for (double v : t) tc += v; tc /= n; p.tc = tc;
    if (deg > (int)n - 1) deg = (int)n - 1;
    if (deg <= 0) { double s = 0; for (double v : y) s += v; p.c0 = s / n; return p; }
    double S[5] = {0, 0, 0, 0, 0}, B[3] = {0, 0, 0};
    for (size_t i = 0; i < n; i++) {
        double u = t[i] - tc, pw = 1;
        for (int k = 0; k < 5; k++) { S[k] += pw; pw *= u; }
        B[0] += y[i]; B[1] += y[i] * u; B[2] += y[i] * u * u;
    }
    if (deg == 1) {
        double det = S[0] * S[2] - S[1] * S[1];
        if (std::fabs(det) < 1e-12) { p.c0 = B[0] / S[0]; return p; }
        p.c0 = (B[0] * S[2] - B[1] * S[1]) / det;
        p.c1 = (S[0] * B[1] - S[1] * B[0]) / det;
        return p;
    }
    // 3x3 normal equations
    double A[3][4] = {{S[0], S[1], S[2], B[0]}, {S[1], S[2], S[3], B[1]}, {S[2], S[3], S[4], B[2]}};
    for (int c = 0; c < 3; c++) {
        int piv = c;
        for (int r = c + 1; r < 3; r++) if (std::fabs(A[r][c]) > std::fabs(A[piv][c])) piv = r;
        for (int k = 0; k < 4; k++) std::swap(A[c][k], A[piv][k]);
        if (std::fabs(A[c][c]) < 1e-12) return polyfit(t, y, 1);
        for (int r = 0; r < 3; r++) {
            if (r == c) continue;
            double f = A[r][c] / A[c][c];
            for (int k = c; k < 4; k++) A[r][k] -= f * A[c][k];
        }
    }
    p.c0 = A[0][3] / A[0][0]; p.c1 = A[1][3] / A[1][1]; p.c2 = A[2][3] / A[2][2];
    return p;
}

// ---------------------------------------------------------------- image ops
static Grey toGrey(const uint8_t* px, int stride, int ch, int W, int H) {
    Grey g(W, H);
    for (int y = 0; y < H; y++) {
        const uint8_t* s = px + (size_t)y * stride;
        uint8_t* d = g.row(y);
        for (int x = 0; x < W; x++, s += ch)
            d[x] = (uint8_t)((s[0] * 1868 + s[1] * 9617 + s[2] * 4899 + (1 << 13)) >> 14);
    }
    return g;
}

static Grey areaDown(const Grey& g, int k) {
    if (k == 1) return g;
    Grey o(g.w / k, g.h / k);
    int kk = k * k;
    for (int y = 0; y < o.h; y++) {
        uint8_t* d = o.row(y);
        for (int x = 0; x < o.w; x++) {
            int s = 0;
            for (int j = 0; j < k; j++) {
                const uint8_t* r = g.row(y * k + j) + x * k;
                for (int i = 0; i < k; i++) s += r[i];
            }
            d[x] = (uint8_t)((s + kk / 2) / kk);
        }
    }
    return o;
}

static inline int refl101(int i, int n) {
    if (n == 1) return 0;
    while (i < 0 || i >= n) { if (i < 0) i = -i; if (i >= n) i = 2 * n - 2 - i; }
    return i;
}

static Grey gauss3(const Grey& g) {
    int W = g.w, H = g.h;
    Grey o(W, H);
    if (W < 2 || H < 2) return g;
    std::vector<uint16_t> h((size_t)W * H);
    for (int y = 0; y < H; y++) {
        const uint8_t* r = g.row(y);
        uint16_t* hr = h.data() + (size_t)y * W;
        hr[0] = r[1] + 2 * r[0] + r[1];
        for (int x = 1; x < W - 1; x++) hr[x] = r[x - 1] + 2 * r[x] + r[x + 1];
        hr[W - 1] = r[W - 2] + 2 * r[W - 1] + r[W - 2];
    }
    for (int y = 0; y < H; y++) {
        const uint16_t* a = h.data() + (size_t)refl101(y - 1, H) * W;
        const uint16_t* b = h.data() + (size_t)y * W;
        const uint16_t* c = h.data() + (size_t)refl101(y + 1, H) * W;
        uint8_t* d = o.row(y);
        for (int x = 0; x < W; x++) d[x] = (uint8_t)((a[x] + 2 * b[x] + c[x] + 8) >> 4);
    }
    return o;
}

static Grey gaussSigma(const Grey& g, double sigma) {
    int ks = ((int)std::lround(sigma * 3 * 2 + 1)) | 1;
    int r = ks / 2, W = g.w, H = g.h;
    std::vector<float> kern(ks);
    double sum = 0;
    for (int i = 0; i < ks; i++) { double x = i - r; kern[i] = (float)std::exp(-x * x / (2 * sigma * sigma)); sum += kern[i]; }
    for (auto& v : kern) v = (float)(v / sum);
    std::vector<float> tmp((size_t)W * H), pad(W + 2 * r);
    for (int y = 0; y < H; y++) {
        const uint8_t* row = g.row(y);
        for (int x = 0; x < W + 2 * r; x++) pad[x] = row[refl101(x - r, W)];
        float* t = tmp.data() + (size_t)y * W;
        std::fill(t, t + W, 0.f);
        { const float* p = pad.data() + r; float kv = kern[r]; for (int x = 0; x < W; x++) t[x] = kv * p[x]; }
        for (int i = 0; i < r; i++) {
            float kv = kern[i]; const float* p = pad.data() + i; const float* q = pad.data() + ks - 1 - i;
            for (int x = 0; x < W; x++) t[x] += kv * (p[x] + q[x]);
        }
    }
    Grey o(W, H);
    std::vector<float> acc(W);
    for (int y = 0; y < H; y++) {
        { float kv = kern[r]; const float* t = tmp.data() + (size_t)y * W; for (int x = 0; x < W; x++) acc[x] = kv * t[x]; }
        for (int i = 0; i < r; i++) {
            float kv = kern[i];
            const float* t = tmp.data() + (size_t)refl101(y + i - r, H) * W;
            const float* u = tmp.data() + (size_t)refl101(y + r - i, H) * W;
            for (int x = 0; x < W; x++) acc[x] += kv * (t[x] + u[x]);
        }
        uint8_t* d = o.row(y);
        for (int x = 0; x < W; x++) { int v = (int)(acc[x] + 0.5f); d[x] = (uint8_t)clampi(v, 0, 255); }
    }
    return o;
}

static const int* satLut() {   // 255/max(m,1) in 16.16 fixed point
    static int lut[256];
    static bool init = false;
    if (!init) { for (int m = 0; m < 256; m++) lut[m] = (int)std::lround(255.0 * 65536.0 / std::max(m, 1)); init = true; }
    return lut;
}

// saturation x255 of BGR(A) pixels, area-shrunk by k first (as resize then crop)
static Grey satMap(const uint8_t* px, int stride, int ch, int W, int H, int k) {
    int ow = W / k, oh = H / k, kk = k * k;
    Grey o(ow, oh);
    for (int y = 0; y < oh; y++) {
        uint8_t* d = o.row(y);
        for (int x = 0; x < ow; x++) {
            int c[3] = {0, 0, 0};
            for (int j = 0; j < k; j++) {
                const uint8_t* s = px + (size_t)(y * k + j) * stride + (size_t)x * k * ch;
                for (int i = 0; i < k; i++, s += ch) { c[0] += s[0]; c[1] += s[1]; c[2] += s[2]; }
            }
            int v[3];
            for (int q = 0; q < 3; q++) v[q] = (k == 1) ? c[q] : (c[q] + kk / 2) / kk;
            int mx = std::max(v[0], std::max(v[1], v[2])), mn = std::min(v[0], std::min(v[1], v[2]));
            d[x] = (uint8_t)(((mx - mn) * satLut()[mx] + (1 << 15)) >> 16);
        }
    }
    return o;
}

// area resize of a 0/255 mask to (ow, oh), result 0..1 floats
struct AreaTab { int src; float w; };
static std::vector<std::vector<AreaTab>> areaTab(int n, int on) {
    double sc = (double)n / on;
    std::vector<std::vector<AreaTab>> t(on);
    for (int d = 0; d < on; d++) {
        double a = d * sc, b = (d + 1) * sc;
        int i0 = (int)std::floor(a), i1 = std::min(n, (int)std::ceil(b));
        for (int i = i0; i < i1; i++) {
            double w = std::min(b, (double)(i + 1)) - std::max(a, (double)i);
            if (w > 1e-9) t[d].push_back({i, (float)(w / sc)});
        }
    }
    return t;
}
static FloatImg areaResizeF(const Grey& g, int ow, int oh) {
    static thread_local int cw = -1, ch = -1, cow = -1, coh = -1;
    static thread_local std::vector<std::vector<AreaTab>> tx, ty;
    if (cw != g.w || ch != g.h || cow != ow || coh != oh) { tx = areaTab(g.w, ow); ty = areaTab(g.h, oh); cw = g.w; ch = g.h; cow = ow; coh = oh; }
    FloatImg o(ow, oh);
    std::vector<float> colsum(g.w);
    for (int y = 0; y < oh; y++) {
        std::fill(colsum.begin(), colsum.end(), 0.f);
        for (const AreaTab& a : ty[y]) { const uint8_t* r = g.row(a.src); for (int x = 0; x < g.w; x++) colsum[x] += a.w * r[x]; }
        for (int x = 0; x < ow; x++) {
            float v = 0;
            for (const AreaTab& b : tx[x]) v += b.w * colsum[b.src];
            o.d[(size_t)y * ow + x] = v / 255.f;
        }
    }
    return o;
}

static FloatImg dilateF(const FloatImg& f) {
    FloatImg o(f.w, f.h);
    for (int y = 0; y < f.h; y++)
        for (int x = 0; x < f.w; x++) {
            float m = f.at(x, y);
            for (int j = -1; j <= 1; j++) for (int i = -1; i <= 1; i++) {
                int xx = x + i, yy = y + j;
                if (xx >= 0 && yy >= 0 && xx < f.w && yy < f.h) m = std::max(m, f.at(xx, yy));
            }
            o.d[(size_t)y * f.w + x] = m;
        }
    return o;
}

static Grey dilate3(const Grey& g) {
    Grey t(g.w, g.h), o(g.w, g.h);
    for (int y = 0; y < g.h; y++) {
        const uint8_t* r = g.row(y); uint8_t* d = t.row(y);
        for (int x = 0; x < g.w; x++) {
            uint8_t m = r[x];
            if (x > 0) m = std::max(m, r[x - 1]);
            if (x + 1 < g.w) m = std::max(m, r[x + 1]);
            d[x] = m;
        }
    }
    for (int y = 0; y < g.h; y++) {
        uint8_t* d = o.row(y);
        const uint8_t* a = t.row(y);
        const uint8_t* b = y > 0 ? t.row(y - 1) : nullptr;
        const uint8_t* c = y + 1 < g.h ? t.row(y + 1) : nullptr;
        for (int x = 0; x < g.w; x++) {
            uint8_t m = a[x];
            if (b) m = std::max(m, b[x]);
            if (c) m = std::max(m, c[x]);
            d[x] = m;
        }
    }
    return o;
}

struct CCStat { int left, top, width, height, area; double cx, cy; };

// 8-connected components of non-zero pixels; label 0 = background.
// Labels are numbered in raster order of each component's first pixel.
static std::vector<CCStat> components(const Grey& bw, std::vector<int>& lab) {
    int W = bw.w, H = bw.h;
    lab.assign((size_t)W * H, 0);
    std::vector<int> parent(1, 0);
    auto find = [&](int a) { while (parent[a] != a) { parent[a] = parent[parent[a]]; a = parent[a]; } return a; };
    auto unite = [&](int a, int b) { a = find(a); b = find(b); if (a != b) { if (a < b) parent[b] = a; else parent[a] = b; } };
    for (int y = 0; y < H; y++) {
        const uint8_t* r = bw.row(y);
        int* L = lab.data() + (size_t)y * W;
        int* U = y > 0 ? lab.data() + (size_t)(y - 1) * W : nullptr;
        for (int x = 0; x < W; x++) {
            if (!r[x]) continue;
            int nb[4], nn = 0;
            if (x > 0 && L[x - 1]) nb[nn++] = L[x - 1];
            if (U) {
                if (x > 0 && U[x - 1]) nb[nn++] = U[x - 1];
                if (U[x]) nb[nn++] = U[x];
                if (x + 1 < W && U[x + 1]) nb[nn++] = U[x + 1];
            }
            if (!nn) { int id = (int)parent.size(); parent.push_back(id); L[x] = id; }
            else {
                int m = nb[0];
                for (int i = 1; i < nn; i++) m = std::min(m, nb[i]);
                L[x] = m;
                for (int i = 0; i < nn; i++) unite(m, nb[i]);
            }
        }
    }
    std::vector<int> remap(parent.size(), 0);
    std::vector<CCStat> st(1, CCStat{0, 0, W, H, 0, 0, 0});
    std::vector<int> x1s(1), y1s(1);
    std::vector<double> sx(1), sy(1);
    for (int y = 0; y < H; y++) {
        int* L = lab.data() + (size_t)y * W;
        for (int x = 0; x < W; x++) {
            if (!L[x]) continue;
            int root = find(L[x]);
            int id = remap[root];
            if (!id) {
                id = (int)st.size(); remap[root] = id;
                st.push_back(CCStat{x, y, 0, 0, 0, 0, 0}); x1s.push_back(x); y1s.push_back(y); sx.push_back(0); sy.push_back(0);
            }
            L[x] = id;
            CCStat& s = st[id];
            s.area++; sx[id] += x; sy[id] += y;
            if (x < s.left) s.left = x;
            if (x > x1s[id]) x1s[id] = x;
            if (y > y1s[id]) y1s[id] = y;
        }
    }
    for (size_t i = 1; i < st.size(); i++) {
        st[i].width = x1s[i] - st[i].left + 1; st[i].height = y1s[i] - st[i].top + 1;
        st[i].cx = sx[i] / st[i].area; st[i].cy = sy[i] / st[i].area;
    }
    return st;
}

// ================================================================ tiny JSON (model files)
namespace {
struct JV {
    enum T { NUL, NUM, BOOL, STR, ARR, OBJ } t = NUL;
    double n = 0; bool b = false; std::string s;
    std::vector<JV> a; std::vector<std::pair<std::string, JV>> o;
    const JV* get(const char* k) const { for (auto& kv : o) if (kv.first == k) return &kv.second; return nullptr; }
};
struct JP {
    const char* p; const char* e; bool bad = false;
    void ws() { while (p < e && (*p == ' ' || *p == '\n' || *p == '\r' || *p == '\t')) p++; }
    JV val() {
        ws(); JV v;
        if (p >= e) { bad = true; return v; }
        if (*p == '{') {
            v.t = JV::OBJ; p++; ws();
            if (p < e && *p == '}') { p++; return v; }
            while (!bad) {
                ws(); JV k = val(); if (k.t != JV::STR) { bad = true; break; }
                ws(); if (p >= e || *p != ':') { bad = true; break; } p++;
                v.o.emplace_back(k.s, val()); ws();
                if (p < e && *p == ',') { p++; continue; }
                if (p < e && *p == '}') { p++; break; }
                bad = true;
            }
        } else if (*p == '[') {
            v.t = JV::ARR; p++; ws();
            if (p < e && *p == ']') { p++; return v; }
            while (!bad) {
                v.a.push_back(val()); ws();
                if (p < e && *p == ',') { p++; continue; }
                if (p < e && *p == ']') { p++; break; }
                bad = true;
            }
        } else if (*p == '"') {
            v.t = JV::STR; p++;
            while (p < e && *p != '"') { if (*p == '\\' && p + 1 < e) { p++; } v.s += *p++; }
            if (p < e) p++; else bad = true;
        } else if (!strncmp(p, "true", 4)) { v.t = JV::BOOL; v.b = true; p += 4; }
        else if (!strncmp(p, "false", 5)) { v.t = JV::BOOL; v.b = false; p += 5; }
        else if (!strncmp(p, "null", 4)) { v.t = JV::NUL; p += 4; }
        else {
            char* end = nullptr; v.t = JV::NUM; v.n = std::strtod(p, &end);
            if (end == p) bad = true; else p = end;
        }
        return v;
    }
};
}  // namespace

static bool b64floats(const std::string& s, std::vector<float>& out) {
    std::vector<uint8_t> d; d.reserve(s.size() * 3 / 4);
    uint32_t acc = 0; int bits = 0;
    for (char c : s) {
        int v;
        if (c >= 'A' && c <= 'Z') v = c - 'A';
        else if (c >= 'a' && c <= 'z') v = c - 'a' + 26;
        else if (c >= '0' && c <= '9') v = c - '0' + 52;
        else if (c == '+') v = 62;
        else if (c == '/') v = 63;
        else if (c == '=') break;
        else return false;
        acc = (acc << 6) | (uint32_t)v; bits += 6;
        if (bits >= 8) { bits -= 8; d.push_back((uint8_t)(acc >> bits)); }
    }
    if (d.size() % 4) return false;
    out.resize(d.size() / 4);
    memcpy(out.data(), d.data(), d.size());      // little-endian, as on every iPhone
    return true;
}

bool BallModel::load(const std::string& json, std::string* err) {
    JP jp{json.data(), json.data() + json.size()};
    JV root = jp.val();
    auto fail = [&](const char* m) { if (err) *err = m; return false; };
    if (jp.bad || root.t != JV::OBJ) return fail("not a JSON object");
    const JV* ty = root.get("type");
    if (ty && ty->s == "patchnet") {
        const JV* ver = root.get("version"); const JV* sz = root.get("size");
        if (!ver || ver->n != 1 || !sz || sz->n != PS) return fail("this training needs a newer version of the app");
        const JV* W = root.get("weights"); const JV* Fs = root.get("feats");
        if (!W || !Fs || Fs->t != JV::ARR) return fail("training file is incomplete");
        std::vector<int> nf;
        for (const JV& v : Fs->a) { if (v.n < 0 || v.n > 11) return fail("bad feature list"); nf.push_back((int)v.n); }
        auto grab = [&](const std::string& n, std::vector<float>& o, std::vector<int>& shape) {
            const JV* e = W->get(n.c_str()); if (!e) return false;
            const JV* sh = e->get("shape"); const JV* da = e->get("data");
            if (!sh || !da || !b64floats(da->s, o)) return false;
            size_t tot = 1; shape.clear();
            for (const JV& v : sh->a) { if (v.n < 1 || v.n > 4096) return false; shape.push_back((int)v.n); tot *= (size_t)v.n; }
            return tot == o.size();
        };
        Conv cv[3]; Dense dn[2]; int ch = 4;
        for (int i = 0; i < 3; i++) {
            std::vector<float> w; std::vector<int> sh, sb; std::string n = "c" + std::to_string(i + 1);
            if (!grab(n + ".weight", w, sh) || !grab(n + ".bias", cv[i].b, sb) || sh.size() != 4 ||
                sh[1] != ch || sh[2] != 3 || sh[3] != 3 || (int)cv[i].b.size() != sh[0]) return fail("bad network layer");
            int O = sh[0], I = sh[1]; cv[i].in = I; cv[i].out = O; cv[i].w.resize(w.size());
            for (int o = 0; o < O; o++) for (int a = 0; a < I; a++) for (int q = 0; q < 9; q++)
                cv[i].w[((size_t)q * I + a) * O + o] = w[((size_t)o * I + a) * 9 + q];
            ch = O;
        }
        int in = ch * (PS / 8) * (PS / 8) + (int)nf.size();
        for (int i = 0; i < 2; i++) {
            std::vector<int> sh, sb; std::string n = "f" + std::to_string(i + 1);
            if (!grab(n + ".weight", dn[i].w, sh) || !grab(n + ".bias", dn[i].b, sb) || sh.size() != 2 ||
                sh[1] != in || (int)dn[i].b.size() != sh[0]) return fail("bad network layer");
            dn[i].in = in; dn[i].out = sh[0]; in = sh[0];
        }
        if (in != 1) return fail("bad network output");
        for (int i = 0; i < 3; i++) conv[i] = std::move(cv[i]);
        for (int i = 0; i < 2; i++) fc[i] = std::move(dn[i]);
        netFeats = nf; trees.clear(); net = true;
        return true;
    }
    const JV* b = root.get("baseline"); const JV* T = root.get("trees");
    if (!b || b->t != JV::NUM || !T || T->t != JV::ARR || T->a.empty()) return fail("not a Finga Tracer training file");
    std::vector<Tree> out;
    for (const JV& t : T->a) {
        Tree tr;
        const char* keys[] = {"feature", "threshold", "left", "right", "leaf", "value", "nan_left"};
        for (const char* k : keys) { const JV* a = t.get(k); if (!a || a->t != JV::ARR) return fail("tree is missing a field"); }
        size_t n = t.get("leaf")->a.size();
        for (const char* k : keys) if (t.get(k)->a.size() != n) return fail("tree fields differ in length");
        for (size_t i = 0; i < n; i++) {
            tr.feature.push_back((int)t.get("feature")->a[i].n);
            tr.threshold.push_back(t.get("threshold")->a[i].n);
            tr.left.push_back((int)t.get("left")->a[i].n);
            tr.right.push_back((int)t.get("right")->a[i].n);
            const JV& lf = t.get("leaf")->a[i]; tr.leaf.push_back(lf.t == JV::BOOL ? lf.b : lf.n != 0);
            tr.value.push_back(t.get("value")->a[i].n);
            const JV& nl = t.get("nan_left")->a[i]; tr.nanLeft.push_back(nl.t == JV::BOOL ? nl.b : nl.n != 0);
        }
        for (size_t i = 0; i < n; i++)
            if (!tr.leaf[i] && (tr.feature[i] < 0 || tr.feature[i] >= 12 || tr.left[i] < 0 || tr.right[i] < 0 ||
                                (size_t)tr.left[i] >= n || (size_t)tr.right[i] >= n)) return fail("bad tree");
        out.push_back(std::move(tr));
    }
    base = b->n; trees.swap(out); net = false;
    return true;
}

double BallModel::predict(const float* f) const {
    double raw = base;
    for (const Tree& t : trees) {
        int i = 0, guard = 0;
        while (!t.leaf[i] && guard++ < 64) {
            double x = f[t.feature[i]];
            bool left = std::isnan(x) ? (bool)t.nanLeft[i] : (x <= t.threshold[i]);
            i = left ? t.left[i] : t.right[i];
        }
        raw += t.value[i];
    }
    return 1.0 / (1.0 + std::exp(-raw));
}

double BallModel::predictPatch(const float* f, const uint8_t* patch) const {
    int S = PS, C = 4;
    std::vector<float> x((size_t)S * S * C), y;
    double m = 0;
    for (int i = 0; i < 3 * S * S; i++) m += patch[i];
    float mean_ = (float)(m / (3 * S * S));
    for (int i = 0; i < S * S; i++) {
        for (int c = 0; c < 3; c++) x[(size_t)i * 4 + c] = (patch[c * S * S + i] - mean_) / 64.f;
        x[(size_t)i * 4 + 3] = patch[3 * S * S + i] / 128.f;
    }
    std::vector<float> acc;
    for (const Conv& L : conv) {
        int O = L.out, H2 = S / 2;
        y.assign((size_t)H2 * H2 * O, 0.f);        // relu then 2x2 max, so 0 is the floor
        acc.resize(O);
        float* A = acc.data();
        for (int r = 0; r < S; r++) for (int c = 0; c < S; c++) {
            for (int o = 0; o < O; o++) A[o] = L.b[o];
            for (int q = 0; q < 9; q++) {
                int rr = r + q / 3 - 1, cc = c + q % 3 - 1;
                if (rr < 0 || cc < 0 || rr >= S || cc >= S) continue;
                const float* in = &x[((size_t)rr * S + cc) * C];
                const float* w = &L.w[(size_t)q * C * O];
                for (int a = 0; a < C; a++, w += O) {
                    float v = in[a];
                    if (v == 0.f) continue;
                    for (int o = 0; o < O; o++) A[o] += v * w[o];
                }
            }
            float* d = &y[((size_t)(r / 2) * H2 + c / 2) * O];
            for (int o = 0; o < O; o++) d[o] = std::max(d[o], A[o]);
        }
        x.swap(y); S = H2; C = O;
    }
    std::vector<float> v((size_t)fc[0].in);
    for (int c = 0; c < C; c++) for (int i = 0; i < S * S; i++) v[(size_t)c * S * S + i] = x[(size_t)i * C + c];
    size_t p = (size_t)C * S * S;
    for (int k : netFeats) {
        float q = f[k];
        if (k == 0) q /= 6.f; else if (k == 1) q /= 4.f; else if (k == 3) q = std::log1p(q) / 3.f;
        v[p++] = q;
    }
    std::vector<float> h((size_t)fc[0].out);
    double z = fc[1].b[0];
    for (int o = 0; o < fc[0].out; o++) {
        const float* w = &fc[0].w[(size_t)o * fc[0].in];
        float t = fc[0].b[o];
        for (int i = 0; i < fc[0].in; i++) t += w[i] * v[i];
        if (t > 0) z += t * fc[1].w[o];
    }
    return 1.0 / (1.0 + std::exp(-z));
}

// ================================================================ detector
// patches.py: 4 x 32 x 32 around the blob, bilinear, edges repeated
void MotionDetector::cutPatch(const Candidate& c, const Grey& sat, uint8_t* out) const {
    const int S = BallModel::PS;
    double cx = (c.x + 0.5) * scale - 0.5, cy = (c.y + 0.5) * scale - 0.5;
    double kk = std::max((double)S, 2.0 * std::max(c.w * scale, c.h * scale)) / S;
    const Grey* pl[4] = {&hist[2], &hist[1], &hist[0], &sat};
    int xi[S], yi[S]; double xf[S], yf[S];
    for (int i = 0; i < S; i++) {
        double o = (i - (S - 1) / 2.0) * kk;
        double x = std::min(std::max(cx + o, 0.0), ww - 1.0), y = std::min(std::max(cy + o, 0.0), wh - 1.0);
        xi[i] = std::min((int)x, ww - 2); yi[i] = std::min((int)y, wh - 2);
        xf[i] = x - xi[i]; yf[i] = y - yi[i];
    }
    for (int q = 0; q < 4; q++)
        for (int j = 0; j < S; j++) {
            const uint8_t* a = pl[q]->row(yi[j]); const uint8_t* b = pl[q]->row(yi[j] + 1);
            for (int i = 0; i < S; i++) {
                double t = a[xi[i]] * (1 - xf[i]) + a[xi[i] + 1] * xf[i];
                double u = b[xi[i]] * (1 - xf[i]) + b[xi[i] + 1] * xf[i];
                *out++ = (uint8_t)(t * (1 - yf[j]) + u * yf[j] + 0.5);
            }
        }
}

MotionDetector::MotionDetector(int fW, int fH, int workW) : fullW(fW), fullH(fH) {
    k = std::max(1, (int)std::lround(std::max(fW, fH) / (double)workW));
    scale = 1.0 / k;
    ww = fW / k; wh = fH / k;
    maxArea = std::max(30.0, 4e-3 * ww * wh);
    bodyArea = 1.2e-2 * ww * wh;
    bodyMargin = (int)(0.03 * ww);
    noise = minThresh;
    activity = FloatImg(ww / actS + 1, wh / actS + 1);
}

bool MotionDetector::push(const uint8_t* px, int stride, int ch, int64_t seq) {
    Grey full = toGrey(px, stride, ch, fullW, fullH);
    Grey g = gauss3(k == 1 ? full : areaDown(full, k));
    fullGrey.push_back(std::move(full));
    if (fullGrey.size() > 3) fullGrey.pop_front();
    hist.push_back(g);
    if (hist.size() > 3) hist.pop_front();
    grey = g;
    curPx = px; curStride = stride; curCh = ch;
    curSatOk = false;
    if (bufMax) {
        BufFrame f;
        f.seq = seq; f.grey = g;
        f.sat = satMap(px, stride, ch, fullW, fullH, k);
        f.act = actLag.empty() ? activity : actLag.front();
        buf.push_back(std::move(f));
        while (buf.size() > bufMax) buf.pop_front();
    }
    return hist.size() == 3;
}

double MotionDetector::satAt(double fx, double fy, int bw, int bh) const {
    if (pastSat) {   // buffered frame: working-res map
        double kk = scale;
        int r = std::max(2, (int)(0.35 * std::max(bw, bh) / scale * kk));
        int ix = (int)(fx * kk), iy = (int)(fy * kk);
        const Grey& m = *pastSat;
        int y0 = std::max(0, iy - r), y1 = std::min(m.h, iy + r + 1);
        int x0 = std::max(0, ix - r), x1 = std::min(m.w, ix + r + 1);
        if (y1 <= y0 || x1 <= x0) return 0.0;
        double s = 0;
        for (int y = y0; y < y1; y++) for (int x = x0; x < x1; x++) s += m.at(x, y);
        return s / (255.0 * (y1 - y0) * (x1 - x0));
    }
    if (!curPx) return 0.0;
    int r = std::max(2, (int)(0.35 * std::max(bw, bh) / scale * 1.0));
    int ix = (int)fx, iy = (int)fy;
    int y0 = std::max(0, iy - r), y1 = std::min(fullH, iy + r + 1);
    int x0 = std::max(0, ix - r), x1 = std::min(fullW, ix + r + 1);
    if (y1 <= y0 || x1 <= x0) return 0.0;
    double s = 0;
    for (int y = y0; y < y1; y++) {
        const uint8_t* p = curPx + (size_t)y * curStride + (size_t)x0 * curCh;
        for (int x = x0; x < x1; x++, p += curCh) {
            float mx = std::max(p[0], std::max(p[1], p[2])), mn = std::min(p[0], std::min(p[1], p[2]));
            s += (mx - mn) / std::max(mx, 1.0f);
        }
    }
    return s / ((double)(y1 - y0) * (x1 - x0));
}

std::vector<Candidate> MotionDetector::detect(const Roi& roi, double maxAreaFull, bool suppressBodies,
                                              const std::vector<Zone>& zones, const std::vector<Zone>& hints,
                                              double* thrOut) {
    std::vector<Candidate> out;
    if (thrOut) *thrOut = 0;
    if (hist.size() < 3) return out;
    double s = scale;
    int x0, y0, x1, y1;
    if (roi.kind == Roi::NONE) { x0 = 0; y0 = 0; x1 = ww; y1 = wh; }
    else if (roi.kind == Roi::RECT) {
        x0 = (int)std::max(0.0, roi.a * s); y0 = (int)std::max(0.0, roi.b * s);
        x1 = (int)std::min((double)ww, roi.c * s); y1 = (int)std::min((double)wh, roi.d * s);
        if (x1 - x0 < 4 || y1 - y0 < 4) return out;
    } else {
        x0 = (int)std::max(0.0, (roi.a - roi.c) * s); y0 = (int)std::max(0.0, (roi.b - roi.c) * s);
        x1 = (int)std::min((double)ww, (roi.a + roi.c) * s); y1 = (int)std::min((double)wh, (roi.b + roi.c) * s);
        if (x1 - x0 < 4 || y1 - y0 < 4) return out;
    }
    const Grey& f2 = hist[0]; const Grey& f1 = hist[1]; const Grey& f0 = hist[2];
    int mw = x1 - x0, mh = y1 - y0;
    Grey m(mw, mh);
    for (int y = 0; y < mh; y++) {
        const uint8_t* a = f0.row(y0 + y) + x0; const uint8_t* b = f1.row(y0 + y) + x0; const uint8_t* c = f2.row(y0 + y) + x0;
        uint8_t* d = m.row(y);
        for (int x = 0; x < mw; x++) {
            int up = std::min(std::max(0, a[x] - b[x]), std::max(0, a[x] - c[x]));
            int dn = std::min(std::max(0, b[x] - a[x]), std::max(0, c[x] - a[x]));
            d[x] = (uint8_t)std::max(up, dn);
        }
    }
    if (roi.kind == Roi::NONE) {
        int hist256[256] = {0}, cnt = 0;
        for (int y = 0; y < mh; y += 8) { const uint8_t* r = m.row(y); for (int x = 0; x < mw; x += 8) { hist256[r[x]]++; cnt++; } }
        auto kth = [&](int k_) { int c = 0; for (int v = 0; v < 256; v++) { c += hist256[v]; if (c > k_) return v; } return 255; };
        double nmed = (cnt % 2) ? kth(cnt / 2) : 0.5 * (kth(cnt / 2 - 1) + kth(cnt / 2));
        noise = 0.9 * noise + 0.1 * std::max(minThresh, 6.0 * nmed + 6.0);
    }
    double thr = noise;
    if (thrOut) *thrOut = thr;
    Grey bw0(mw, mh);
    for (size_t i = 0; i < m.d.size(); i++) bw0.d[i] = m.d[i] > thr ? 255 : 0;
    Grey bw = dilate3(bw0);
    if (roi.kind == Roi::NONE) {
        FloatImg coarse = dilateF(areaResizeF(bw, activity.w, activity.h));
        actLag.push_back(activity);
        if (actLag.size() > 6) actLag.pop_front();
        float a = (float)actAlpha;
        for (size_t i = 0; i < activity.d.size(); i++) activity.d[i] = activity.d[i] * (1.f - a) + coarse.d[i] * a;
        actFrames++;
    }
    const FloatImg& act = actLag.empty() ? activity : actLag.front();
    bool warm = actFrames >= actWarmup;
    std::vector<int> lab;
    std::vector<CCStat> st = components(bw, lab);
    int n = (int)st.size();
    double areaFullScale = 1.0 / (s * s);
    double maxA = maxAreaFull < 0 ? maxArea : maxAreaFull * s * s;
    std::vector<int> keep;
    for (int i = 1; i < n; i++) {
        double A = st[i].area, BW = std::max(1, st[i].width), BH = std::max(1, st[i].height);
        if (A >= minArea && A <= maxA && A / (BW * BH) >= 0.2 && std::max(BW, BH) / std::min(BW, BH) <= maxAspect)
            keep.push_back(i);
    }
    std::vector<uint8_t> near(n, 0);
    if (!hints.empty()) {
        for (int i : keep) {
            for (const Zone& h : hints) {
                double hx = h.x * s - x0, hy = h.y * s - y0, hr = h.r * s;
                double dx = st[i].cx - hx, dy = st[i].cy - hy;
                if (dx * dx + dy * dy <= hr * hr) { near[i] = 1; break; }
            }
        }
    }
    if ((int)keep.size() > maxBlobs) {
        std::vector<double> sum(n, 0.0);
        for (size_t p = 0; p < lab.size(); p++) if (lab[p]) sum[lab[p]] += m.d[p];
        std::vector<int> order(keep.size());
        std::iota(order.begin(), order.end(), 0);
        std::stable_sort(order.begin(), order.end(), [&](int a, int b) {
            return sum[keep[a]] / st[keep[a]].area > sum[keep[b]] / st[keep[b]].area; });
        std::vector<uint8_t> sel(n, 0);
        for (int j = 0; j < maxBlobs; j++) sel[keep[order[j]]] = 1;
        for (int i : keep) if (near[i]) sel[i] = 1;
        keep.clear();
        for (int i = 1; i < n; i++) if (sel[i]) keep.push_back(i);
    }
    // integral image of bw (0/255) for clutter around each blob
    std::vector<int32_t> integ;
    std::vector<std::array<int, 4>> bodies;
    if (suppressBodies) {
        integ.assign((size_t)(mw + 1) * (mh + 1), 0);
        for (int y = 0; y < mh; y++) {
            int32_t rs = 0;
            const uint8_t* br = bw.row(y);
            for (int x = 0; x < mw; x++) {
                rs += br[x] ? 1 : 0;
                integ[(size_t)(y + 1) * (mw + 1) + x + 1] = integ[(size_t)y * (mw + 1) + x + 1] + rs;
            }
        }
        for (int i = 1; i < n; i++)
            if (st[i].area >= bodyArea) {
                int mg = bodyMargin;
                bodies.push_back({st[i].left - mg, st[i].top - mg, st[i].left + st[i].width + mg, st[i].top + st[i].height + mg});
            }
    }
    auto I = [&](int x, int y) { return integ[(size_t)y * (mw + 1) + x]; };
    const Grey& cur = hist[2];
    const Grey& prv = hist[1];
    for (int i : keep) {
        const CCStat& c = st[i];
        int a = c.area, bx = c.left, by = c.top, bw_ = c.width, bh = c.height;
        double fill = a / (double)(bw_ * bh);
        double aspect = std::max(bw_, bh) / (double)std::max(1, std::min(bw_, bh));
        if (fill < 0.2 || aspect > maxAspect) continue;
        double cx = c.cx, cy = c.cy;
        double iso = 0.0; bool clean = true;
        if (suppressBodies) {
            int g = (int)(std::max(bw_, bh) * 2 + 6);
            int ax0 = std::max(0, bx - g), ay0 = std::max(0, by - g);
            int ax1 = std::min(mw, bx + bw_ + g), ay1 = std::min(mh, by + bh + g);
            double around = (double)(I(ax1, ay1) - I(ax1, ay0) - I(ax0, ay1) + I(ax0, ay0));
            double win = (double)(ax1 - ax0) * (ay1 - ay0);
            double other = around - a;
            iso = other / std::max(1.0, win - a);
            clean = !(other > a && iso > isolation);
        }
        bool inbody = false;
        for (auto& b : bodies) if (b[0] <= cx && cx <= b[2] && b[1] <= cy && cy <= b[3]) { inbody = true; break; }
        if (inbody) clean = false;
        double fx = (x0 + cx + 0.5) / s - 0.5, fy = (y0 + cy + 0.5) / s - 0.5;
        if (!clean && !keepAll && !hasPUnclean && !near[i]) {
            bool inz = false;
            for (const Zone& z : zones) if ((fx - z.x) * (fx - z.x) + (fy - z.y) * (fy - z.y) <= z.r * z.r) { inz = true; break; }
            if (!inz) continue;
        }
        int pm = 0;
        for (int y = by; y < by + bh; y++) for (int x = bx; x < bx + bw_; x++) pm = std::max(pm, (int)m.at(x, y));
        double strength = pm / std::max(1.0, thr);
        int axx = std::min(activity.w - 1, (int)((x0 + cx) / actS));
        int ayy = std::min(activity.h - 1, (int)((y0 + cy) / actS));
        double busy = warm ? act.at(axx, ayy) : 1.0;
        int gx0 = x0 + bx, gy0 = y0 + by;
        double sin_ = 0;
        int upm = 0, dnm = 0;
        for (int y = gy0; y < gy0 + bh; y++) for (int x = gx0; x < gx0 + bw_; x++) {
            int v = cur.at(x, y), p = prv.at(x, y);
            sin_ += v;
            upm = std::max(upm, v - p); dnm = std::max(dnm, p - v);
        }
        double v_in = sin_ / (bw_ * bh);
        int mg = std::max(2, (int)(std::max(bw_, bh) * 0.6));
        int rx0 = std::max(0, gx0 - mg), ry0 = std::max(0, gy0 - mg);
        int rx1 = std::min(ww, gx0 + bw_ + mg), ry1 = std::min(wh, gy0 + bh + mg);
        double sr = 0;
        for (int y = ry0; y < ry1; y++) for (int x = rx0; x < rx1; x++) sr += cur.at(x, y);
        double contrast = (v_in - sr / ((double)(ry1 - ry0) * (rx1 - rx0))) / 255.0;
        double sat = satAt(fx, fy, bw_, bh);
        Candidate cd;
        cd.x = fx; cd.y = fy; cd.area = a * areaFullScale; cd.w = bw_ / s; cd.h = bh / s;
        cd.strength = strength; cd.busy = busy; cd.clean = clean; cd.hint = near[i];
        float* F = cd.feat;
        F[0] = (float)std::log((double)a); F[1] = (float)aspect; F[2] = (float)fill; F[3] = (float)std::min(strength, 30.0);
        F[4] = (float)busy; F[5] = (float)std::min(iso, 1.0); F[6] = inbody ? 1.f : 0.f; F[7] = upm >= dnm ? 1.f : 0.f;
        F[8] = (float)(v_in / 255.0); F[9] = (float)sat; F[10] = (float)contrast; F[11] = (float)((y0 + cy) / (double)wh);
        cd.hasFeat = true;
        out.push_back(cd);
    }
    if (model && model->ok() && !out.empty()) {
        if (model->isNet()) {
            if (!pastSat && !curSatOk) {
                curSat = bufMax && !buf.empty() ? buf.back().sat : satMap(curPx, curStride, curCh, fullW, fullH, k);
                curSatOk = true;
            }
            std::vector<uint8_t> patch(4 * BallModel::PS * BallModel::PS);
            for (auto& c : out) {
                cutPatch(c, pastSat ? *pastSat : curSat, patch.data());
                c.p = model->predictPatch(c.feat, patch.data());
            }
        } else {
            for (auto& c : out) c.p = model->predict(c.feat);
        }
        if (roi.kind == Roi::NONE) lastAll = out;
        if (!keepAll) {
            double pu = hasPUnclean ? pUnclean : 0.0;
            std::vector<Candidate> f;
            for (auto& c : out) {
                bool inz = false;
                for (const Zone& z : zones) if ((c.x - z.x) * (c.x - z.x) + (c.y - z.y) * (c.y - z.y) <= z.r * z.r) { inz = true; break; }
                if ((roi.kind != Roi::NONE || c.p >= pMin || (c.hint && c.p >= pHint)) && (c.clean || c.p >= pu || c.hint || inz))
                    f.push_back(c);
            }
            out.swap(f);
        }
    }
    return out;
}

bool MotionDetector::detectPast(int64_t seq, const Roi& roi, std::vector<Candidate>& out) {
    out.clear();
    if (buf.empty()) return false;
    int idx = -1;
    for (size_t i = 0; i < buf.size(); i++) if (buf[i].seq == seq) { idx = (int)i; break; }
    if (idx < 2) return false;
    std::deque<Grey> savedHist; savedHist.swap(hist);
    std::deque<FloatImg> savedLag; savedLag.swap(actLag);
    bool savedKeep = keepAll;
    hist.push_back(buf[idx - 2].grey); hist.push_back(buf[idx - 1].grey); hist.push_back(buf[idx].grey);
    actLag.push_back(buf[idx].act);
    pastSat = &buf[idx].sat;
    keepAll = true;
    out = detect(roi, -1, false, {}, {});
    hist.swap(savedHist); actLag.swap(savedLag); keepAll = savedKeep; pastSat = nullptr;
    return true;
}

const BufFrame* MotionDetector::buffered(int64_t seq) const {
    for (auto& b : buf) if (b.seq == seq) return &b;
    return nullptr;
}

Candidate MotionDetector::refine(const Candidate& c) const {
    if (fullGrey.size() < 3) return c;
    int r = (int)std::max(10.0, 0.8 * std::max(c.w, c.h));
    int x0 = (int)std::max(0.0, c.x - r), y0 = (int)std::max(0.0, c.y - r);
    int x1 = (int)std::min((double)fullW, c.x + r + 1), y1 = (int)std::min((double)fullH, c.y + r + 1);
    if (x1 - x0 < 3 || y1 - y0 < 3) return c;
    const Grey& A = fullGrey[2]; const Grey& B = fullGrey[1]; const Grey& D = fullGrey[0];
    double tot = 0, sx = 0, sy = 0;
    for (int y = y0; y < y1; y++) for (int x = x0; x < x1; x++) {
        int a = A.at(x, y);
        double v = std::min(std::abs(a - B.at(x, y)), std::abs(a - D.at(x, y))) - (float)noise;
        if (v < 0) v = 0;
        tot += v; sx += v * x; sy += v * y;
    }
    if (tot <= 0) return c;
    double nx = sx / tot, ny = sy / tot;
    if (std::fabs(nx - c.x) > r || std::fabs(ny - c.y) > r) return c;
    Candidate o = c; o.x = nx; o.y = ny;
    return o;
}

// ================================================================ rest watch
RestWatch::RestWatch(double scale, int wh_, int ww_) : s(scale), ww(ww_), wh(wh_) {}

void RestWatch::update(int64_t seq, const Grey& g, bool active) {
    n++;
    if (!hasBg) { bg = FloatImg(g.w, g.h); for (size_t i = 0; i < g.d.size(); i++) bg.d[i] = g.d[i]; hasBg = true; return; }
    float a = (float)alpha;
    for (size_t i = 0; i < g.d.size(); i++) bg.d[i] = bg.d[i] * (1.f - a) + g.d[i] * a;
    std::vector<Spot> keep;
    for (auto& sp : spots) {
        int y0 = sp.wy - sp.wr, x0 = sp.wx - sp.wr, side = 2 * sp.wr + 1;
        if (y0 < 0 || x0 < 0 || y0 + side > g.h || x0 + side > g.w || sp.tmpl.w != side || sp.tmpl.h != side) continue;
        double d = 0;
        for (int y = 0; y < side; y++) for (int x = 0; x < side; x++) d += std::abs((int)g.at(x0 + x, y0 + y) - (int)sp.tmpl.at(x, y));
        d /= (double)side * side;
        if (d > goneThresh) {
            sp.gone++;
            if (sp.gone == 1 && sp.seen >= 3) launches.push_back({seq, sp.x, sp.y, sp.r});
            if (sp.gone > 3) continue;
        } else sp.gone = 0;
        keep.push_back(sp);
    }
    spots.swap(keep);
    std::vector<Launch> L;
    for (auto& e : launches) if (seq - e.seq < 60) L.push_back(e);
    launches.swap(L);
    if (!active && n % scanEvery == 0) scan(seq, g);
}

void RestWatch::scan(int64_t seq, const Grey& g) {
    Grey bgu(g.w, g.h);
    for (size_t i = 0; i < g.d.size(); i++) bgu.d[i] = (uint8_t)clampi((int)bg.d[i], 0, 255);  // astype truncates
    Grey bc = gaussSigma(g, 5.0), bb = gaussSigma(bgu, 5.0);
    Grey m(g.w, g.h);
    std::vector<int> liftc(g.d.size());
    for (size_t i = 0; i < g.d.size(); i++) {
        int lc = std::max(0, (int)g.d[i] - bc.d[i]), lb = std::max(0, (int)bgu.d[i] - bb.d[i]);
        liftc[i] = lc;
        bool still = std::abs((int)g.d[i] - (int)bgu.d[i]) < 14;
        m.d[i] = (lc > lift && lb > lift && still) ? 1 : 0;
    }
    std::vector<int> lab;
    auto st = components(m, lab);
    struct F { double v; int wx, wy, wr; };
    std::vector<F> found;
    for (size_t i = 1; i < st.size(); i++) {
        int a = st[i].area;
        if (!(minA <= a && a <= maxA)) continue;
        int w = st[i].width, h = st[i].height;
        if (!(0.5 < w / (double)h && w / (double)h < 2.0) || a / (double)(w * h) < 0.45) continue;
        int wr = (int)(std::max(w, h) / 2.0 + 3);
        int wx = (int)std::lround(st[i].cx), wy = (int)std::lround(st[i].cy);
        if (wx - wr < 0 || wy - wr < 0 || wx + wr >= ww || wy + wr >= wh) continue;
        found.push_back({(double)liftc[(size_t)wy * g.w + wx], wx, wy, wr});
    }
    std::sort(found.begin(), found.end(), [](const F& a, const F& b) {
        if (a.v != b.v) return a.v > b.v; if (a.wx != b.wx) return a.wx > b.wx; if (a.wy != b.wy) return a.wy > b.wy; return a.wr > b.wr; });
    if ((int)found.size() > maxSpots) found.resize(maxSpots);
    auto crop = [&](int wx, int wy, int wr) {
        Grey t(2 * wr + 1, 2 * wr + 1);
        for (int y = 0; y < t.h; y++) for (int x = 0; x < t.w; x++) t.d[(size_t)y * t.w + x] = g.at(wx - wr + x, wy - wr + y);
        return t;
    };
    for (auto& f : found) {
        Spot* hit = nullptr;
        for (auto& sp : spots) if (std::abs(sp.wx - f.wx) <= 2 && std::abs(sp.wy - f.wy) <= 2) { hit = &sp; break; }
        if (hit) {
            hit->seen++;
            if (hit->gone == 0 && hit->wr == f.wr) hit->tmpl = crop(f.wx, f.wy, f.wr);
            continue;
        }
        if ((int)spots.size() >= maxSpots * 2) continue;
        Spot sp{(f.wx + 0.5) / s - 0.5, (f.wy + 0.5) / s - 0.5, (f.wr - 3) / s, f.wx, f.wy, f.wr, crop(f.wx, f.wy, f.wr), 1, seq, 0};
        spots.push_back(std::move(sp));
    }
}

std::vector<Launch> RestWatch::recent(int64_t seq, int window) const {
    std::vector<Launch> o;
    for (auto& e : launches) if (0 <= seq - e.seq && seq - e.seq <= window) o.push_back(e);
    return o;
}

// ================================================================ tracker
const char* stateName(State s) {
    switch (s) {
        case State::IDLE: return "IDLE"; case State::TRACKING: return "TRACKING";
        case State::UNCERTAIN: return "UNCERTAIN"; case State::WAITING: return "WAITING"; default: return "DONE";
    }
}

static bool shadowy(const Candidate& c) { return c.hasFeat && c.feat[10] < -0.06 && c.feat[9] > 0.33; }

static Point mkpt(int64_t seq, const Candidate& c) {
    Point p{seq, c.x, c.y, true};
    p.area = c.area; p.busy = c.busy; p.strength = c.strength; p.p = c.p;
    p.contrast = c.hasFeat ? c.feat[10] : 0.0; p.sat = c.hasFeat ? c.feat[9] : 0.0;
    p.clean = c.clean; p.up = c.hasFeat ? c.feat[7] : 1.0;
    return p;
}

typedef double M6[6][6];

static void Fdt(int dt, M6 F) {
    dt = std::max(1, dt);
    for (int i = 0; i < 6; i++) for (int j = 0; j < 6; j++) F[i][j] = i == j;
    F[0][2] = F[1][3] = dt; F[2][4] = F[3][5] = dt; F[0][4] = F[1][5] = 0.5 * dt * dt;
}
static void mulVec(const M6 A, const double* x, double* o) { for (int i = 0; i < 6; i++) { double s = 0; for (int j = 0; j < 6; j++) s += A[i][j] * x[j]; o[i] = s; } }
static void FPFt(const M6 F, const M6 P, M6 O) {
    double T[6][6];
    for (int i = 0; i < 6; i++) for (int j = 0; j < 6; j++) { double s = 0; for (int k = 0; k < 6; k++) s += F[i][k] * P[k][j]; T[i][j] = s; }
    for (int i = 0; i < 6; i++) for (int j = 0; j < 6; j++) { double s = 0; for (int k = 0; k < 6; k++) s += T[i][k] * F[j][k]; O[i][j] = s; }
}

class Track {
public:
    double x[6]; M6 P; double q; std::vector<Point> points;
    int hits = 2, misses = 0; int64_t lastSeq; bool confirmed = false; double area;
    std::vector<double> innov; int still = 0, bounces = 0, nUnclean = 0;
    Track(int64_t seq, const Candidate& c, const Candidate& prev, int dt, double qAcc) : q(qAcc) {
        double vx = (c.x - prev.x) / dt, vy = (c.y - prev.y) / dt;
        double v[6] = {c.x, c.y, vx, vy, 0, 0}; std::memcpy(x, v, sizeof x);
        double sp = std::hypot(vx, vy);
        setP(sp);
        points.push_back(mkpt(seq - dt, prev)); points.push_back(mkpt(seq, c));
        lastSeq = seq; area = c.area;
        nUnclean = (int)!c.clean + (int)!prev.clean;
    }
    void setP(double sp) {
        for (int i = 0; i < 6; i++) for (int j = 0; j < 6; j++) P[i][j] = 0;
        double d[6] = {4, 4, 25 + sp, 25 + sp, 40 + sp, 40 + sp};
        for (int i = 0; i < 6; i++) P[i][i] = d[i];
    }
    double speed() const { return std::hypot(x[2], x[3]); }
    void predict(int64_t seq) {
        int dt = (int)std::max<int64_t>(1, seq - lastSeq);
        M6 F; Fdt(dt, F);
        double nx[6]; mulVec(F, x, nx); std::memcpy(x, nx, sizeof x);
        double qq = q * (1.0 + 0.02 * speed()) * dt;
        M6 NP; FPFt(F, P, NP);
        double Qd[6] = {0.25, 0.25, 1.0, 1.0, 4.0, 4.0};
        for (int i = 0; i < 6; i++) NP[i][i] += Qd[i] * qq;
        std::memcpy(P, NP, sizeof P);
        lastSeq = seq;
    }
    static double measSigma(double a) { return std::max(1.5, 0.12 * std::sqrt(std::max(1.0, a))); }
    double gate(const Candidate& c) const {
        double r = measSigma(c.area);
        double a = P[0][0] + r * r, b = P[0][1], d = P[1][1] + r * r;
        double det = a * d - b * b, dx = c.x - x[0], dy = c.y - x[1];
        return (d * dx * dx - 2 * b * dx * dy + a * dy * dy) / det;
    }
    void correct(int64_t seq, const Candidate& c) {
        double r = measSigma(c.area);
        double S00 = P[0][0] + r * r, S01 = P[0][1], S10 = P[1][0], S11 = P[1][1] + r * r;
        double det = S00 * S11 - S01 * S10;
        double i00 = S11 / det, i01 = -S01 / det, i10 = -S10 / det, i11 = S00 / det;
        double K[6][2];
        for (int i = 0; i < 6; i++) { K[i][0] = P[i][0] * i00 + P[i][1] * i10; K[i][1] = P[i][0] * i01 + P[i][1] * i11; }
        double y0 = c.x - x[0], y1 = c.y - x[1];
        innov.push_back(std::hypot(y0, y1));
        for (int i = 0; i < 6; i++) x[i] += K[i][0] * y0 + K[i][1] * y1;
        M6 NP;
        for (int i = 0; i < 6; i++) for (int j = 0; j < 6; j++) NP[i][j] = P[i][j] - (K[i][0] * P[0][j] + K[i][1] * P[1][j]);
        std::memcpy(P, NP, sizeof P);
        points.push_back(mkpt(seq, c));
        nUnclean += (int)!c.clean; hits++; misses = 0;
        area = 0.6 * area + 0.4 * c.area;
        still = speed() < 0.6 ? still + 1 : 0;
    }
    void restart(int64_t seq, const Candidate& c) {
        const Point* L = nullptr;
        for (auto& p : points) if (p.measured) L = &p;
        int dt = (int)std::max<int64_t>(1, seq - L->seq);
        double vx = (c.x - L->x) / dt, vy = (c.y - L->y) / dt;
        double v[6] = {c.x, c.y, vx, vy, 0, 0}; std::memcpy(x, v, sizeof x);
        setP(std::hypot(vx, vy));
        points.push_back(mkpt(seq, c));
        nUnclean += (int)!c.clean; hits++; misses = 0; lastSeq = seq;
        area = 0.6 * area + 0.4 * c.area; still = 0;
    }
    void coast(int64_t seq) { misses++; points.push_back(Point{seq, x[0], x[1], false}); }
    std::vector<Point> measured() const { std::vector<Point> o; for (auto& p : points) if (p.measured) o.push_back(p); return o; }
    std::vector<Point> lastMeasured(size_t n) const {
        std::vector<Point> m = measured();
        if (m.size() > n) m.erase(m.begin(), m.end() - n);
        return m;
    }

    // window > 0: a track that fails as a whole may still pass on its last
    // `window` measured points (an early miss or a bounce no longer blocks it)
    bool looksLikeBall(double minTravel, double minStep, bool useModel, double pTrack, double pRelax, double slowOk,
                       int window = 0, double pWindow = 1.0, double winSlow = 1.0) {
        if (looksAt(points, nUnclean, minTravel, minStep, useModel, pTrack, pRelax, slowOk)) return true;
        if (window <= 0) return false;
        std::vector<Point> w; int n = 0, un = 0; double sp = 0;
        for (size_t i = points.size(); i-- > 0 && n < window;) {
            w.push_back(points[i]);
            if (points[i].measured) { n++; un += (int)!points[i].clean; sp += points[i].p; }
        }
        if (n < window || sp / n < pWindow) return false;
        std::reverse(w.begin(), w.end());
        return looksAt(w, un, minTravel, minStep, useModel, pTrack, pRelax, slowOk * winSlow);
    }
    bool looksAt(const std::vector<Point>& points, int nUnclean, double minTravel, double minStep, bool useModel,
                 double pTrack, double pRelax, double slowOk) const {
        const double maxTurnDeg = 70.0; double busyMax = 0.03; const int clearPts = 3; double minContrast = 1.8;
        std::vector<Point> m;
        for (auto& p : points) if (p.measured) m.push_back(p);
        double rateK = 0.35;
        if (useModel) {
            std::vector<double> ps; for (auto& q_ : m) ps.push_back(q_.p);
            double mp = mean(ps);
            double last2 = ps.size() >= 2 ? std::min(ps[ps.size() - 1], ps[ps.size() - 2]) : (ps.empty() ? 0 : ps.back());
            if (mp < pTrack || last2 < 0.5 * pTrack) return false;
            if (mp >= pRelax) { busyMax = 2.0; minContrast = 0.0; minStep *= slowOk; rateK = 0.35 * slowOk; }
            else if (nUnclean) return false;
        } else if (nUnclean) return false;
        if (m.size() < 4) return false;
        {
            std::vector<double> con, sat;
            for (auto& q_ : m) { con.push_back(q_.contrast); sat.push_back(q_.sat); }
            if (median(con) < -0.06 && median(sat) > 0.33) return false;
        }
        int64_t span = m.back().seq - m.front().seq;
        if (span <= 0 || std::hypot(m.back().x - m.front().x, m.back().y - m.front().y) / span < minStep) return false;
        // misses since the first measured point
        size_t first = 0;
        for (; first < points.size(); first++) if (points[first].measured) break;
        int nm = 0; for (size_t i = first; i < points.size(); i++) if (!points[i].measured) nm++;
        if (nm > 1) return false;
        std::vector<double> rates, diams;
        for (size_t i = 1; i < m.size(); i++) rates.push_back(std::hypot(m[i].x - m[i - 1].x, m[i].y - m[i - 1].y) / (double)(m[i].seq - m[i - 1].seq));
        for (auto& p : m) diams.push_back(std::sqrt(std::max(1.0, p.area)));
        double rate = median(rates), diam = median(diams);
        if (rate < rateK * diam) return false;
        for (size_t i = m.size() > (size_t)clearPts ? m.size() - clearPts : 0; i < m.size(); i++) if (m[i].busy > busyMax) return false;
        { std::vector<double> sv; for (auto& p : m) sv.push_back(p.strength); if (median(sv) < minContrast) return false; }
        if (m.size() >= 5) {
            std::vector<double> t, xs, ys, sizes, stepl;
            for (auto& p : m) { t.push_back((double)p.seq); xs.push_back(p.x); ys.push_back(p.y); sizes.push_back(std::sqrt(std::max(1.0, p.area))); }
            Poly px = polyfit(t, xs, 2), py = polyfit(t, ys, 2);
            double ss = 0;
            for (size_t i = 0; i < m.size(); i++) { double rx = xs[i] - px.at(t[i]), ry = ys[i] - py.at(t[i]); ss += rx * rx + ry * ry; }
            double rms = std::sqrt(ss / m.size());
            for (size_t i = 1; i < m.size(); i++) stepl.push_back(std::hypot(xs[i] - xs[i - 1], ys[i] - ys[i - 1]));
            if (rms > 1.5 + 0.12 * median(sizes) + 0.08 * median(stepl)) return false;
        }
        double travel = std::hypot(m.back().x - m.front().x, m.back().y - m.front().y);
        if (travel < minTravel) return false;
        std::vector<double> sx, sy, lens;
        for (size_t i = 1; i < m.size(); i++) { sx.push_back(m[i].x - m[i - 1].x); sy.push_back(m[i].y - m[i - 1].y); lens.push_back(std::hypot(sx.back(), sy.back())); }
        double mn = *std::min_element(lens.begin(), lens.end()), mx = *std::max_element(lens.begin(), lens.end());
        if (mn < 0.3 || mx > 6 * std::max(1.0, median(lens))) return false;
        double cmin = std::cos(maxTurnDeg * M_PI / 180.0);
        for (size_t i = 1; i < lens.size(); i++) {
            double la = lens[i - 1], lb = lens[i];
            if (la < std::max(2.0, diam / 3) || lb < std::max(2.0, diam / 3)) continue;
            double cs = (sx[i - 1] * sx[i] + sy[i - 1] * sy[i]) / (la * lb);
            if (cs < cmin) return false;
        }
        if (!innov.empty()) {
            size_t k0 = innov.size() > 3 ? innov.size() - 3 : 0;
            double s = 0; for (size_t i = k0; i < innov.size(); i++) s += innov[i];
            if (s / (innov.size() - k0) > 0.8 * median(lens) + 6) return false;
        }
        return true;
    }
};

ShotTracker::ShotTracker(double fps_, int frameW) : fps(fps_), W(frameW) {
    confirmHits = fps >= 40 ? 5 : 4;
    minTravel = 0.012 * W; maxStep = 0.12 * W; minStep = 0.18 * W / fps;
    maxCoast = std::max(2, (int)std::lround(0.12 * fps));
    reentry = std::max(3, (int)std::lround(1.5 * fps));
    launchWindow = (int)std::lround(1.2 * fps);
    launchR = 0.05 * W;
    recentMax = (int)(1.5 * fps);
    reset();
}

ShotTracker::~ShotTracker() {}

void ShotTracker::reset() {
    tentative.clear(); active.reset(); segments.clear(); state = State::IDLE; seeds.clear();
    hasWait = false; events.clear(); history.clear(); backFloor = INT64_MIN / 2; hasLastEnd = false; shotCount = 0;
}

void ShotTracker::bounceZone(const Track& a, int64_t seq, Point& L, double& R) const {
    std::vector<Point> m = a.measured();
    L = m.back();
    size_t k0 = m.size() > 4 ? m.size() - 4 : 0;
    double sp = 0;
    if (m.size() - k0 >= 2) {
        std::vector<double> v;
        for (size_t i = k0 + 1; i < m.size(); i++) v.push_back(std::hypot(m[i].x - m[i - 1].x, m[i].y - m[i - 1].y) / std::max<int64_t>(1, m[i].seq - m[i - 1].seq));
        sp = median(v);
    }
    int64_t gap = std::max<int64_t>(1, seq - L.seq);
    R = std::max(1.5 * sp * gap, 0.02 * W);
}

bool ShotTracker::searchRoi(int64_t seq, Roi& out) {
    if (!active) return false;
    Track& a = *active;
    int dt = (int)std::max<int64_t>(1, seq - a.lastSeq);
    M6 F; Fdt(dt, F);
    double xx[6]; mulVec(F, a.x, xx);
    M6 P; FPFt(F, a.P, P);
    double cx = xx[0], cy = xx[1];
    double r = 4.0 * std::sqrt(std::max(P[0][0], P[1][1])) + 2.0 * std::sqrt(std::max(1.0, a.area)) + 8.0;
    if (bounce) {
        Point L{0, 0, 0, false}; double R;
        bounceZone(a, seq, L, R);
        double d = std::hypot(L.x - cx, L.y - cy);
        if (d + R > r) { cx = (cx + L.x) / 2.0; cy = (cy + L.y) / 2.0; r = d / 2.0 + std::max(r, R); }
    }
    out = Roi::circle(cx, cy, std::min(0.35 * W, r));
    return true;
}

double ShotTracker::maxAreaHint() const { return active ? std::max(400.0, 10.0 * active->area) : -1.0; }

bool ShotTracker::headingOut(const Track& a, double fh) const {
    std::vector<Point> m = a.lastMeasured(3);
    if (m.size() < 2) return false;
    const Point& L = m.back(); const Point& P = m.front();
    double dt = (double)std::max<int64_t>(1, L.seq - P.seq);
    double vx = (L.x - P.x) / dt, vy = (L.y - P.y) / dt;
    double reach = 1.5 * std::hypot(vx, vy) + 0.5 * std::sqrt(std::max(1.0, L.area));
    return (L.y < reach && vy < 0) || (fh - L.y < reach && vy > 0) || (L.x < reach && vx < 0) || (W - L.x < reach && vx > 0);
}

int ShotTracker::bouncePick(int64_t seq, const Track& a, const std::vector<Candidate>& cands, const std::vector<bool>& used) const {
    Point L{0, 0, 0, false}; double R;
    bounceZone(a, seq, L, R);
    std::vector<Point> m = a.lastMeasured(4);
    if (m.size() < 3) return -1;
    double span = (double)std::max<int64_t>(1, m.back().seq - m.front().seq);
    double vy = (m.back().y - m.front().y) / span;
    double sp = std::hypot(m.back().x - m.front().x, m.back().y - m.front().y) / span;
    if (vy <= 0.5) return -1;
    int best = -1; double bp = pBounce;
    for (size_t i = 0; i < cands.size(); i++) {
        const Candidate& c = cands[i];
        if (used[i] || shadowy(c)) continue;
        if (c.p < bp) continue;
        double ratio = c.area / std::max(1.0, a.area);
        if (!(0.25 < ratio && ratio < 4.0)) continue;
        if (std::hypot(c.x - L.x, c.y - L.y) > R) continue;
        if (c.busy > 0.1 || !c.clean) continue;
        double gap = (double)std::max<int64_t>(1, seq - L.seq);
        if (std::hypot(c.x - L.x, c.y - L.y) / gap > 1.2 * sp + 2.0) continue;
        best = (int)i; bp = c.p;
    }
    return best;
}

bool ShotTracker::leftFrame(const Track& t, double fh) const {
    double px = t.x[0], py = t.x[1];
    if (-10 <= px && px <= W + 10 && -10 <= py && py <= fh + 10) return false;
    std::vector<Point> m = t.measured();
    if (m.size() < 2) return false;
    const Point& last = m.back(); const Point& pr = m[m.size() - 2];
    double step = std::hypot(last.x - pr.x, last.y - pr.y) / std::max<int64_t>(1, last.seq - pr.seq);
    double edge = std::min(std::min(last.x, W - last.x), std::min(last.y, fh - last.y));
    return edge < std::max(3.0 * step, 0.03 * W);
}

bool ShotTracker::looks(Track& t) const { return t.looksLikeBall(minTravel, minStep, useModel, pTrack, pRelax, slowOk, window, pWindow, winSlow); }

State ShotTracker::update(int64_t seq, std::vector<Candidate>& cands, int fh, const std::vector<Launch>& launches) {
    (void)launches;  // tracks tied to rest-spot launches are off in the app
    frameH = fh;
    for (auto& t : tentative) t->predict(seq);
    if (active) active->predict(seq);
    std::vector<bool> used(cands.size(), false);

    if (active) {
        Track& a = *active;
        int best = -1; double bd = 40.0;
        std::vector<Point> m = a.lastMeasured(4);
        std::vector<double> rec;
        for (size_t i = 1; i < m.size(); i++) rec.push_back(std::hypot(m[i].x - m[i - 1].x, m[i].y - m[i - 1].y) / std::max<int64_t>(1, m[i].seq - m[i - 1].seq));
        bool hasJump = !rec.empty();
        double maxJump = hasJump ? std::max(4.0 * median(rec), 0.04 * W) : 0;
        for (size_t i = 0; i < cands.size(); i++) {
            const Candidate& c = cands[i];
            double ratio = c.area / std::max(1.0, a.area);
            if (!(0.2 < ratio && ratio < 5.0)) continue;
            if (useModel && c.p < pKeep) continue;
            if (shadowy(c)) continue;
            if (hasJump) {
                int64_t gap = std::max<int64_t>(1, seq - m.back().seq);
                if (std::hypot(c.x - m.back().x, c.y - m.back().y) > maxJump * std::min<int64_t>(gap, jumpGapCap)) continue;
            }
            double d2 = a.gate(c);
            if (d2 < bd) { best = (int)i; bd = d2; }
        }
        bool bounced = false;
        if (best < 0 && bounce && a.bounces < 2 && a.misses <= 1) {
            best = bouncePick(seq, a, cands, used);
            bounced = best >= 0;
        }
        if (best >= 0) {
            if (bounced) { a.bounces++; a.restart(seq, cands[best]); events.push_back({seq, "bounce"}); }
            else a.correct(seq, cands[best]);
            used[best] = true;
            segments.back().points.push_back(a.points.back());
            state = State::TRACKING;
            if (a.still >= 5) endActive(seq, "stopped");
        } else {
            a.coast(seq);
            double px = a.x[0], py = a.x[1];
            if (edgeExit && headingOut(a, fh)) px = py = -1e6;
            int out = !(-20 <= px && px <= W + 20 && -20 <= py && py <= fh + 20);   // 1 out, 0 in, -1 handled
            if (out && bounce) {
                Point L = a.measured().back();
                out = std::min(std::min(L.x, W - L.x), std::min(L.y, fh - L.y)) < 0.06 * W;
                if (!out && a.misses > maxCoast) { endActive(seq, "lost"); out = -1; }
            }
            if (out == -1) {}
            else if (out) endActive(seq, "left the picture");
            else if (a.misses > maxCoast) endActive(seq, "lost");
            else state = State::UNCERTAIN;
        }
    }

    if (!active) {
        struct Pair { double d2; int ti, ci; };
        std::vector<Pair> pairs;
        if (!cands.empty() && !tentative.empty()) {
            for (size_t ti = 0; ti < tentative.size(); ti++) {
                Track& t = *tentative[ti];
                for (size_t ci = 0; ci < cands.size(); ci++) {
                    const Candidate& c = cands[ci];
                    double ratio = c.area / std::max(1.0, t.area);
                    double d2 = t.gate(c);
                    bool ok = d2 < 20.0 && ratio > 0.25 && ratio < 4.0 && !shadowy(c);
                    if (!useModel) ok = ok && c.clean;
                    if (ok && !used[ci]) pairs.push_back({d2, (int)ti, (int)ci});
                }
            }
        }
        std::sort(pairs.begin(), pairs.end(), [](const Pair& a, const Pair& b) {
            if (a.d2 != b.d2) return a.d2 < b.d2; if (a.ti != b.ti) return a.ti < b.ti; return a.ci < b.ci; });
        std::vector<bool> tookT(tentative.size(), false), tookC(cands.size(), false);
        for (auto& p : pairs) {
            if (tookT[p.ti] || tookC[p.ci]) continue;
            tookT[p.ti] = true; tookC[p.ci] = true;
            tentative[p.ti]->correct(seq, cands[p.ci]);
        }
        std::vector<std::unique_ptr<Track>> keep, exited;
        for (size_t ti = 0; ti < tentative.size(); ti++) {
            auto& t = tentative[ti];
            if (!tookT[ti]) {
                t->coast(seq);
                if (exitHits && leftFrame(*t, fh)) { exited.push_back(std::move(t)); continue; }
            }
            if (t->misses <= 1 && t->points.back().seq - t->points.front().seq < 3 * fps) keep.push_back(std::move(t));
        }
        tentative.swap(keep);
        if (!exited.empty() && (state == State::IDLE || state == State::DONE)) {
            int bi = -1;
            for (size_t i = 0; i < exited.size(); i++) {
                Track& t = *exited[i];
                if ((int)t.measured().size() >= exitHits && looks(t))
                    if (bi < 0 || t.hits > exited[bi]->hits) bi = (int)i;
            }
            if (bi >= 0) {
                auto t = std::move(exited[bi]);
                while (!t->points.empty() && !t->points.back().measured) t->points.pop_back();
                confirm(seq, std::move(t));
                events.push_back({seq, "ball left the picture before it was confirmed"});
                endActive(seq, "left the picture");
            }
        }
        for (size_t i = 0; i < cands.size(); i++) if (tookC[i]) used[i] = true;

        auto needed = [&](const Track& t) {
            (void)t;
            if (state == State::WAITING) return confirmHits;
            return confirmHits + 2;
        };
        std::vector<int> ready;
        for (size_t i = 0; i < tentative.size(); i++) {
            Track& t = *tentative[i];
            if (t.hits >= needed(t) && t.misses == 0 && looks(t)) ready.push_back((int)i);
        }
        if (!ready.empty() && state == State::WAITING && hasLastEnd && lastEnd.hasPoint) {
            std::vector<int> r2;
            for (int i : ready) {
                Point f = tentative[i]->measured().front();
                const Point& lp = lastEnd.p;
                bool ok = std::hypot(f.x - lp.x, f.y - lp.y) < 0.25 * W;
                if (!ok) {
                    double e = 0.08 * W;
                    ok = lastEnd.why == "left the picture" && std::min(std::min(f.x, W - f.x), std::min(f.y, fh - f.y)) < e;
                }
                if (ok) r2.push_back(i);
            }
            ready.swap(r2);
        }
        if (!ready.empty()) {
            int bi = ready[0];
            auto innovMean = [](const Track& t) { return t.innov.empty() ? 0.0 : mean(t.innov); };
            for (int i : ready) {
                const Track& t = *tentative[i]; const Track& b = *tentative[bi];
                if (t.hits > b.hits || (t.hits == b.hits && -innovMean(t) > -innovMean(b))) bi = i;
            }
            auto t = std::move(tentative[bi]);
            tentative.erase(tentative.begin() + bi);
            confirm(seq, std::move(t));
        }

        if (!active) {
            std::vector<Candidate> fresh;
            for (size_t i = 0; i < cands.size(); i++) if (!used[i]) fresh.push_back(cands[i]);
            for (const Candidate& c : fresh) {
                for (auto& sd : seeds) {
                    int64_t dt = seq - sd.first;
                    const Candidate& s = sd.second;
                    double d = std::hypot(c.x - s.x, c.y - s.y);
                    if (1.0 * dt <= d && d <= maxStep * dt) {
                        double ratio = c.area / std::max(1.0, s.area);
                        if (0.25 < ratio && ratio < 4.0) {
                            if (!useModel && !(c.clean && s.clean)) continue;
                            tentative.push_back(std::make_unique<Track>(seq, c, s, (int)dt, qAcc));
                        }
                    }
                }
            }
            if ((int)tentative.size() > maxTentative) {
                std::stable_sort(tentative.begin(), tentative.end(), [](const std::unique_ptr<Track>& a, const std::unique_ptr<Track>& b) {
                    if (a->hits != b->hits) return a->hits > b->hits; return a->points.back().seq > b->points.back().seq; });
                tentative.resize(maxTentative);
            }
            std::vector<std::pair<int64_t, Candidate>> ns;
            for (auto& sd : seeds) if (seq - sd.first < 2) ns.push_back(sd);
            for (auto& c : fresh) ns.push_back({seq, c});
            seeds.swap(ns);
        } else seeds.clear();
    }
    if (state == State::WAITING && hasWait && seq - waitSince > reentry) {
        state = State::DONE;
        events.push_back({seq, "shot finished"});
    }
    return state;
}

void ShotTracker::confirm(int64_t seq, std::unique_ptr<Track> t) {
    t->confirmed = true;
    bool fresh = state == State::IDLE || state == State::DONE;
    if (fresh) {
        if (!segments.empty()) history.push_back(segments);
        segments.clear();
        shotCount++;
        events.push_back({seq, "ball confirmed"});
    } else events.push_back({seq, "ball found again"});
    backFloor = INT64_MIN / 2;
    if (state == State::WAITING && !segments.empty() && !segments.back().points.empty())
        backFloor = segments.back().points.back().seq;
    std::vector<Point> pts = t->measured();
    active = std::move(t);
    if (backfill && !pts.empty()) {
        std::vector<Point> back = lookBack(pts);
        if (!back.empty()) { back.insert(back.end(), pts.begin(), pts.end()); pts.swap(back); events.push_back({seq, "found earlier frames"}); }
    }
    std::vector<Point> launch;
    if (findLaunch && look && !pts.empty() && fresh) {
        launch = findLaunchPath(pts);
        if (!launch.empty()) events.push_back({seq, "found the way up"});
    }
    if (!launch.empty()) segments.push_back(Segment{launch, "left the picture"});
    if (joins(pts)) {
        // lost for a moment and found again: one line, not two
        Segment& prev = segments.back();
        Point a = prev.points.back(); const Point& b = pts.front();
        for (int64_t s = a.seq + 1; s < b.seq; s++) {
            double f = (double)(s - a.seq) / (double)(b.seq - a.seq);
            Point q{s, a.x + (b.x - a.x) * f, a.y + (b.y - a.y) * f, false};
            q.area = a.area;
            prev.points.push_back(q);
        }
        prev.points.insert(prev.points.end(), pts.begin(), pts.end());
        prev.endReason.clear();
        events.push_back({seq, "joined a gap"});
    } else segments.push_back(Segment{pts, ""});
    tentative.clear(); seeds.clear();
    state = State::TRACKING; hasWait = false;
}

// Is this path the same flight as the one just lost? Only a short gap, with
// both ends well inside the picture, that the ball could cover.
bool ShotTracker::joins(const std::vector<Point>& pts) const {
    if (state != State::WAITING || !joinGap || segments.empty() || pts.empty()) return false;
    const Segment& prev = segments.back();
    if (prev.endReason != "lost" || prev.points.empty()) return false;
    const Point& a = prev.points.back(); const Point& b = pts.front();
    int64_t gap = b.seq - a.seq;
    if (gap < 1 || gap > joinGap) return false;
    double e = 0.03 * W;
    for (const Point* q : {&a, &b})
        if (std::min(std::min(q->x, W - q->x), std::min(q->y, frameH - q->y)) < e) return false;
    double sp = 0;
    auto speed = [&](const Point& u, const Point& v) { sp = std::max(sp, std::hypot(v.x - u.x, v.y - u.y) / std::max<int64_t>(1, v.seq - u.seq)); };
    size_t n = prev.points.size();
    if (n >= 2) speed(prev.points[n > 4 ? n - 4 : 0], a);
    if (pts.size() >= 2) speed(b, pts[std::min<size_t>(3, pts.size() - 1)]);
    return std::hypot(b.x - a.x, b.y - a.y) <= (2.0 * sp + 0.002 * W) * gap;
}

std::vector<Point> ShotTracker::lookBack(const std::vector<Point>& pts) {
    std::vector<Point> got = pts, back;
    int misses = 0;
    int64_t s = got.front().seq - 1;
    int limit = recentMax;
    while (s > backFloor && misses < backMisses && (int)back.size() < limit && got.front().seq - s <= limit) {
        size_t nu = std::min<size_t>(6, got.size());
        std::vector<double> tt, xs, ys, areas;
        for (size_t i = 0; i < nu; i++) { tt.push_back((double)got[i].seq); xs.push_back(got[i].x); ys.push_back(got[i].y); areas.push_back(got[i].area); }
        int deg = nu >= 5 ? 2 : 1;
        double px = polyfit(tt, xs, deg).at((double)s), py = polyfit(tt, ys, deg).at((double)s);
        double step = nu >= 2 ? std::hypot(got[1].x - got[0].x, got[1].y - got[0].y) / std::max<int64_t>(1, got[1].seq - got[0].seq) : 0;
        double diam = std::sqrt(std::max(1.0, got[0].area));
        double r = std::max(std::max(12.0, 0.5 * step), 1.5 * diam) * (1.0 + 0.5 * misses);
        std::vector<Candidate> cands;
        if (!look || !look->detectPast(s, Roi::circle(px, py, r + 2.0 * diam), cands)) break;
        const Candidate* best = nullptr; double bd = r;
        double ref = median(areas);
        double polar = 0; bool usePolar = backPolar;
        if (usePolar) { double sum = 0; for (size_t i = 0; i < nu; i++) sum += got[i].up; polar = sum / nu; }
        for (const Candidate& c : cands) {
            if (c.p < pBack || shadowy(c)) continue;
            if (usePolar && c.hasFeat && c.feat[9] > backPolarSat && ((polar >= 0.5 && c.feat[7] < 0.5) || (polar < 0.5 && c.feat[7] >= 0.5) || c.feat[10] < backDark)) continue;
            double ratio = c.area / std::max(1.0, ref);
            if (!(backAreaLo < ratio && ratio < backAreaHi)) continue;
            double dd = std::hypot(c.x - px, c.y - py);
            if (dd < bd) { best = &c; bd = dd; }
        }
        if (!best) misses++;
        else { misses = 0; Point q = mkpt(s, *best); got.insert(got.begin(), q); back.insert(back.begin(), q); }
        s--;
    }
    return back;
}

bool ShotTracker::headsOutTop(const std::vector<Point>& chain, double vIn) const {
    if (chain.size() < 3) return false;
    const Point& a = chain[chain.size() - 3]; const Point& b = chain.back();
    double vy = (b.y - a.y) / std::max<int64_t>(1, b.seq - a.seq);
    if (vy > -std::max(2.0, 0.2 * vIn)) return false;
    return b.y + 3.0 * vy <= 0.0;
}

std::vector<Point> ShotTracker::findLaunchPath(const std::vector<Point>& pts) {
    double Hh = frameH;
    const Point& first = pts.front();
    std::vector<Point> m(pts.begin(), pts.begin() + std::min<size_t>(4, pts.size()));
    if (m.size() < 3 || first.y > 0.12 * Hh || m.back().y <= first.y) return {};
    double vIn = std::hypot(m.back().x - first.x, m.back().y - first.y) / std::max<int64_t>(1, m.back().seq - first.seq);
    double half = launchHalf * W;
    bool hasPrev = false; std::vector<Candidate> prev;
    int64_t s = first.seq - 1, stop = first.seq - recentMax;
    while (s > stop) {
        std::vector<Candidate> raw;
        if (!look->detectPast(s, Roi::rect(first.x - half, 0.0, first.x + half, 0.2 * Hh), raw)) break;
        std::vector<Candidate> cands;
        for (auto& c : raw)
            if (c.p >= pLaunch && !shadowy(c) && c.y < 0.2 * Hh && 0.25 < c.area / std::max(1.0, first.area) && c.area / std::max(1.0, first.area) < 4.0)
                cands.push_back(c);
        if (hasPrev && !cands.empty() && !prev.empty()) {
            bool found = false; double bs = 0; Candidate b0, b1;
            for (auto& c1 : prev) for (auto& c0 : cands) {
                double d = std::hypot(c1.x - c0.x, c1.y - c0.y);
                if (c0.y - c1.y < 2.0 || !(0.3 * vIn <= d && d <= 3.0 * vIn)) continue;
                double sc = c0.p + c1.p - std::fabs(d - vIn) / std::max(1.0, vIn);
                if (!found || sc > bs) { found = true; bs = sc; b0 = c0; b1 = c1; }
            }
            if (found) {
                std::vector<Point> seed = {mkpt(s, b0), mkpt(s + 1, b1)};
                std::vector<Point> chain = lookBack(seed);
                chain.insert(chain.end(), seed.begin(), seed.end());
                double mp = 0; for (auto& q : chain) mp += q.p; mp /= chain.size();
                if ((int)chain.size() >= launchMin && mp >= pLaunchMean && headsOutTop(chain, vIn)) return chain;
            }
        }
        prev = cands; hasPrev = true;
        s--;
    }
    return {};
}

void ShotTracker::endActive(int64_t seq, const std::string& why) {
    segments.back().endReason = why;
    events.push_back({seq, "segment ended: " + why});
    active.reset(); tentative.clear(); seeds.clear();
    std::vector<Point> m;
    for (auto& p : segments.back().points) if (p.measured) m.push_back(p);
    if (m.size() > 4) m.erase(m.begin(), m.end() - 4);
    double speed = m.size() >= 2 ? std::hypot(m.back().x - m.front().x, m.back().y - m.front().y) / std::max<int64_t>(1, m.back().seq - m.front().seq) : 0.0;
    lastEnd.why = why; lastEnd.hasPoint = !m.empty(); if (!m.empty()) lastEnd.p = m.back(); lastEnd.speed = speed; hasLastEnd = true;
    if (why == "stopped" || (why == "lost" && speed < slowEnd * W)) { state = State::DONE; events.push_back({seq, "shot finished"}); }
    else { state = State::WAITING; waitSince = seq; hasWait = true; }
}

std::vector<std::vector<TrailPoint>> ShotTracker::trail() const {
    std::vector<std::vector<TrailPoint>> o;
    for (auto& s : segments) { std::vector<TrailPoint> v; for (auto& p : s.points) v.push_back({p.seq, p.x, p.y}); o.push_back(v); }
    return o;
}

std::vector<std::vector<std::vector<TrailPoint>>> ShotTracker::allShots() const {
    std::vector<std::vector<std::vector<TrailPoint>>> o;
    auto conv = [](const std::vector<Segment>& shot) {
        std::vector<std::vector<TrailPoint>> r;
        for (auto& s : shot) { std::vector<TrailPoint> v; for (auto& p : s.points) v.push_back({p.seq, p.x, p.y}); r.push_back(v); }
        return r;
    };
    for (auto& h : history) o.push_back(conv(h));
    if (!segments.empty()) o.push_back(conv(segments));
    return o;
}

bool ShotTracker::current(double& x, double& y, bool& measured) const {
    if (!active) return false;
    const Point& p = active->points.back();
    x = p.x; y = p.y; measured = p.measured;
    return true;
}

// ================================================================ clean-up
static const int CLEAN_BASES[] = {-40, -30, -25, -20, -16, -12, -9, -6, -4, -2};

CleanUp::CleanUp(MotionDetector& d, ShotTracker& t) : det(d), trk(t) {
    k = trk.fps / 50.0;
    wait = (int)std::nearbyint(25 * k);
    hMax = 22 * k;
}

void CleanUp::step(int64_t seq) {
    if (!on) return;
    if (trk.shotCount < shot) { shot = trk.shotCount; busy = false; }   // tracker was reset
    std::vector<Segment>& segs = trk.shotSegments();
    if (!busy) {
        if (trk.shotCount == shot || segs.empty() || segs[0].points.empty()) return;
        int64_t f = segs[0].points[0].seq;
        if (seq < f + wait) return;
        shot = trk.shotCount; busy = true; first = f; stage = 0; after = det.grey; spots.clear();
    }
    if (trk.shotCount != shot) { busy = false; return; }                // the next shot has begun
    const int n = sizeof(CLEAN_BASES) / sizeof(CLEAN_BASES[0]);
    if (stage < n) { compare((int)std::floor(CLEAN_BASES[stage] * k + 0.5)); stage++; return; }
    busy = false;
    std::vector<Point>& pts = segs[0].points;
    std::vector<Point> add = fill(pts);
    if (!add.empty()) {
        pts.insert(pts.begin(), add.begin(), add.end());
        trk.events.push_back({seq, "cleaned up the start"});
    }
}

void CleanUp::finish(int64_t seq) {
    std::vector<Segment>& segs = trk.shotSegments();
    if (on && !busy && trk.shotCount > shot && !segs.empty() && !segs[0].points.empty()) {
        int64_t f = segs[0].points[0].seq;
        if (seq >= f + wait / 2) { seq = std::max<int64_t>(seq, f + wait); step(seq); }
    }
    while (busy) step(seq);
}

void CleanUp::compare(int base) {
    int64_t b = first + base;
    const BufFrame* fb = det.buffered(b); const BufFrame* f2 = det.buffered(b - 2);
    if (!fb || !f2) return;
    const Grey& gb = fb->grey; const Grey& g2 = f2->grey;
    int w = gb.w, h = gb.h;
    // changed pixels, opened with a 3x3 square (erode = dilate of the inverse)
    Grey inv(w, h);
    for (int y = 0; y < h; y++) {
        const uint8_t* p = gb.row(y); const uint8_t* a = after.row(y); uint8_t* o = inv.row(y);
        for (int x = 0; x < w; x++) o[x] = ((int)p[x] - (int)a[x] > thr) ? 0 : 255;
    }
    Grey m = dilate3(inv);
    for (auto& v : m.d) v = (uint8_t)(255 - v);
    m = dilate3(m);
    std::vector<int> lab;
    std::vector<CCStat> st = components(m, lab);
    std::vector<const BufFrame*> later;
    for (int64_t q = b; q < first + 6; q++) later.push_back(det.buffered(q));
    for (size_t i = 1; i < st.size(); i++) {
        const CCStat& c = st[i];
        int big = std::max(c.width, c.height), small = std::min(c.width, c.height);
        if (c.area < minArea || c.area > maxAreaFrac * w * h || big > maxAspect * small || c.area < minFill * c.width * c.height) continue;
        std::vector<std::pair<int, int>> on;
        for (int y = c.top; y < c.top + c.height; y++) for (int x = c.left; x < c.left + c.width; x++)
            if (lab[(size_t)y * w + x] == (int)i) on.push_back({x, y});
        double con = 0, mov = 0, s = 0;
        for (auto& q : on) {
            int v = gb.at(q.first, q.second);
            con += v - (int)after.at(q.first, q.second);
            mov += std::abs(v - (int)g2.at(q.first, q.second));
            s += fb->sat.at(q.first, q.second);
        }
        con /= on.size(); mov /= on.size(); s /= on.size() * 255.0;
        if (con < minCon || mov > 0.15 * con || s > maxSat) continue;
        int64_t last = b;
        for (size_t j = 0; j < later.size(); j++) {
            if (!later[j]) continue;
            double e = 0;
            for (auto& q : on) e += std::abs((int)later[j]->grey.at(q.first, q.second) - (int)gb.at(q.first, q.second));
            if (e / on.size() < 0.35 * con) last = b + (int64_t)j;
        }
        double asp = (double)big / small;
        double sc = con * std::sqrt((double)c.area) * (1.0 - s) * std::max(0.0, 1.0 - 1.2 * (asp - 1.0));
        bool known = false;
        for (Spot& sp : spots) {
            if (std::hypot(c.cx - sp.x, c.cy - sp.y) > 6.0) continue;
            sp.seen++; sp.last.push_back(last);
            if (sc > sp.score) { sp.x = c.cx; sp.y = c.cy; sp.area = c.area; sp.score = sc; }
            known = true; break;
        }
        if (!known) spots.push_back(Spot{c.cx, c.cy, c.area, sc, 1, {last}});
    }
}

bool CleanUp::restSpot(const std::vector<Point>& pts, double& ox, double& oy, int64_t& olast) const {
    double s = det.scale;
    double px = (pts[0].x + 0.5) * s - 0.5, py = (pts[0].y + 0.5) * s - 0.5;
    const Point& e = pts[std::min<size_t>(4, pts.size() - 1)];
    double dt = (double)std::max<int64_t>(1, e.seq - pts[0].seq);
    double vx = (e.x - pts[0].x) * s / dt, vy = (e.y - pts[0].y) * s / dt, speed = std::hypot(vx, vy);
    double big = std::max(det.ww, det.wh), bestScore = 0;
    bool have = false, bestNear = false;
    for (const Spot& sp : spots) {
        std::vector<int64_t> l = sp.last; std::sort(l.begin(), l.end());
        int64_t last = l[l.size() / 2], gap = first - last;
        if (sp.seen < minSeen || gap < 0 || gap > hMax || sp.score < minScore) continue;
        double dx = px - sp.x, dy = py - sp.y, dist = std::hypot(dx, dy);
        bool near = dist < 0.8 * std::sqrt((double)sp.area);
        if (!near) {
            if (dist > maxStep * big * std::max<int64_t>(1, gap) / k) continue;
            double cs = (dx * vx + dy * vy) / std::max(1e-6, dist * speed);
            bool sure = sp.score > sureScore;
            if (cs < minCos && !(sure && sp.seen >= 4)) continue;
            if (cs >= minCos && !sure && dist < 0.4 * speed * gap) continue;
        }
        if (!have || sp.score > bestScore) { have = true; bestScore = sp.score; bestNear = near; ox = sp.x; oy = sp.y; olast = last; }
    }
    return have && !bestNear;
}

std::vector<Point> CleanUp::fill(const std::vector<Point>& pts) {
    if (pts.size() < 3 || pts[0].seq != first) return {};
    double rx, ry; int64_t last;
    if (!restSpot(pts, rx, ry, last) || last >= first) return {};
    double s = det.scale;
    rx = (rx + 0.5) / s - 0.5; ry = (ry + 0.5) / s - 0.5;
    double t0 = (double)last + 0.5 - (double)first;      // it left between two frames
    size_t nn = std::min<size_t>(5, pts.size());
    std::vector<double> areas;
    for (size_t i = 0; i < std::min<size_t>(6, pts.size()); i++) areas.push_back(pts[i].area);
    double area = median(areas);
    std::map<int, std::pair<double, double>> found;      // frame -> sighting
    double c[2][3];                                      // a*f*f + b*f + c, for x and y
    auto curve = [&]() {
        struct R { double t, x, y, w; };
        std::vector<R> r{{t0, rx, ry, 3.0}};
        for (size_t i = 0; i < nn; i++) r.push_back({(double)(pts[i].seq - first), pts[i].x, pts[i].y, i ? 1.0 : 3.0});
        for (auto& f : found) r.push_back({(double)f.first, f.second.first, f.second.second, 2.0});
        double A[3][5] = {{0}};
        for (auto& q : r) {
            double v[3] = {q.t * q.t, q.t, 1.0}, w2 = q.w * q.w;
            for (int i = 0; i < 3; i++) {
                for (int j = 0; j < 3; j++) A[i][j] += w2 * v[i] * v[j];
                A[i][3] += w2 * v[i] * q.x; A[i][4] += w2 * v[i] * q.y;
            }
        }
        for (int i = 0; i < 3; i++) {
            int p = i;
            for (int j = i + 1; j < 3; j++) if (std::fabs(A[j][i]) > std::fabs(A[p][i])) p = j;
            if (p != i) for (int q = 0; q < 5; q++) std::swap(A[i][q], A[p][q]);
            for (int j = 0; j < 3; j++) {
                if (j == i) continue;
                double f = A[j][i] / A[i][i];
                for (int q = i; q < 5; q++) A[j][q] -= f * A[i][q];
            }
        }
        for (int i = 0; i < 3; i++) { c[0][i] = A[i][3] / A[i][i]; c[1][i] = A[i][4] / A[i][i]; }
    };
    auto at = [&](int a, double f) { return c[a][0] * f * f + c[a][1] * f + c[a][2]; };
    curve();
    if (pFill < 1) for (int f = -1; f > (int)(last - first); f--) {
        double x = at(0, f), y = at(1, f), r = fillR / s, bd = r;
        std::vector<Candidate> cands;
        det.detectPast(first + f, Roi::circle(x, y, r), cands);
        const Candidate* best = nullptr;
        for (const Candidate& q : cands) {
            double ratio = q.area / std::max(1.0, area);
            if (q.p < pFill || shadowy(q) || !(0.125 < ratio && ratio < 8)) continue;
            double d = std::hypot(q.x - x, q.y - y);
            if (d < bd) { best = &q; bd = d; }
        }
        if (best) { found[f] = {best->x, best->y}; curve(); }
    }
    // the curve, shifted to pass exactly through what was seen
    struct K { double t, x, y; };
    std::vector<K> kn{{t0, rx - at(0, t0), ry - at(1, t0)}};
    for (auto& f : found) kn.push_back({(double)f.first, f.second.first - at(0, f.first), f.second.second - at(1, f.first)});
    kn.push_back({0.0, pts[0].x - at(0, 0), pts[0].y - at(1, 0)});
    std::vector<Point> out;
    auto add = [&](int64_t q, double x, double y) { Point p{q, x, y, false}; p.area = area; out.push_back(p); };
    add(last, rx, ry);
    for (int f = (int)(last - first) + 1; f < 0; f++) {
        size_t i = 1;
        while (i + 1 < kn.size() && kn[i].t < f) i++;
        double u = (f - kn[i - 1].t) / (kn[i].t - kn[i - 1].t);
        add(first + f, at(0, f) + kn[i - 1].x + u * (kn[i].x - kn[i - 1].x), at(1, f) + kn[i - 1].y + u * (kn[i].y - kn[i - 1].y));
    }
    return out;
}

// ================================================================ pipeline
FingaCore::FingaCore(int w, int h, double fps, int workW) : width(w), height(h), det(w, h, workW), trk(fps, w), clean(det, trk) {
    det.bufMax = (size_t)trk.recentMax + 3;
    trk.look = &det;
    trk.joinGap = (int)std::nearbyint(0.3 * fps);
}

bool FingaCore::loadModel(const std::string& json, std::string* err) {
    BallModel m;
    if (!m.load(json, err)) return false;
    model = std::move(m);
    det.model = &model;
    // the patch network is right far more often than the old classifier, so
    // it needs less proof from the path (tracker.py use_net_settings)
    bool n = model.isNet();
    trk.pTrack = n ? 0.75 : 0.9; trk.pRelax = n ? 0.85 : 0.92;
    trk.window = n ? 6 : 0; trk.pWindow = 0.95; trk.winSlow = n ? 0.4 : 1.0;
    return true;
}

#ifdef FT_PROFILE
}
#include <chrono>
#include <cstdio>
namespace finga {
static double tnow() { return std::chrono::duration<double, std::milli>(std::chrono::steady_clock::now().time_since_epoch()).count(); }
double prof[4];
#define PT(i) prof[i] += tnow() - _t; _t = tnow();
#else
#define PT(i)
#endif
State FingaCore::process(const uint8_t* px, int stride, int ch, int64_t seq) {
#ifdef FT_PROFILE
    double _t = tnow();
#endif
    bool ready = det.push(px, stride, ch, seq);
    PT(0)
    if (!rest) rest = std::make_unique<RestWatch>(det.scale, det.wh, det.ww);
    rest->update(seq, det.grey, trk.hasActive());
    PT(1)
    std::vector<Launch> launches = rest->recent(seq, trk.launchWindow);
    std::vector<Zone> zones;
    for (auto& L : launches) zones.push_back({L.x, L.y, std::max(6.0 * L.r, trk.launchR) + trk.maxStep});
    Roi roi;
    bool hasRoi = trk.searchRoi(seq, roi);
    std::vector<Candidate> cands;
    if (ready) cands = det.detect(roi, trk.maxAreaHint(), !hasRoi, zones, {});
    PT(2)
    framesSeen++;
    if (framesSeen >= 3 && cands.size() <= 6)
        for (auto& c : cands) c = det.refine(c);
    State st_ = trk.update(seq, cands, height, launches);
    clean.step(seq);
    PT(3)
    return st_;
}

bool FingaCore::setParam(const std::string& n, double v) {
#define FT_P(obj, f) if (n == #f) { obj.f = (decltype(obj.f))v; return true; }
    FT_P(det, pMin) FT_P(det, pHint) FT_P(det, pUnclean) FT_P(det, maxBlobs)
    FT_P(trk, pTrack) FT_P(trk, pRelax) FT_P(trk, pBack) FT_P(trk, pKeep) FT_P(trk, slowOk) FT_P(trk, pBounce)
    FT_P(trk, pLaunch) FT_P(trk, pLaunchMean) FT_P(trk, confirmHits) FT_P(trk, minTravel) FT_P(trk, maxCoast)
    FT_P(trk, window) FT_P(trk, pWindow) FT_P(trk, winSlow) FT_P(trk, backMisses) FT_P(trk, slowEnd) FT_P(trk, minStep) FT_P(trk, backDark) FT_P(trk, backPolarSat)
    FT_P(trk, joinGap) FT_P(clean, on) FT_P(clean, pFill) FT_P(clean, fillR) FT_P(clean, minScore) FT_P(clean, sureScore) FT_P(clean, minCos) FT_P(clean, maxSat) FT_P(clean, minSeen) FT_P(clean, wait)
#undef FT_P
    return false;
}

}  // namespace finga
