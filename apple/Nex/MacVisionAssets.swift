#if os(macOS)
import Foundation

struct MacVisionAssets {
    let runtime: URL
    let weights: URL
    let projector: URL

    private init?(runtime: URL, folder: URL, files: FileManager) {
        self.runtime = runtime
        weights = folder.appending(path: "gemma-4-12B-it-Q4_K_M.gguf")
        projector = folder.appending(path: "mmproj-gemma-4-12B-it-BF16.gguf")
        guard files.isExecutableFile(atPath: runtime.path), files.isReadableFile(atPath: weights.path),
              files.isReadableFile(atPath: projector.path) else { return nil }
    }

    static func installed(in home: URL) -> Self? {
        let files = FileManager.default
        let standalone = home.appending(path: "Library/Application Support/Nex/Models/Gemma4")
        if let assets = Self(runtime: standalone.appending(path: "llama-server"), folder: standalone, files: files) {
            return assets
        }
        let studio = home.appending(path: ".lmstudio")
        let folder = studio.appending(path: "models/lmstudio-community/gemma-4-12B-it-GGUF")
        let backends = (try? files.contentsOfDirectory(at: studio.appending(path: "extensions/backends"),
                                                       includingPropertiesForKeys: nil)) ?? []
        let runtimes = backends.filter { $0.lastPathComponent.hasPrefix("llama.cpp-mac-arm64-apple-metal-") }
            .sorted { $0.lastPathComponent.compare($1.lastPathComponent, options: .numeric) == .orderedDescending }
        for backend in runtimes {
            if let assets = Self(runtime: backend.appending(path: "llama-server"), folder: folder, files: files) {
                return assets
            }
        }
        return nil
    }
}
#endif
