import Foundation

@main
enum LiveInterruptionCheck {
    static func main() {
        checkQueue()
        checkChime()
        checkMicrophone()
        print("Playback pause, resume, interruption, pickup chime, speaker echo and overlapping microphone audio passed.")
    }

    static func pcm(_ samples: [Int16]) -> Data {
        samples.withUnsafeBytes { Data($0) }
    }

    static func checkQueue() {
        let player = PhonePlayback(rate: 24_000)
        func read() -> [Int16] {
            var samples = [Int16](repeating: -1, count: 2)
            player.read(into: &samples, frames: 2)
            return samples
        }
        player.append(pcm([10, 20, 30, 40]))
        precondition(read() == [10, 20])
        player.setPaused(true)
        player.append(pcm([50, 60]))
        precondition(read() == [0, 0] && player.isAudible)
        player.setPaused(false)
        precondition(read() == [30, 40])
        player.setPaused(true)
        player.clear()
        precondition(!player.isAudible)
        player.append(pcm([70, 80]))
        precondition(read() == [70, 80])
    }

    static func checkChime() {
        let player = PhonePlayback(rate: 48_000)
        func read(_ frames: Int) -> [Int16] {
            var samples = [Int16](repeating: -1, count: frames)
            player.read(into: &samples, frames: frames)
            return samples
        }

        player.append(pcm([100, 200]))
        player.playChime(pcm([1, 3, 5]))
        player.setPaused(true)
        precondition(read(3) == [1, 2, 3])
        player.clear()
        precondition(!player.isAudible)
        precondition(read(4) == [4, 5, 5, 0] && !player.isAudible)

        player.playChime(pcm([1, 3, 5]))
        precondition(read(1) == [1])
        player.playChime(pcm([7, 9]))
        player.playChime(Data([0]))
        player.append(pcm([10, 20, 30]))
        precondition(read(6) == [7, 8, 9, 9, 10, 15])
        precondition(read(5) == [20, 25, 30, 30, 0])
    }

    static func checkMicrophone() {
        var seed: UInt32 = 42
        func next() -> Int16 {
            seed = seed &* 1664525 &+ 1013904223
            return Int16(Int(seed >> 18) - 8192)
        }
        let reply = (0..<24_000).map { _ in next() }
        let speaker: [Int16] = stride(from: 0, to: reply.count, by: 3).flatMap {
            [reply[$0], (reply[$0 + 1] + reply[$0 + 2]) / 2]
        }
        checkInvitation(reply: reply, speaker: speaker)
        var filter = LiveEchoFilter()
        let direct = pcm((0..<512).map { _ in next() })
        precondition(filter.process(direct) == direct)
        filter.append(pcm(reply))
        let echo = [Int16](repeating: 0, count: 967) + speaker.map { $0 / 3 }
        let echoOnly = pcm(Array(echo.prefix(4_096)))
        var filtered = Data()
        for first in stride(from: 0, to: echoOnly.count, by: 320) {
            filtered.append(filter.process(echoOnly.subdata(in: first..<min(echoOnly.count, first + 320))))
        }
        precondition(filtered == Data(count: echoOnly.count))
        let voice = (0..<2_048).map { _ in next() / 2 }
        let mixed = zip(voice, echo.dropFirst(4_096)).map(+)
        let clean = filter.process(pcm(mixed))
        let result = clean.withUnsafeBytes { Array($0.bindMemory(to: Int16.self)) }
        precondition(result.count == voice.count)
        let error = zip(result, voice).reduce(0) { $0 + abs(Int($1.0) - Int($1.1)) }
        precondition(error < voice.count * 500)
        filter.paused = true
        for _ in 0..<12 { precondition(filter.process(direct) == direct) }
        let repeated = pcm(Array(echo[6_144..<7_168]))
        precondition(filter.process(repeated) == repeated)
        filter.paused = false
        precondition(filter.process(pcm(Array(echo[6_144..<7_168]))) == Data(count: 2_048))
        let tail = pcm([100, 200, 300])
        precondition(filter.process(tail).isEmpty)
        filter.clear()
        precondition(filter.process(direct) == tail + direct)
    }

    static func checkInvitation(reply: [Int16], speaker: [Int16]) {
        var filter = LiveEchoFilter()
        let audio = pcm(reply)
        for offset in stride(from: 0, to: audio.count, by: 8192) {
            filter.append(audio.subdata(in: offset..<min(offset + 8192, audio.count)))
        }
        // A quiet residual plus a 10 ms reflection on a voice-processed route.
        let direct = [Int16](repeating: 0, count: 960) + speaker.map { $0 / 9 }
        let reflected = [Int16](repeating: 0, count: 160) + direct
        let echo = zip(direct, reflected).map(+)
        let packet = pcm(Array(echo.prefix(16_384)))
        precondition(filter.process(packet) == Data(count: packet.count))
    }
}
