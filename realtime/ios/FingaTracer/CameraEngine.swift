import AVFoundation
import CoreGraphics
import Photos
import UIKit

/// Camera -> tracker -> trail drawn on the frame -> screen (and the recording).
/// Everything per frame happens on one serial queue; late frames are dropped
/// by the camera rather than queued, so the delay never builds up.
final class CameraEngine: NSObject, ObservableObject, AVCaptureVideoDataOutputSampleBufferDelegate {
    // shown on screen
    @Published var state = "IDLE"
    @Published var fpsText = ""
    @Published var isRecording = false
    @Published var message: String?
    @Published var cameraDenied = false
    @Published var colorName = "Red"
    /// Also record the camera picture without the trail, for training.
    @Published var saveClean = UserDefaults.standard.bool(forKey: "saveClean")

    let displayLayer = AVSampleBufferDisplayLayer()

    static let colors: [(String, UIColor)] = [
        ("Red", UIColor(red: 1, green: 0, blue: 0, alpha: 1)),
        ("Yellow", UIColor(red: 1, green: 220 / 255, blue: 0, alpha: 1)),
        ("Orange", UIColor(red: 1, green: 145 / 255, blue: 0, alpha: 1)),
        ("Lime", UIColor(red: 200 / 255, green: 1, blue: 0, alpha: 1)),
        ("Cyan", UIColor(red: 40 / 255, green: 1, blue: 1, alpha: 1)),
        ("White", UIColor.white),
    ]

    private let session = AVCaptureSession()
    private let output = AVCaptureVideoDataOutput()
    private let queue = DispatchQueue(label: "finga.tracer.frames", qos: .userInteractive)
    private var device: AVCaptureDevice?
    private var rotation: AVCaptureDevice.RotationCoordinator?
    private var rotationObs: NSKeyValueObservation?
    private var configured = false

    // touched only on `queue`
    private var tracker: FTTracker?
    private var modelData = Data()
    private var fps: Double = 60
    private var t0: Double?
    private var lastSeq: Int64 = -1
    private var frameTimes: [Double] = []
    private var lineColor = UIColor.red.cgColor
    private var pendingClear = false
    private var writer: AVAssetWriter?
    private var writerInput: AVAssetWriterInput?
    private var adaptor: AVAssetWriterInputPixelBufferAdaptor?
    private var recordURL: URL?
    private var writerStarted = false
    private var cleanOn = UserDefaults.standard.bool(forKey: "saveClean")
    private var cleanWriter: AVAssetWriter?
    private var cleanInput: AVAssetWriterInput?
    private var cleanAdaptor: AVAssetWriterInputPixelBufferAdaptor?
    private var cleanURL: URL?

    // MARK: - start / stop

    func start(model: Data) {
        queue.async { self.modelData = model; self.tracker = nil }
        switch AVCaptureDevice.authorizationStatus(for: .video) {
        case .authorized: configureAndRun()
        case .notDetermined:
            AVCaptureDevice.requestAccess(for: .video) { ok in
                DispatchQueue.main.async { ok ? self.configureAndRun() : (self.cameraDenied = true) }
            }
        default: cameraDenied = true
        }
    }

    func stop() { queue.async { if self.session.isRunning { self.session.stopRunning() } } }

    private func configureAndRun() {
        queue.async {
            if !self.configured { self.configure() }
            if !self.session.isRunning { self.session.startRunning() }
        }
    }

    private func configure() {
        session.beginConfiguration()
        session.sessionPreset = .inputPriority
        guard let dev = AVCaptureDevice.default(.builtInWideAngleCamera, for: .video, position: .back),
              let input = try? AVCaptureDeviceInput(device: dev), session.canAddInput(input) else {
            session.commitConfiguration()
            DispatchQueue.main.async { self.message = "No camera found." }
            return
        }
        session.addInput(input)
        device = dev
        chooseFormat(dev)
        output.videoSettings = [kCVPixelBufferPixelFormatTypeKey as String: kCVPixelFormatType_32BGRA]
        output.alwaysDiscardsLateVideoFrames = true    // newest frame only
        output.setSampleBufferDelegate(self, queue: queue)
        if session.canAddOutput(output) { session.addOutput(output) }
        if let c = output.connection(with: .video), c.isVideoStabilizationSupported {
            c.preferredVideoStabilizationMode = .off    // stabilisation adds delay and moves the picture
        }
        session.commitConfiguration()
        configured = true
        DispatchQueue.main.async { self.setupRotation(dev) }
    }

