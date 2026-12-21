import SwiftUI

@main
struct FingaTracerApp: App {
    @StateObject private var models = ModelStore()
    @StateObject private var camera = CameraEngine()

    var body: some Scene {
        WindowGroup {
            ContentView()
                .environmentObject(models)
                .environmentObject(camera)
                // a training file sent with AirDrop or "Open in" from Files
                .onOpenURL { url in
                    let msg = models.importModel(from: url)
                    camera.reloadModel(models.currentModelData())
                    camera.flash(msg)
                }
        }
    }
}
