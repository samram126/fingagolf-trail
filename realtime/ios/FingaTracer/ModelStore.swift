import Foundation

/// Which training (ball_model.json) the tracer uses: the one built into the
/// app, or one imported later from Files or AirDrop after Claude retrains it.
final class ModelStore: ObservableObject {
    @Published private(set) var usingImported = false
    @Published private(set) var description = ""

    private var importedURL: URL {
        let dir = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
        try? FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        return dir.appendingPathComponent("ball_model.json")
    }

    private var builtInURL: URL? { Bundle.main.url(forResource: "ball_model", withExtension: "json") }

    init() { refresh() }

    func currentModelData() -> Data {
        if let d = try? Data(contentsOf: importedURL), FTTracker.checkModel(d, reason: nil) > 0 { return d }
        if let u = builtInURL, let d = try? Data(contentsOf: u) { return d }
        return Data()
    }

    /// Copies a training file in. Returns a message for the screen.
    @discardableResult
    func importModel(from url: URL) -> String {
        let scoped = url.startAccessingSecurityScopedResource()
        defer { if scoped { url.stopAccessingSecurityScopedResource() } }
        guard let data = try? Data(contentsOf: url) else { return "Couldn't read that file." }
        var reason: NSString?
        let trees = FTTracker.checkModel(data, reason: &reason)
        guard trees > 0 else {
            return "That isn't a Finga Tracer training file (\((reason as String?) ?? "unknown format"))."
        }
        do {
            try data.write(to: importedURL, options: .atomic)
        } catch {
            return "Couldn't save the training: \(error.localizedDescription)"
        }
        refresh()
        return "New training is in (\(trees) trees). The tracer is using it now."
    }

    func useBuiltIn() {
        try? FileManager.default.removeItem(at: importedURL)
        refresh()
    }

    private func refresh() {
        let fm = FileManager.default
        if fm.fileExists(atPath: importedURL.path),
           let d = try? Data(contentsOf: importedURL), FTTracker.checkModel(d, reason: nil) > 0 {
            usingImported = true
            let date = (try? fm.attributesOfItem(atPath: importedURL.path)[.modificationDate] as? Date) ?? nil
            let f = DateFormatter(); f.dateStyle = .medium; f.timeStyle = .short
            description = "Imported training" + (date.map { ", added " + f.string(from: $0) } ?? "")
        } else {
            usingImported = false
            description = "Built-in training"
        }
    }
}
