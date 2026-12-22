// Finga Tracer Live: the tracker core in portable C++ (no OpenCV, no other
// libraries), so it runs on iPhone and can be checked against the Python
// version on the same clips. A line-for-line port of fingatracer_live
// (detector.py, restwatch.py, tracker.py, model.py) with the app's defaults.
//
//   FingaCore core(width, height, fps);
//   core.loadModel(jsonText);              // ball_model.json
//   core.process(pixels, stride, 4, seq);  // BGRA (iPhone) or 3 = BGR
//   core.trail();                          // measured points, one list per segment
#pragma once

#include <cstdint>
#include <deque>
#include <map>
#include <memory>
#include <string>
#include <vector>

namespace finga {

struct Grey {
    int w = 0, h = 0;
    std::vector<uint8_t> d;
    Grey() {}
    Grey(int w_, int h_) : w(w_), h(h_), d((size_t)w_ * h_, 0) {}
    uint8_t* row(int y) { return d.data() + (size_t)y * w; }
    const uint8_t* row(int y) const { return d.data() + (size_t)y * w; }
    uint8_t at(int x, int y) const { return d[(size_t)y * w + x]; }
};

struct FloatImg {
    int w = 0, h = 0;
    std::vector<float> d;
    FloatImg() {}
    FloatImg(int w_, int h_) : w(w_), h(h_), d((size_t)w_ * h_, 0.f) {}
    float at(int x, int y) const { return d[(size_t)y * w + x]; }
};

struct Candidate {
    double x = 0, y = 0, area = 0, w = 0, h = 0, strength = 0, busy = 0;
    bool clean = true;
    float feat[12] = {0};
    bool hasFeat = false;
    double p = 1.0;
    bool hint = false;
};

// ---------------------------------------------------------------- model
class BallModel {
public:
    bool load(const std::string& json, std::string* err = nullptr);
    double predict(const float* f) const;
    // patch network (net.py): 12 features + 4 x 32 x 32 picture around the blob
    double predictPatch(const float* f, const uint8_t* patch) const;
    bool isNet() const { return net; }
    bool ok() const { return net || !trees.empty(); }
    int nTrees() const { return net ? 1 : (int)trees.size(); }
    static const int PS = 32;
private:
    bool net = false;
    struct Conv { int in = 0, out = 0; std::vector<float> w, b; };   // w: y,x,in,out
    struct Dense { int in = 0, out = 0; std::vector<float> w, b; };  // w: out,in
    Conv conv[3]; Dense fc[2]; std::vector<int> netFeats;
    struct Tree {
        std::vector<int> feature, left, right;
        std::vector<double> threshold, value;
        std::vector<uint8_t> leaf, nanLeft;
    };
    double base = 0;
    std::vector<Tree> trees;
};

// ---------------------------------------------------------------- detector
struct BufFrame {
    int64_t seq;
    Grey grey;     // working-res blurred grey
    Grey sat;      // working-res saturation x255
    FloatImg act;  // recent-motion map snapshot
};

struct Roi {
    enum Kind { NONE, CIRCLE, RECT } kind = NONE;
    double a = 0, b = 0, c = 0, d = 0;  // circle: cx, cy, r; rect: x0, y0, x1, y1
    static Roi circle(double cx, double cy, double r) { Roi o; o.kind = CIRCLE; o.a = cx; o.b = cy; o.c = r; return o; }
    static Roi rect(double x0, double y0, double x1, double y1) { Roi o; o.kind = RECT; o.a = x0; o.b = y0; o.c = x1; o.d = y1; return o; }
};

struct Zone { double x, y, r; };

class MotionDetector {
public:
    MotionDetector(int fullW, int fullH, int workW = 1280);
    // returns true once 3 frames exist
    bool push(const uint8_t* px, int stride, int channels, int64_t seq);
    std::vector<Candidate> detect(const Roi& roi, double maxAreaFull, bool suppressBodies,
                                  const std::vector<Zone>& zones, const std::vector<Zone>& hints,
                                  double* thrOut = nullptr);
    bool detectPast(int64_t seq, const Roi& roi, std::vector<Candidate>& out);
    Candidate refine(const Candidate& c) const;

    const BallModel* model = nullptr;
    double pMin = 0.5, pHint = 0.2, pUnclean = 0.95;
    bool hasPUnclean = true;
    bool keepAll = false;
    int maxBlobs = 16;
    double maxAspect = 6.0;
    size_t bufMax = 0;           // 0 = no buffer of past frames
    std::vector<Candidate> lastAll;