    /// 1280x720 at 60 fps if the camera has it (the size the tracer was tuned
    /// on), else the closest 60 fps format, else 30 fps.
    private func chooseFormat(_ dev: AVCaptureDevice) {
        func score(_ f: AVCaptureDevice.Format) -> Double {
            let d = CMVideoFormatDescriptionGetDimensions(f.formatDescription)
            let maxRate = f.videoSupportedFrameRateRanges.map { $0.maxFrameRate }.max() ?? 0
            var s = 0.0
            if maxRate >= 59 { s += 1000 }
            s -= abs(Double(d.width) - 1280) / 10 + abs(Double(d.height) - 720) / 10
            if CMFormatDescriptionGetMediaSubType(f.formatDescription) == kCVPixelFormatType_420YpCbCr8BiPlanarFullRange { s += 1 }
            return s
        }
        guard let best = dev.formats.max(by: { score($0) < score($1) }) else { return }
        let rate = min(60.0, best.videoSupportedFrameRateRanges.map { $0.maxFrameRate }.max() ?? 30)
        do {
            try dev.lockForConfiguration()
            dev.activeFormat = best
            let dur = CMTime(value: 1, timescale: CMTimeScale(rate.rounded()))
            dev.activeVideoMinFrameDuration = dur
            dev.activeVideoMaxFrameDuration = dur
            if dev.isFocusModeSupported(.continuousAutoFocus) { dev.focusMode = .continuousAutoFocus }
            dev.unlockForConfiguration()
            fps = rate.rounded()
        } catch {
            fps = 30
        }
    }

    // Keep the picture upright whichever way the phone is held (landscape or upright).
    private func setupRotation(_ dev: AVCaptureDevice) {
        let rc = AVCaptureDevice.RotationCoordinator(device: dev, previewLayer: nil)
        rotation = rc
        applyRotation(rc.videoRotationAngleForHorizonLevelCapture)
        rotationObs = rc.observe(\.videoRotationAngleForHorizonLevelCapture, options: [.new]) { [weak self] rc, _ in
            let a = rc.videoRotationAngleForHorizonLevelCapture
            DispatchQueue.main.async { self?.applyRotation(a) }
        }
    }

    private func applyRotation(_ angle: CGFloat) {
        queue.async {
            guard !self.isRecordingNow, let c = self.output.connection(with: .video),
                  c.isVideoRotationAngleSupported(angle), c.videoRotationAngle != angle else { return }
            c.videoRotationAngle = angle
            self.tracker = nil          // the picture changed shape: start the tracker again
        }
    }

    // MARK: - controls (main thread)

    func clearTrail() { queue.async { self.pendingClear = true } }

    func reloadModel(_ data: Data) { queue.async { self.modelData = data; self.tracker = nil } }

    func setColor(_ name: String) {
        colorName = name
        let c = (Self.colors.first { $0.0 == name }?.1 ?? .red).cgColor
        queue.async { self.lineColor = c }
    }

    func setSaveClean(_ on: Bool) {
        saveClean = on
        UserDefaults.standard.set(on, forKey: "saveClean")
        queue.async { self.cleanOn = on }
    }

    func flash(_ text: String) {
        message = text
        DispatchQueue.main.asyncAfter(deadline: .now() + 4) { if self.message == text { self.message = nil } }
    }

    func toggleRecording() {
        queue.async {
            if self.isRecordingNow { self.finishRecording() } else { self.beginRecording() }
        }
    }

    // MARK: - per frame (queue)

    private var isRecordingNow: Bool { writer != nil }

