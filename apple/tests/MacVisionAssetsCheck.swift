import Foundation

@main
struct MacVisionAssetsCheck {
    static func main() throws {
        let files = FileManager.default
        let home = files.temporaryDirectory.resolvingSymlinksInPath().appending(path: UUID().uuidString)
        defer { try? files.removeItem(at: home) }
        let standalone = home.appending(path: "Library/Application Support/Nex/Models/Gemma4")
        let studio = home.appending(path: ".lmstudio")
        let legacy = studio.appending(path: "extensions/backends/llama.cpp-mac-arm64-apple-metal-9")
        let model = studio.appending(path: "models/lmstudio-community/gemma-4-12B-it-GGUF")
        for dir in [standalone, legacy, model] {
            try files.createDirectory(at: dir, withIntermediateDirectories: true)
        }
        for dir in [legacy, standalone] {
            let binary = dir.appending(path: "llama-server")
            try Data(dir.lastPathComponent.utf8).write(to: binary)
            try files.setAttributes([.posixPermissions: 0o700], ofItemAtPath: binary.path)
        }
        precondition(MacVisionAssets.installed(in: home) == nil)
        for name in ["gemma-4-12B-it-Q4_K_M.gguf", "mmproj-gemma-4-12B-it-BF16.gguf"] {
            try Data().write(to: model.appending(path: name))
        }
        func chosenRuntime() -> String? {
            guard let runtime = MacVisionAssets.installed(in: home)?.runtime else { return nil }
            return try? String(contentsOf: runtime, encoding: .utf8)
        }
        precondition(chosenRuntime() == legacy.lastPathComponent)
        try Data().write(to: standalone.appending(path: "gemma-4-12B-it-Q4_K_M.gguf"))
        precondition(chosenRuntime() == legacy.lastPathComponent)
        try Data().write(to: standalone.appending(path: "mmproj-gemma-4-12B-it-BF16.gguf"))
        precondition(chosenRuntime() == standalone.lastPathComponent)
        try checkOCR(in: home)
    }

    static func checkOCR(in home: URL) throws {
        let files = FileManager.default
        let folder = home.appending(path: "Library/Application Support/Nex/Models/Tesseract")
        let languages = folder.appending(path: "tessdata")
        try files.createDirectory(at: languages, withIntermediateDirectories: true)
        try files.createSymbolicLink(at: folder.appending(path: "tesseract"), withDestinationURL: URL(fileURLWithPath: "/usr/bin/false"))
        precondition(ScreenOCR.installed(in: home) == nil)
        try Data().write(to: languages.appending(path: "eng.traineddata"))
        precondition(ScreenOCR.installed(in: home) == nil)
        try Data().write(to: languages.appending(path: "tur.traineddata"))
        guard let engine = ScreenOCR.installed(in: home) else { preconditionFailure("Expected bilingual OCR") }
        precondition(engine.recognize(Data(repeating: 0, count: 256_000)) == nil)
    }
}