    double scale;
    int k, ww, wh, fullW, fullH;
    Grey grey;                   // current working grey (blurred)
    double noise;
    const BufFrame* buffered(int64_t seq) const;   // nullptr if it's gone
private:
    double minThresh = 12.0, isolation = 0.06;
    int minArea = 3;
    double maxArea, bodyArea;
    int bodyMargin;
    std::deque<Grey> hist;       // last 3 working greys
    std::deque<Grey> fullGrey;   // last 3 full-res greys (unblurred), for refine
    // current frame, for colour
    const uint8_t* curPx = nullptr; int curStride = 0, curCh = 4;
    const Grey* pastSat = nullptr;  // set while searching a buffered frame
    Grey curSat; bool curSatOk = false;  // colourfulness of the current frame
    void cutPatch(const Candidate& c, const Grey& sat, uint8_t* out) const;
    int actS = 8;
    FloatImg activity;
    double actAlpha = 0.06;
    int actWarmup = 25, actFrames = 0;
    std::deque<FloatImg> actLag;
    std::deque<BufFrame> buf;
    double satAt(double fx, double fy, int bw, int bh) const;
};

// ---------------------------------------------------------------- rest watch
struct Launch { int64_t seq; double x, y, r; };

class RestWatch {
public:
    RestWatch(double scale, int wh, int ww);
    void update(int64_t seq, const Grey& g, bool active);
    std::vector<Launch> recent(int64_t seq, int window) const;
private:
    struct Spot { double x, y, r; int wx, wy, wr; Grey tmpl; int seen; int64_t firstSeq; int gone = 0; };
    void scan(int64_t seq, const Grey& g);
    double s; int ww, wh;
    FloatImg bg; bool hasBg = false;
    double alpha = 0.02; int scanEvery = 5, lift = 22, minA = 3, maxA = 400, maxSpots = 40;
    double goneThresh = 28.0;
    std::vector<Spot> spots;
    std::vector<Launch> launches;
    int64_t n = 0;
};

// ---------------------------------------------------------------- tracker
struct Point {
    int64_t seq; double x, y; bool measured;
    double area = 0, busy = 0, strength = 0, p = 1.0, contrast = 0, sat = 0;
    bool clean = true; double up = 1.0;
};

struct Segment { std::vector<Point> points; std::string endReason; };

struct TrailPoint { int64_t seq; double x, y; };

class Track;

enum class State { IDLE, TRACKING, UNCERTAIN, WAITING, DONE };
const char* stateName(State s);

class ShotTracker {
public:
    ShotTracker(double fps, int frameW);
    ~ShotTracker();
    void reset();
    bool searchRoi(int64_t seq, Roi& out);
    double maxAreaHint() const;   // <0 = none
    State update(int64_t seq, std::vector<Candidate>& cands, int frameH, const std::vector<Launch>& launches);
    std::vector<std::vector<TrailPoint>> trail() const;
    std::vector<std::vector<std::vector<TrailPoint>>> allShots() const;
    bool current(double& x, double& y, bool& measured) const;
    bool hasActive() const { return active != nullptr; }
    std::vector<std::pair<int64_t, std::string>> events;

    // settings (app defaults)
    double fps; double W;
    int confirmHits; double minTravel, maxStep, minStep; int maxCoast, reentry;
    double qAcc = 0.6; int maxTentative = 80;
    bool useModel = true; double pTrack = 0.9, pRelax = 0.92, slowEnd = 0.0025, pBack = 0.3, pKeep = 0.2, slowOk = 0.5;
    int window = 0; double pWindow = 0.95, winSlow = 1.0;   // confirm on the last points only (see looksLikeBall)
    bool edgeExit = true; int jumpGapCap = 3;
    bool bounce = true; double pBounce = 0.9;
    bool findLaunch = true; double pLaunch = 0.5, pLaunchMean = 0.7; int launchMin = 5; double launchHalf = 0.3;
    bool backPolar = true; double backDark = -0.03; double backAreaLo = 1.0 / 6.0, backAreaHi = 6.0;
    double backPolarSat = 0.33;  // shadow tests only on mat-coloured blobs (a ball can darken a bright ceiling)
    int backMisses = 3, exitHits = 5;
    int launchWindow; double launchR;
    bool backfill = true;
    int recentMax;
    MotionDetector* look = nullptr;  // buffered-frame search
    State state = State::IDLE;
    int joinGap = 0;     // >0: join two stretches of a shot at most this many frames apart
    int shotCount = 0;   // shots started since the last reset
    std::vector<Segment>& shotSegments() { return segments; }
private:
    std::vector<std::unique_ptr<Track>> tentative;
    std::unique_ptr<Track> active;
    std::vector<Segment> segments;
    std::vector<std::vector<Segment>> history;
    std::vector<std::pair<int64_t, Candidate>> seeds;
    int64_t waitSince = 0; bool hasWait = false;
    double frameH = 0;
    int64_t backFloor;
    struct LastEnd { std::string why; bool hasPoint = false; Point p{0,0,0,false}; double speed = 0; };
    LastEnd lastEnd; bool hasLastEnd = false;

