import AVFoundation
import Foundation
import SherpaOnnxC

/// Reads staged multilingual Whisper weights and decodes a recording on the caller's worker thread.
public enum WhisperTranscriber {
    private static let files = ["base-encoder.int8.onnx", "base-decoder.int8.onnx", "base-tokens.txt"]

    public static var modelDirectory: URL? {
        let support = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask).first
        let candidates = [support?.appending(path: "Nex/Models/Whisper"),
                          Bundle.module.resourceURL?.appending(path: "Models/Whisper")]
        return candidates.compactMap { $0 }.first { directory in
            files.allSatisfy { FileManager.default.isReadableFile(atPath: directory.appending(path: $0).path) }
        }
    }

    public static func transcribe(_ url: URL, language: String?, models: URL) throws -> String? {
        let paths = files.map { models.appending(path: $0).path }
        guard paths.allSatisfy({ FileManager.default.isReadableFile(atPath: $0) }) else { return nil }
        let strings = (paths + [language ?? "", "transcribe", "cpu", "greedy_search"]).map { strdup($0) }
        defer { strings.forEach { free($0) } }
        guard strings.allSatisfy({ $0 != nil }) else { return nil }
        var config = SherpaOnnxOfflineRecognizerConfig()
        config.feat_config.sample_rate = 16_000
        config.feat_config.feature_dim = 80
        config.model_config.whisper.encoder = UnsafePointer(strings[0])
        config.model_config.whisper.decoder = UnsafePointer(strings[1])
        config.model_config.tokens = UnsafePointer(strings[2])
        config.model_config.whisper.language = UnsafePointer(strings[3])
        config.model_config.whisper.task = UnsafePointer(strings[4])
        config.model_config.provider = UnsafePointer(strings[5])
        config.model_config.num_threads = 2
        config.decoding_method = UnsafePointer(strings[6])
        guard let recognizer = SherpaOnnxCreateOfflineRecognizer(&config) else { return nil }
        defer { SherpaOnnxDestroyOfflineRecognizer(recognizer) }

        let file = try AVAudioFile(forReading: url, commonFormat: .pcmFormatFloat32, interleaved: false)
        let format = file.processingFormat
        guard format.sampleRate >= 1, format.sampleRate <= 384_000, format.channelCount > 0 else { return nil }
        // Whisper has a 30-second input window. Bound memory while covering the entire recording.
        let window = AVAudioFrameCount(format.sampleRate * 25)
        guard let buffer = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: window) else { return nil }
        var phrases = [String]()
        while file.framePosition < file.length {
            try Task.checkCancellation()
            try file.read(into: buffer, frameCount: window)
            guard buffer.frameLength > 0, let channels = buffer.floatChannelData,
                  let stream = SherpaOnnxCreateOfflineStream(recognizer) else { return nil }
            defer { SherpaOnnxDestroyOfflineStream(stream) }
            var count = Int(buffer.frameLength)
            if format.channelCount > 1 {
                for index in 0..<count {
                    var sum: Float = 0
                    for channel in 0..<Int(format.channelCount) { sum += channels[channel][index] }
                    channels[0][index] = sum / Float(format.channelCount)
                }
            }
            if file.framePosition < file.length {
                let end = pauseBoundary(in: channels[0], count: count, sampleRate: format.sampleRate)
                if end < count {
                    file.framePosition -= AVAudioFramePosition(count - end)
                    count = end
                }
            }
            SherpaOnnxAcceptWaveformOffline(stream, Int32(format.sampleRate.rounded()), channels[0], Int32(count))
            SherpaOnnxDecodeOfflineStream(recognizer, stream)
            guard let result = SherpaOnnxGetOfflineStreamResult(stream) else { return nil }
            defer { SherpaOnnxDestroyOfflineRecognizerResult(result) }
            if let value = result.pointee.text {
                let phrase = String(cString: value).trimmingCharacters(in: .whitespacesAndNewlines)
                if !phrase.isEmpty { phrases.append(phrase) }
            }
        }
        return phrases.isEmpty ? nil : phrases.joined(separator: " ")
    }

    /// Use the last 120 ms pause near a window boundary and read its remaining samples in the next window.
    private static func pauseBoundary(in samples: UnsafePointer<Float>, count: Int, sampleRate: Double) -> Int {
        let block = max(1, Int(sampleRate * 0.02))
        let earliest = max(block, count - Int(sampleRate * 5))
        var quietBlocks = 0
        for end in stride(from: count, through: earliest, by: -block) {
            var energy: Float = 0
            for index in (end - block)..<end { energy += samples[index] * samples[index] }
            if energy < Float(block) * 0.0001 {
                quietBlocks += 1
                if quietBlocks == 6 { return end + 2 * block }
            } else {
                quietBlocks = 0
            }
        }
        return count
    }
}
