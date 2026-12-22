# Finga Tracer for iPhone

The live tracer as an iPhone app. It runs the same tracker as the Python
version (`realtime/fingatracer_live`), ported to C++ so it is fast enough on
the phone, with a SwiftUI screen around it.

## Put it on your iPhone (Xcode)

1. Open `FingaTracer.xcodeproj` in Xcode.
2. Click the blue **FingaTracer** project at the top left, then
   **Signing & Capabilities**, and pick your Apple ID under **Team**
   (Xcode > Settings > Accounts adds one; a free Apple ID works).
   If Xcode says the bundle id is taken, change it to something like
   `com.yourname.fingatracer`.
3. Plug in the iPhone, choose it at the top of the window, press **Run** (▶).
4. First time only, on the phone: Settings > General > VPN & Device
   Management > your Apple ID > **Trust**. With a free Apple ID the app
   has to be run again from Xcode every 7 days.

The phone may also ask you to turn on Developer Mode
(Settings > Privacy & Security > Developer Mode) and restart.

## Using it

- Point the phone at the mat (a tripod or something steady: the tracer
  expects a still camera), upright or sideways.
- About half a second after the hit, the start of the line fills in back to
  where the ball was sitting. Frames right after the hit where the ball was
  too blurred to see are a smooth curve between the two.
- Apart from that, the line only joins frames where the ball was seen. "Not sure
  (not drawing)" means it is following the ball's likely path but will not
  draw until it sees it again.
- Red button records. Videos go to Photos, and a copy stays in the app's
  folder (Files app > On My iPhone > Finga Tracer).
- Eraser clears the trail. The gear menu has the trail colour.

## New training

When the tracer is retrained you get a new `ball_model.json`. Either:

- AirDrop it to the phone and choose **Finga Tracer**, or open it from the
  Files app and share it to Finga Tracer; or
- In the app: gear > **Import training…** and pick the file.

The app checks the file is a real training file before using it and says so
on screen. Gear > **Use built-in training** goes back to the one inside the
app. No Xcode rebuild is needed for new training.

## For developers

- `FingaTracer/Core/FingaCore.{hpp,cpp}`: the tracker, no OpenCV, matches
  the Python app's defaults (`app.py`) frame for frame.
- `FTTracker.{h,mm}`: Objective-C wrapper for Swift.
- `tools/ftbench.cpp` + `tools/ftpipe.py`: run the C++ core on a clip on
  any computer and write the trail as JSON, to compare with Python.
  `FT_BGRA=1` feeds it padded BGRA rows like the iPhone camera.
  Build: `g++ -O3 -std=c++17 -o ftbench tools/ftbench.cpp FingaTracer/Core/FingaCore.cpp`
- `tools/make_pbxproj.py` regenerates the Xcode project file if files are
  added.
