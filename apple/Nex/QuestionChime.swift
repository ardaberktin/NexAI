import AVFAudio
import Foundation

/// A voice-processing route can duck a separate player, even in the same app.
@MainActor
protocol ChimeOutput {
    /// Return false to let the standalone player handle the 24 kHz mono Int16 cue.
    func playChime(_ data: Data) -> Bool
}

@MainActor
final class QuestionChime {
    nonisolated static let volumeKey = "questionChimeVolume"
    nonisolated static let defaultVolume = 0.30

    private let preferences: UserDefaults
    private let samples: [Int16]?
    private let player: AVAudioPlayer?
    var available: Bool { player != nil }

    init(url: URL? = Bundle.main.url(forResource: "question-chime", withExtension: "wav"),
         preferences: UserDefaults = .standard) {
        self.preferences = preferences
        samples = url.flatMap { try? Self.readSamples($0) }
        player = url.flatMap { try? AVAudioPlayer(contentsOf: $0) }
    }

    private static func readSamples(_ url: URL) throws -> [Int16]? {
        let file = try AVAudioFile(forReading: url, commonFormat: .pcmFormatInt16, interleaved: false)
        let format = file.processingFormat
        guard format.sampleRate == 24_000, format.channelCount == 1, (1...6_000).contains(file.length),
              let buffer = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: AVAudioFrameCount(file.length))
        else { return nil }
        try file.read(into: buffer)
        guard buffer.frameLength == buffer.frameCapacity,
              let channel = buffer.int16ChannelData?[0] else { return nil }
        return Array(UnsafeBufferPointer(start: channel, count: Int(buffer.frameLength)))
    }

    // The remastered cue has twice the RMS amplitude. Keep the existing levels
    // through 30%, then open up the full range at the top of the slider.
    private var gain: Float {
        let saved = preferences.object(forKey: Self.volumeKey) as? Double ?? Self.defaultVolume
        guard saved.isFinite else { return 0 }
        let volume = min(1, max(0, saved))
        let boost = max(0, volume - Self.defaultVolume) / (1 - Self.defaultVolume)
        return Float((volume + boost) / 2)
    }

    func prepare() { player?.prepareToPlay() }

    @discardableResult
    func play(through output: ChimeOutput? = nil) -> Bool {
        let level = gain
        // A muted chime still handles the acknowledgement, including on older servers.
        guard level > 0 else { return true }
        if let output, let samples {
            let scaled = samples.map { Int16((Float($0) * level).rounded()).littleEndian }
            let pcm = scaled.withUnsafeBytes { Data($0) }
            if output.playChime(pcm) { return true }
        }
        guard let player else { return false }
        player.volume = level
        player.currentTime = 0
        return player.play()
    }
}
