import AVFoundation
import SwiftUI
import UniformTypeIdentifiers

struct ContentView: View {
    @EnvironmentObject var camera: CameraEngine
    @EnvironmentObject var models: ModelStore
    @State private var importing = false
    @Environment(\.scenePhase) private var phase

    var body: some View {
        ZStack {
            Color.black.ignoresSafeArea()
            FrameView(layer: camera.displayLayer).ignoresSafeArea()

            VStack {
                HStack {
                    Text(stateText)
                        .font(.system(.headline, design: .rounded))
                        .foregroundColor(stateColor)
                    Text(camera.fpsText)
                        .font(.system(.caption, design: .monospaced))
                        .foregroundColor(.white.opacity(0.8))
                    Spacer()
                    if camera.isRecording {
                        Label("REC", systemImage: "record.circle").foregroundColor(.red).font(.headline)
                    }
                }
                .padding(.horizontal, 14).padding(.vertical, 8)
                .background(.black.opacity(0.45), in: Capsule())
                .padding(.top, 8)

                Spacer()

                if let m = camera.message {
                    Text(m)
                        .multilineTextAlignment(.center)
                        .padding(10)
                        .background(.black.opacity(0.7), in: RoundedRectangle(cornerRadius: 12))
                        .foregroundColor(.white)
                        .padding(.bottom, 6)
                }

                HStack(spacing: 22) {
                    Button { camera.clearTrail() } label: {
                        Label("Clear", systemImage: "eraser").labelStyle(.iconOnly)
                    }
                    .buttonStyle(RoundButton())

                    Button { camera.toggleRecording() } label: {
                        Image(systemName: camera.isRecording ? "stop.fill" : "circle.fill")
                            .foregroundColor(.red).font(.system(size: 30))
                    }
                    .buttonStyle(RoundButton(size: 70))

                    Menu {
                        Section(models.description) {
                            Button { importing = true } label: { Label("Import training…", systemImage: "square.and.arrow.down") }
                            if models.usingImported {
                                Button {
                                    models.useBuiltIn()
                                    camera.reloadModel(models.currentModelData())
                                    camera.flash("Back to the built-in training.")
                                } label: { Label("Use built-in training", systemImage: "arrow.uturn.backward") }
                            }
                        }
                        Section("Recording") {
                            Toggle("Also save a clean copy (for training)", isOn: Binding(
                                get: { camera.saveClean }, set: { camera.setSaveClean($0) }))
                        }
                        Section("Trail colour") {
                            ForEach(CameraEngine.colors.map { $0.0 }, id: \.self) { name in
                                Button { camera.setColor(name) } label: {
                                    if name == camera.colorName { Label(name, systemImage: "checkmark") } else { Text(name) }
                                }
                            }
                        }
                    } label: {
                        Image(systemName: "gearshape").font(.system(size: 22)).foregroundColor(.white)
                            .frame(width: 54, height: 54).background(.black.opacity(0.45), in: Circle())
                    }
                }
                .padding(.bottom, 14)
            }
            .padding(.horizontal)

            if camera.cameraDenied {
                VStack(spacing: 12) {
                    Text("Finga Tracer needs the camera to follow the ball.").foregroundColor(.white)
                    Button("Open Settings") {
                        if let u = URL(string: UIApplication.openSettingsURLString) { UIApplication.shared.open(u) }
                    }
                }
                .padding().background(.black.opacity(0.8), in: RoundedRectangle(cornerRadius: 14))
            }
        }
        .statusBarHidden()
        .persistentSystemOverlays(.hidden)
        .fileImporter(isPresented: $importing, allowedContentTypes: [.json]) { result in
            switch result {
            case .success(let url):
                let msg = models.importModel(from: url)
                camera.reloadModel(models.currentModelData())
                camera.flash(msg)
            case .failure(let e):
                camera.flash("Couldn't open that file: \(e.localizedDescription)")
            }
        }
        .onAppear {
            UIApplication.shared.isIdleTimerDisabled = true
            camera.start(model: models.currentModelData())
        }
        .onChange(of: phase) { _, p in
            if p == .active { camera.start(model: models.currentModelData()) }
            if p == .background { camera.stop() }
        }
    }

    private var stateText: String {
        switch camera.state {
        case "TRACKING": return "Tracking"
        case "UNCERTAIN": return "Not sure (not drawing)"
        case "WAITING": return "Ball out of view"
        case "DONE": return "Shot done"
        default: return "Ready"
        }
    }

    private var stateColor: Color {
        switch camera.state {
        case "TRACKING": return .green
        case "UNCERTAIN", "WAITING": return .yellow
        default: return .white
        }
    }
}

struct RoundButton: ButtonStyle {
    var size: CGFloat = 54
    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .font(.system(size: 22))
            .foregroundColor(.white)
            .frame(width: size, height: size)
            .background(.black.opacity(configuration.isPressed ? 0.7 : 0.45), in: Circle())
            .overlay(Circle().stroke(.white.opacity(0.6), lineWidth: size > 60 ? 3 : 0))
    }
}

/// Shows the traced camera frames.
struct FrameView: UIViewRepresentable {
    let layer: AVSampleBufferDisplayLayer

    final class Host: UIView {
        var frameLayer: AVSampleBufferDisplayLayer?
        override func layoutSubviews() {
            super.layoutSubviews()
            frameLayer?.frame = bounds
        }
    }

    func makeUIView(context: Context) -> Host {
        let v = Host()
        v.backgroundColor = .black
        layer.videoGravity = .resizeAspect
        v.layer.addSublayer(layer)
        v.frameLayer = layer
        return v
    }

    func updateUIView(_ uiView: Host, context: Context) {}
}
