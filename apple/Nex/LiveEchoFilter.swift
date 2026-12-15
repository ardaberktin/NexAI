import Accelerate
import Foundation

/// Suppress speaker leakage on any route. Used only on the PCM encoder queue.
struct LiveEchoFilter {
    private static let rate = 16_000
    private static let block = 512
    // Allow for speaker latency, buffered microphone taps and room reflections.
    private static let lookBack = rate * 350 / 1000
    private static let lookAhead = rate * 120 / 1000
    private var playback: [Float] = []
    private var referenceTail = Data()
    private var position = 0
    private var pending = Data()
    private var pauseSamples = 0
    var paused = false {
        didSet { pauseSamples = 0 }
    }

    /// Convert the 24 kHz mono reply to the microphone timeline. Retain at most one player queue.
    mutating func append(_ packet: Data) {
        guard !packet.isEmpty, packet.count.isMultiple(of: 2) else { return }
        if position > playback.count {
            referenceTail.removeAll()
            playback.append(contentsOf: repeatElement(0, count: position - playback.count))
        }
        // Check-ins arrive in 4096-sample packets. Keep the resampling phase across
        // packet boundaries by consuming whole groups of three 24 kHz samples.
        let data = referenceTail.isEmpty ? packet : referenceTail + packet
        referenceTail = Data(data.suffix(data.count % 6))
        let capacity = Self.rate * 45 - (playback.count - position)
        let count = min(capacity, (data.count / 6) * 2)
        guard count > 0 else { return }
        data.withUnsafeBytes { bytes in
            func sample(_ i: Int) -> Float {
                Float(bytes.loadUnaligned(fromByteOffset: 2 * i, as: Int16.self))
            }
            for index in 0..<count {
                let left = index * 3 / 2
                playback.append(index.isMultiple(of: 2) ? sample(left) : (sample(left) + sample(left + 1)) / 2)
            }
        }
    }

    mutating func clear() {
        playback.removeAll(keepingCapacity: true)
        referenceTail.removeAll()
        position = 0
        paused = false
        // Pending microphone samples belong to the same archive timeline as the next packet.
    }

    mutating func process(_ pcm: Data) -> Data {
        if playback.isEmpty && pending.isEmpty { return pcm }
        pending.append(pcm)
        var output = Data()
        while filtering && pending.count >= Self.block * 2 {
            let samples = pending.withUnsafeBytes { bytes in
                (0..<Self.block).map { Float(bytes.loadUnaligned(fromByteOffset: 2 * $0, as: Int16.self)) }
            }
            pending.removeFirst(Self.block * 2)
            let filtered = suppressEcho(samples).map { Int16(clamping: Int($0)) }
            filtered.withUnsafeBytes { output.append(contentsOf: $0) }
            advance()
        }
        if !filtering {
            output.append(pending)
            pending.removeAll(keepingCapacity: true)
        }
        return output
    }

    private var filtering: Bool {
        !playback.isEmpty && (!paused || pauseSamples < Self.lookBack)
    }

    private mutating func advance() {
        if paused {
            // Only the acoustic tail can reach the microphone while the player is stopped.
            pauseSamples += Self.block
            return
        }
        position += Self.block
        if position >= playback.count + Self.lookBack {
            clear()
        } else if position > Self.rate + Self.lookBack {
            playback.removeFirst(Self.rate)
            position -= Self.rate
        }
    }

    /// Search for the actual delay and gain each block. Suppress a dominant copy of our
    /// output, subtract a weaker copy from mixed speech, and pass unrelated audio through.
    private func suppressEcho(_ microphone: [Float]) -> [Float] {
        let power = vDSP.sumOfSquares(microphone)
        guard power > 0 else { return microphone }
        let start = position - Self.lookBack
        let end = position + Self.lookAhead + Self.block
        var window = [Float](repeating: 0, count: end - start)
        let range = max(0, start)..<min(end, playback.count)
        let offset = range.lowerBound - start
        window.replaceSubrange(offset..<(offset + range.count), with: playback[range])

        let direct = match(microphone, power: power, in: window)
        guard direct.score >= 0.18 else { return microphone }
        if direct.score >= 0.64 { return [Float](repeating: 0, count: Self.block) }
        let residual = direct.remove(from: microphone, reference: window)

        // A second path (e.g. a desk reflection) can still sound like speech after
        // removing the strongest copy. Search only close to the measured delay.
        let radius = Self.rate / 40
        let lower = max(0, direct.lag - radius)
        let upper = min(window.count, direct.lag + radius + Self.block)
        let nearby = Array(window[lower..<upper])
        let reflection = match(residual, power: vDSP.sumOfSquares(residual), in: nearby)
        guard reflection.score >= 0.35 else { return residual }
        if reflection.score >= 0.75 { return [Float](repeating: 0, count: Self.block) }
        return reflection.remove(from: residual, reference: nearby)
    }

    private struct Match {
        var score = Float.zero
        var lag = 0
        var gain = Float.zero

        func remove(from samples: [Float], reference: [Float]) -> [Float] {
            samples.indices.map { samples[$0] - gain * reference[lag + $0] }
        }
    }

    private func match(_ microphone: [Float], power: Float, in window: [Float]) -> Match {
        let count = window.count - Self.block + 1
        var dots = [Float](repeating: 0, count: count)
        vDSP_conv(window, 1, microphone, 1, &dots, 1, vDSP_Length(count), vDSP_Length(Self.block))
        var energy = Double(vDSP.sumOfSquares(window.prefix(Self.block)))
        var best = Match()
        for index in dots.indices {
            if index > 0 {
                let first = window[index - 1]
                let last = window[index + Self.block - 1]
                energy += Double(last * last) - Double(first * first)
            }
            guard energy > Double(power) * 0.1 else { continue }
            let score = dots[index] * dots[index] / (Float(energy) * power)
            if score > best.score {
                best = Match(score: score, lag: index, gain: dots[index] / Float(energy))
            }
        }
        return best
    }
}
