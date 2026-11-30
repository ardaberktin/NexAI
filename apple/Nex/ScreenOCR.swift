#if os(macOS)
import Darwin
import Foundation

struct ScreenOCR {
    let executable: URL
    let languages: URL

    static func installed(in home: URL = FileManager.default.homeDirectoryForCurrentUser) -> Self? {
        let files = FileManager.default
        let folder = home.appending(path: "Library/Application Support/Nex/Models/Tesseract")
        let languages = folder.appending(path: "tessdata")
        guard ["eng", "tur"].allSatisfy({ files.isReadableFile(atPath: languages.appending(path: $0 + ".traineddata").path) }) else {
            return nil
        }
        let candidates = [folder.appending(path: "tesseract"), URL(fileURLWithPath: "/opt/homebrew/bin/tesseract"),
                          URL(fileURLWithPath: "/usr/local/bin/tesseract")]
        guard let executable = candidates.first(where: { files.isExecutableFile(atPath: $0.path) }) else { return nil }
        return Self(executable: executable, languages: languages)
    }

    func recognize(_ jpeg: Data) -> String? {
        let process = Process()
        let input = Pipe()
        let output = Pipe()
        process.executableURL = URL(fileURLWithPath: "/usr/bin/sandbox-exec")
        process.arguments = ["-p", "(version 1) (allow default) (deny network*) (deny file-write*)",
                             executable.path, "stdin", "stdout", "--tessdata-dir", languages.path,
                             "-l", "eng+tur", "--psm", "6"]
        process.environment = ["OMP_THREAD_LIMIT": "1", "PATH": "/usr/bin:/bin"]
        process.standardInput = input
        process.standardOutput = output
        process.standardError = FileHandle.nullDevice
        guard fcntl(input.fileHandleForWriting.fileDescriptor, F_SETNOSIGPIPE, 1) == 0 else { return nil }
        do { try process.run() } catch { return nil }

        // Start consuming stdout while feeding the JPEG so neither pipe can fill and block the other.
        let deadline = DispatchWorkItem { if process.isRunning { process.terminate() } }
        DispatchQueue.global(qos: .utility).asyncAfter(deadline: .now() + 4, execute: deadline)
        defer { deadline.cancel() }
        DispatchQueue.global(qos: .utility).async {
            defer { try? input.fileHandleForWriting.close() }
            try? input.fileHandleForWriting.write(contentsOf: jpeg)
        }
        let bytes = output.fileHandleForReading.readDataToEndOfFile()
        process.waitUntilExit()
        guard process.terminationStatus == 0, let raw = String(data: bytes, encoding: .utf8) else { return nil }
        let text = raw.trimmingCharacters(in: .whitespacesAndNewlines)
        return text.isEmpty ? nil : String(text.prefix(1_100))
    }
}
#endif
