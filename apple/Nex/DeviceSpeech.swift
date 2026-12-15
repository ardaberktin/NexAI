import AVFoundation
import Combine
import Foundation

struct RecordingProgress {
    let elapsed: TimeInterval
    let duration: TimeInterval
    let playing: Bool

    var time: String {
        let format = Duration.TimeFormatStyle(pattern: .minuteSecond)
        return Duration.seconds(elapsed.rounded(.down)).formatted(format) + " / "
            + Duration.seconds(duration.rounded(.up)).formatted(format)
    }
}

@MainActor
final class DeviceSpeech: NSObject, AVSpeechSynthesizerDelegate, AVAudioPlayerDelegate {
    private var synthesizer: AVSpeechSynthesizer?
    private var player: AVAudioPlayer?
    private var queuedAudio = [Data]()
    private var receivingAudio = false
    private var utteranceID: ObjectIdentifier?
    private var onEnd: (() -> Void)?
    var active: Bool { onEnd != nil }
    @Published private(set) var playingReply = false

    func speak(_ text: String, language: String, onEnd: @escaping () -> Void) -> Bool {
        guard AppleModelRecovery.isEnabled(), let voice = AppleModelRecovery.voice(for: language) else { return false }
        let synthesizer = self.synthesizer ?? AVSpeechSynthesizer()
        synthesizer.delegate = self
        self.synthesizer = synthesizer
        self.onEnd = onEnd
        let line = AVSpeechUtterance(string: text)
        line.voice = voice
        utteranceID = ObjectIdentifier(line)
        synthesizer.speak(line)
        playingReply = true
        return true
    }

    func play(_ data: Data, isReply: Bool, onEnd: @escaping () -> Void) throws {
        try startAudio(data, isReply: isReply)
        self.onEnd = onEnd
    }

    var recordingProgress: RecordingProgress? {
        guard !playingReply, let player else { return nil }
        return RecordingProgress(elapsed: player.currentTime, duration: player.duration, playing: player.isPlaying)
    }

    func toggleRecordingPause() throws {
        guard !playingReply, let player else { return }
        if player.isPlaying {
            player.pause()
        } else if !player.play() {
            throw NexError.capture("Could not resume this recording. Stop playback and try again.")
        }
    }

    func beginAudioStream(onEnd: @escaping () -> Void) {
        receivingAudio = true
        self.onEnd = onEnd
    }

    func enqueueAudio(_ data: Data) throws {
        if player != nil {
            queuedAudio.append(data)
        } else {
            try startAudio(data)
        }
    }

    func endAudioStream() {
        receivingAudio = false
        if player == nil { finish() }
    }

    private func startAudio(_ data: Data, isReply: Bool = true) throws {
        let next = try AVAudioPlayer(data: data)
        next.delegate = self
        guard next.play() else { throw NexError.capture("Could not play this audio.") }
        player = next
        playingReply = isReply
    }

    func stop() {
        synthesizer?.stopSpeaking(at: .immediate)
        player?.stop()
        finish()
    }

    private func finish() {
        let callback = onEnd
        onEnd = nil
        utteranceID = nil
        player = nil
        playingReply = false
        receivingAudio = false
        queuedAudio.removeAll()
        callback?()
    }

    nonisolated func speechSynthesizer(_ synthesizer: AVSpeechSynthesizer, didFinish utterance: AVSpeechUtterance) {
        let id = ObjectIdentifier(utterance)
        Task { @MainActor [weak self] in
            guard let self, self.utteranceID == id else { return }
            self.finish()
        }
    }

    nonisolated func audioPlayerDidFinishPlaying(_ player: AVAudioPlayer, successfully flag: Bool) {
        let id = ObjectIdentifier(player)
        Task { @MainActor [weak self] in self?.audioFinished(id) }
    }

    nonisolated func audioPlayerDecodeErrorDidOccur(_ player: AVAudioPlayer, error: (any Error)?) {
        let id = ObjectIdentifier(player)
        Task { @MainActor [weak self] in self?.audioFinished(id) }
    }

    private func audioFinished(_ id: ObjectIdentifier) {
        guard let player, ObjectIdentifier(player) == id else { return }
        self.player = nil
        while !queuedAudio.isEmpty {
            if (try? startAudio(queuedAudio.removeFirst())) != nil { return }
        }
        if receivingAudio { playingReply = false }
        else { finish() }
    }
}