    func captureOutput(_ output: AVCaptureOutput, didOutput sampleBuffer: CMSampleBuffer, from connection: AVCaptureConnection) {
        guard let pb = CMSampleBufferGetImageBuffer(sampleBuffer) else { return }
        let w = CVPixelBufferGetWidth(pb), h = CVPixelBufferGetHeight(pb)
        let pts = CMSampleBufferGetPresentationTimeStamp(sampleBuffer)
        let t = CMTimeGetSeconds(pts)

        if tracker == nil || tracker!.width != Int32(w) || tracker!.height != Int32(h) {
            var reason: NSString?
            tracker = FTTracker(width: Int32(w), height: Int32(h), fps: fps, model: modelData, reason: &reason)
            t0 = nil; lastSeq = -1
            if tracker == nil {
                let msg = "Training file problem: \((reason as String?) ?? "unknown")"
                DispatchQueue.main.async { self.message = msg }
                return
            }
        }
        if pendingClear { tracker?.clear(); pendingClear = false }
        // frame number from the clock, so dropped frames leave a gap the tracker knows about
        if t0 == nil { t0 = t }
        var seq = Int64(((t - t0!) * fps).rounded())
        if seq <= lastSeq { seq = lastSeq + 1 }
        lastSeq = seq

        CVPixelBufferLockBaseAddress(pb, [])
        guard let base = CVPixelBufferGetBaseAddress(pb) else { CVPixelBufferUnlockBaseAddress(pb, []); return }
        let stride = CVPixelBufferGetBytesPerRow(pb)
        appendClean(base: base, height: h, bytesPerRow: stride, pts: pts)
        let st = tracker!.processBGRA(base.assumingMemoryBound(to: UInt8.self), bytesPerRow: stride, frame: seq)
        TrailPainter.draw(base: base, width: w, height: h, bytesPerRow: stride,
                          segments: tracker!.segments(), state: st, tracker: tracker!, color: lineColor)
        CVPixelBufferUnlockBaseAddress(pb, [])

        if let ad = adaptor, let inp = writerInput, let wr = writer {
            if !writerStarted { wr.startSession(atSourceTime: pts); writerStarted = true }
            if inp.isReadyForMoreMediaData { ad.append(pb, withPresentationTime: pts) }
        }
        if let att = CMSampleBufferGetSampleAttachmentsArray(sampleBuffer, createIfNecessary: true), CFArrayGetCount(att) > 0 {
            let dict = unsafeBitCast(CFArrayGetValueAtIndex(att, 0), to: CFMutableDictionary.self)
            CFDictionarySetValue(dict, Unmanaged.passUnretained(kCMSampleAttachmentKey_DisplayImmediately).toOpaque(),
                                 Unmanaged.passUnretained(kCFBooleanTrue).toOpaque())
        }
        let layer = displayLayer
        let now = CACurrentMediaTime()
        frameTimes.append(now)
        if frameTimes.count > 30 { frameTimes.removeFirst(frameTimes.count - 30) }
        let rate = frameTimes.count > 1 ? Double(frameTimes.count - 1) / max(1e-6, frameTimes.last! - frameTimes.first!) : 0
        let lat = (now - t) * 1000.0      // camera clock and media clock are the same host clock
        DispatchQueue.main.async {
            if layer.status == .failed { layer.flush() }
            layer.enqueue(sampleBuffer)
            if self.state != st { self.state = st }
            let txt = String(format: "%.0f fps  %.0f ms", rate, lat)
            if self.fpsText != txt { self.fpsText = txt }
        }
    }

    // MARK: - recording (queue)

    /// Copies the frame, before the trail is drawn on it, into the clean recording.
    private func appendClean(base: UnsafeMutableRawPointer, height: Int, bytesPerRow: Int, pts: CMTime) {
        guard let ad = cleanAdaptor, let inp = cleanInput, let wr = cleanWriter else { return }
        if !writerStarted { wr.startSession(atSourceTime: pts) }
        guard inp.isReadyForMoreMediaData, let pool = ad.pixelBufferPool else { return }
        var out: CVPixelBuffer?
        guard CVPixelBufferPoolCreatePixelBuffer(nil, pool, &out) == kCVReturnSuccess, let ob = out else { return }
        CVPixelBufferLockBaseAddress(ob, [])
        if let dst = CVPixelBufferGetBaseAddress(ob) {
            let ds = CVPixelBufferGetBytesPerRow(ob)
            let n = min(ds, bytesPerRow)
            for y in 0..<min(height, CVPixelBufferGetHeight(ob)) {
                memcpy(dst + y * ds, base + y * bytesPerRow, n)
            }
        }
        CVPixelBufferUnlockBaseAddress(ob, [])
        ad.append(ob, withPresentationTime: pts)
    }

