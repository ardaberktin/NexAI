import Foundation

/// Synthetic 16 kHz input spans the invitation, the reply window and the return to ambient capture.
@main
@MainActor
enum CheckInArchiveCheck {
    static func main() async throws {
        for recording in [true, false] {
            try await run(recording: recording, answered: false)
            try await run(recording: recording, answered: true)
        }
        print("Check-in audio continuity, single handled voice turns and idle microphone privacy passed.")
    }

    private static func run(recording: Bool, answered: Bool) async throws {
        let root = FileManager.default.temporaryDirectory.appending(path: "nex-check-in-" + nexID())
        let spool = try Spool(directory: root)
        defer { try? FileManager.default.removeItem(at: root) }
        let ready = AsyncStream<String?>.makeStream()
        let archive = LiveArchive(spool: spool, language: "en", seed: Data(), ambient: recording) {
            ready.continuation.yield($0)
        }
        let turn = nexID()
        try archive.append(Data(count: 3 * 16_000 * 2))
        archive.progress(to: 2 * 16_000)
        try archive.append(Data(count: 2 * 16_000 * 2))
        if answered {
            archive.start(id: turn, sample: 3 * 16_000)
            archive.finish(id: turn, sample: 4 * 16_000)
        }
        archive.close()

        let count = recording ? (answered ? 3 : 1) : (answered ? 1 : 0)
        let timeout = Task {
            do { try await Task.sleep(for: .seconds(10)) } catch { return }
            ready.continuation.finish()
        }
        defer { timeout.cancel() }
        var events = ready.stream.makeAsyncIterator()
        for _ in 0..<count {
            guard let error = await events.next() else { fatalError("Check-in encoder timed out") }
            precondition(error == nil, error ?? "")
        }

        let clips = try spool.clips().sorted { $0.started < $1.started }
        precondition(clips.count == count)
        let turns = clips.filter { $0.mode == .voice }
        precondition(turns.count == (answered ? 1 : 0))
        if let question = turns.first {
            precondition(question.id == turn && question.liveHandled == true && !question.wake)
            precondition(question.duration == 1 && spool.playableDuration(turn) != nil)
        }
        if recording {
            precondition(clips.reduce(0.0) { $0 + ($1.duration ?? 0) } == 5)
            for (left, right) in zip(clips, clips.dropFirst()) {
                precondition(abs(right.started.timeIntervalSince(left.started) - left.duration!) < 0.001)
            }
        } else {
            precondition(clips.allSatisfy { $0.mode == .voice })
        }
    }
}
