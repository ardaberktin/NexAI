import Foundation

@MainActor
private final class TestOutput: ChimeOutput {
    var samples = [Int16]()

    func playChime(_ data: Data) -> Bool {
        precondition(samples.isEmpty)
        samples = data.withUnsafeBytes { Array($0.bindMemory(to: Int16.self)) }
        return true
    }
}

@main
enum QuestionChimeCheck {
    @MainActor
    static func main() {
        let suite = "QuestionChimeCheck-" + UUID().uuidString
        let preferences = UserDefaults(suiteName: suite)!
        defer { preferences.removePersistentDomain(forName: suite) }
        let url = URL(fileURLWithPath: "apple/Nex/question-chime.wav")
        let chime = QuestionChime(url: url, preferences: preferences)
        let missing = QuestionChime(url: nil, preferences: preferences)
        precondition(chime.available && !missing.available)

        func render(_ volume: Double? = nil) -> [Int16] {
            if let volume { preferences.set(volume, forKey: QuestionChime.volumeKey) }
            let output = TestOutput()
            precondition(chime.play(through: output))
            return output.samples
        }

        let originalDefault = render()
        precondition(originalDefault == render(0.30))
        precondition(render(0).isEmpty && missing.play())
        precondition(render(-1).isEmpty)
        let maximum = render(1)
        precondition(maximum.count == 3_840 && maximum == render(2))
        precondition(!missing.play())
        precondition(maximum.allSatisfy { abs(Int($0)) < 31_000 })
        precondition(maximum.first == 0 && maximum.last == 0)

        // Preserve the original -22.86 dBFS default and raise the old -12.4 dBFS
        // maximum by 6 dB. Check the second half separately to catch a short spike.
        precondition(abs(level(originalDefault) + 22.86) < 0.1)
        precondition(abs(level(maximum) + 6.38) < 0.1)
        precondition(level(Array(maximum.suffix(maximum.count / 2))) > -10)
        var previous = -Double.infinity
        for percent in 1...100 {
            let current = level(render(Double(percent) / 100))
            precondition(current > previous)
            previous = current
        }
        print("Chime level, sustained output, mute, missing asset and slider checks passed.")
    }

    private static func level(_ samples: [Int16]) -> Double {
        let energy = samples.reduce(0.0) { $0 + Double($1) * Double($1) }
        return 10 * log10(energy / Double(samples.count) / (32_768 * 32_768))
    }
}
