import SwiftUI

@main
@MainActor
struct ArchiveCheck {
    static func main() async throws {
        try checkPreview()
        try checkInvalidAudio()
        // CI hosts may lack an audio output. Run this extra check on a Mac with speakers.
        if CommandLine.arguments.contains("--play-silent-clip") {
            try await checkSilentPlayback()
        }
    }

    private static func checkPreview() throws {
        let entry = """
            {"id":"sample","kind":"note","started":"","device":"mac","text":"Full Café text","sources":[]}
            """
        let decoder = JSONDecoder()
        let legacy = try decoder.decode(MemoryItem.self, from: Data(entry.utf8))
        precondition(ArchiveMatch(item: legacy) {}.preview == AttributedString(legacy.text))
        let highlighted = entry.dropLast() + """
            ,"preview":[{"text":"…","matched":false},{"text":"Café","matched":true}]}
            """
        let item = try decoder.decode(MemoryItem.self, from: Data(highlighted.utf8))
        let preview = ArchiveMatch(item: item) {}.preview
        precondition(item.text == legacy.text && String(preview.characters) == "…Café")
        precondition(preview.runs.first?.backgroundColor == nil)
        precondition(preview.runs.last?.backgroundColor != nil)
    }

    private static func checkInvalidAudio() throws {
        let speech = DeviceSpeech()
        do {
            try speech.play(Data("broken".utf8), isReply: false) {}
            preconditionFailure("Invalid audio should not start playback")
        } catch {
            precondition(!speech.active && speech.recordingProgress == nil)
        }
    }

    private static func checkSilentPlayback() async throws {
        let speech = DeviceSpeech()
        var ended = 0
        try speech.play(silence, isReply: false) { ended += 1 }
        precondition(speech.recordingProgress?.playing == true)
        try await Task.sleep(for: .milliseconds(350))
        try speech.toggleRecordingPause()
        guard let paused = speech.recordingProgress else { preconditionFailure("Expected a paused item") }
        precondition(!paused.playing && paused.duration == 3 && paused.elapsed > 0)
        try await Task.sleep(for: .milliseconds(250))
        precondition(speech.recordingProgress?.elapsed == paused.elapsed)
        try speech.toggleRecordingPause()
        try await Task.sleep(for: .milliseconds(350))
        guard let resumed = speech.recordingProgress else { preconditionFailure("Expected resumed audio") }
        precondition(resumed.playing && resumed.elapsed > paused.elapsed)
        speech.stop()
        precondition(ended == 1 && speech.recordingProgress == nil && !speech.active)
    }

    private static var silence: Data {
        // Three seconds of 16-bit mono PCM at 8 kHz.
        var wav = Data("RIFF".utf8)
        func append<T: FixedWidthInteger>(_ value: T) {
            withUnsafeBytes(of: value.littleEndian) { wav.append(contentsOf: $0) }
        }
        append(UInt32(48_036))
        wav.append(Data("WAVEfmt ".utf8))
        append(UInt32(16))
        append(UInt16(1))
        append(UInt16(1))
        append(UInt32(8_000))
        append(UInt32(16_000))
        append(UInt16(2))
        append(UInt16(16))
        wav.append(Data("data".utf8))
        append(UInt32(48_000))
        wav.append(Data(count: 48_000))
        return wav
    }
}