    private func makeWriter(_ url: URL, _ w: Int, _ h: Int)
        -> (AVAssetWriter, AVAssetWriterInput, AVAssetWriterInputPixelBufferAdaptor)? {
        guard let wr = try? AVAssetWriter(outputURL: url, fileType: .mp4) else { return nil }
        let settings: [String: Any] = [AVVideoCodecKey: AVVideoCodecType.h264,
                                       AVVideoWidthKey: w, AVVideoHeightKey: h]
        let inp = AVAssetWriterInput(mediaType: .video, outputSettings: settings)
        inp.expectsMediaDataInRealTime = true
        let ad = AVAssetWriterInputPixelBufferAdaptor(assetWriterInput: inp, sourcePixelBufferAttributes:
            [kCVPixelBufferPixelFormatTypeKey as String: kCVPixelFormatType_32BGRA,
             kCVPixelBufferWidthKey as String: w, kCVPixelBufferHeightKey as String: h])
        guard wr.canAdd(inp) else { return nil }
        wr.add(inp)
        guard wr.startWriting() else { return nil }
        return (wr, inp, ad)
    }

    private func beginRecording() {
        guard let tr = tracker else { return }
        let docs = FileManager.default.urls(for: .documentDirectory, in: .userDomainMask)[0]
        let f = DateFormatter(); f.dateFormat = "yyyy-MM-dd HH.mm.ss"
        let stamp = f.string(from: Date())
        let url = docs.appendingPathComponent("Finga trace \(stamp).mp4")
        guard let made = makeWriter(url, Int(tr.width), Int(tr.height)) else { return }
        let (wr, inp, ad) = made
        writer = wr; writerInput = inp; adaptor = ad; recordURL = url; writerStarted = false
        if cleanOn {
            let cu = docs.appendingPathComponent("Finga clean \(stamp).mp4")
            if let c = makeWriter(cu, Int(tr.width), Int(tr.height)) {
                cleanWriter = c.0; cleanInput = c.1; cleanAdaptor = c.2; cleanURL = cu
            }
        }
        DispatchQueue.main.async { self.isRecording = true }
    }

    private func finishRecording() {
        guard let wr = writer, let inp = writerInput, let url = recordURL else { return }
        writer = nil; writerInput = nil; adaptor = nil
        let cw = cleanWriter, ci = cleanInput, cu = cleanURL
        cleanWriter = nil; cleanInput = nil; cleanAdaptor = nil; cleanURL = nil
        DispatchQueue.main.async { self.isRecording = false }
        guard writerStarted else { wr.cancelWriting(); cw?.cancelWriting(); return }
        inp.markAsFinished()
        let group = DispatchGroup()
        if let cw = cw, let ci = ci {
            ci.markAsFinished()
            group.enter()
            cw.finishWriting { group.leave() }
        }
        group.enter()
        wr.finishWriting { group.leave() }
        group.notify(queue: .global()) {
            let urls = [url] + (cu.map { [$0] } ?? [])
            PHPhotoLibrary.requestAuthorization(for: .addOnly) { status in
                guard status == .authorized || status == .limited else {
                    DispatchQueue.main.async { self.flash("Saved in the app's folder (Files app). Photos access is off.") }
                    return
                }
                PHPhotoLibrary.shared().performChanges({
                    for u in urls {
                        PHAssetCreationRequest.forAsset().addResource(with: .video, fileURL: u, options: nil)
                    }
                }) { ok, _ in
                    let what = urls.count > 1 ? "Saved to Photos (with a clean copy for training)." : "Saved to Photos."
                    DispatchQueue.main.async { self.flash(ok ? what : "Saved in the app's folder (Files app).") }
                }
            }
        }
    }
}