    void confirm(int64_t seq, std::unique_ptr<Track> t);
    void endActive(int64_t seq, const std::string& why);
    std::vector<Point> lookBack(const std::vector<Point>& pts);
    std::vector<Point> findLaunchPath(const std::vector<Point>& pts);
    bool headsOutTop(const std::vector<Point>& chain, double vIn) const;
    bool headingOut(const Track& a, double fh) const;
    void bounceZone(const Track& a, int64_t seq, Point& L, double& R) const;
    int bouncePick(int64_t seq, const Track& a, const std::vector<Candidate>& cands, const std::vector<bool>& used) const;
    bool leftFrame(const Track& t, double fh) const;
    bool looks(Track& t) const;
    bool joins(const std::vector<Point>& pts) const;
};

// ---------------------------------------------------------------- clean-up
// Half a second after a shot is first seen, go back over its start: find
// where the ball sat (there before the hit, gone after it), when it left, and
// fill the frames between that spot and the first tracked point.
// Same as fingatracer_live/cleanup.py; change both together.
class CleanUp {
public:
    CleanUp(MotionDetector& d, ShotTracker& t);
    void step(int64_t seq);      // once per frame, after the tracker
    void finish(int64_t seq);    // the video ended: do now what was still to come
    bool on = true;
    double k; int wait; double hMax;
    int thr = 14, minArea = 40; double maxAreaFrac = 0.004;
    double maxAspect = 1.6, minFill = 0.6, maxSat = 0.29, minCon = 20.0;
    int minSeen = 3; double minScore = 200.0, sureScore = 900.0, minCos = 0.6, maxStep = 0.18;
    double pFill = 0.5, fillR = 20.0;
private:
    struct Spot { double x, y; int area; double score; int seen; std::vector<int64_t> last; };
    MotionDetector& det; ShotTracker& trk;
    int shot = 0; bool busy = false;
    int64_t first = 0; int stage = 0; Grey after; std::vector<Spot> spots;
    void compare(int base);
    bool restSpot(const std::vector<Point>& pts, double& x, double& y, int64_t& last) const;
    std::vector<Point> fill(const std::vector<Point>& pts);
};

// ---------------------------------------------------------------- whole pipeline
class FingaCore {
public:
    FingaCore(int width, int height, double fps, int workW = 1280);
    bool loadModel(const std::string& json, std::string* err = nullptr);
    // one camera frame (BGRA: channels = 4, BGR: 3). seq = frame number.
    State process(const uint8_t* px, int stride, int channels, int64_t seq);
    void finish(int64_t seq) { clean.finish(seq); }   // no more frames are coming
    void clear() { trk.reset(); }
    std::vector<std::vector<TrailPoint>> trail() const { return trk.trail(); }
    std::vector<std::vector<std::vector<TrailPoint>>> allShots() const { return trk.allShots(); }
    bool current(double& x, double& y, bool& m) const { return trk.current(x, y, m); }
    State state() const { return trk.state; }
    const std::vector<std::pair<int64_t, std::string>>& events() const { return trk.events; }
    int modelTrees() const { return model.nTrees(); }
    bool modelIsNet() const { return model.isNet(); }
    bool setParam(const std::string& name, double v);   // for tools/ftbench tuning runs
    int width, height;
private:
    BallModel model;
    MotionDetector det;
    ShotTracker trk;
    CleanUp clean;
    std::unique_ptr<RestWatch> rest;
    int framesSeen = 0;
};

}  // namespace finga
