import Foundation

struct StandbyFrame: Sendable {
    let pcm: Data
    let wakeHint: Bool
}

typealias StandbyAudioHandler = @Sendable (StandbyFrame) -> Void

/// Keep only unacknowledged audio for a short reconnect. The archive already owns these samples.
struct StandbyRecovery {
    private(set) var frames: [StandbyFrame] = []
    private var bytes = 0
    private var received = 0
    private var cuePosition: Int?
    private let limit = 16_000 * 2 * 9

    mutating func append(_ frame: StandbyFrame) {
        frames.append(frame)
        bytes += frame.pcm.count
        received += frame.pcm.count
        while bytes > limit { bytes -= frames.removeFirst().pcm.count }
        if let cuePosition, cuePosition <= received - bytes { self.cuePosition = nil }
    }

    mutating func beginConnection() -> [StandbyFrame] {
        if let cuePosition { self.cuePosition = cuePosition - (received - bytes) }
        received = bytes
        return frames
    }

    var alreadyChimed: Bool { cuePosition != nil }

    mutating func markCue() { cuePosition = received }

    mutating func acknowledge(through sample: Int) {
        guard sample >= 0, sample <= received / 2 else { return }
        cuePosition = nil
        let remaining = received - sample * 2
        while let first = frames.first, bytes - first.pcm.count >= remaining {
            bytes -= frames.removeFirst().pcm.count
        }
        if let first = frames.first, bytes > remaining {
            frames[0] = StandbyFrame(pcm: Data(first.pcm.dropFirst(bytes - remaining)), wakeHint: first.wakeHint)
            bytes = remaining
        }
    }
}

/// A recording device can stay connected without taking the interactive microphone slot.
@MainActor
final class ContinuousVoice {
    private struct Decision: Decodable {
        let kind: String
        let ticket: String?
        let named: Bool?
        let wake_token: String?
        let privacy_version: Int?
        let early_pickup: Bool?
        let already_chimed: Bool?
        let end: Int?
    }

    private var socket: URLSessionWebSocketTask?
    private var frames: AsyncStream<StandbyFrame>.Continuation?
    private var recovery = StandbyRecovery()
    private var lastFrame = Date.distantPast
    private var task: Task<Void, Never>?
    private var retry = Date.distantPast
    private static let initialRetry = 0.25
    private var delay = ContinuousVoice.initialRetry
    private(set) var ready = false

    typealias Accepted = (String, Bool, Bool) async -> Void

    func send(_ frame: StandbyFrame, connect: () throws -> URLSessionWebSocketTask,
              onWake: @escaping (Bool) -> Bool, accepted: @escaping Accepted) {
        if Date.now.timeIntervalSince(lastFrame) > 1 { stop() }
        lastFrame = .now
        recovery.append(frame)
        if socket == nil {
            guard Date.now >= retry, let next = try? connect() else { return }
            let stream = AsyncStream<StandbyFrame>.makeStream(bufferingPolicy: .bufferingOldest(40))
            let backlog = recovery.beginConnection()
            socket = next
            frames = stream.continuation
            next.resume()
            task = Task {
                await listen(next, backlog: backlog, input: stream.stream, onWake: onWake, accepted: accepted)
            }
            return
        }
        if case .dropped = frames?.yield(frame) { disconnect(retryLater: true) }
    }

    private func listen(_ connection: URLSessionWebSocketTask, backlog: [StandbyFrame], input: AsyncStream<StandbyFrame>,
                        onWake: @escaping (Bool) -> Bool, accepted: @escaping Accepted) async {
        do {
            let welcome = try await event(connection)
            guard welcome.kind == "ready", welcome.privacy_version == 1, socket === connection else {
                throw URLError(.badServerResponse)
            }
            ready = true
            delay = Self.initialRetry
            let early = welcome.early_pickup == true
            let send = Task {
                do {
                    for frame in backlog {
                        try await forward(frame, to: connection, early: early)
                    }
                    for await frame in input {
                        try await forward(frame, to: connection, early: early)
                    }
                } catch { connection.cancel(with: .goingAway, reason: nil) }
            }
            defer { send.cancel() }
            var chimedWake: String?
            while socket === connection {
                let decision = try await event(connection)
                guard socket === connection else { return }
                if decision.kind == "wake_chime", let token = decision.wake_token {
                    guard token != chimedWake else { continue }
                    if recovery.alreadyChimed || onWake(decision.named ?? true) {
                        chimedWake = token
                        recovery.markCue()
                        // A short question can already have a decision buffered before the server closes.
                        if early { try? await connection.send(.string("cue_played:" + token)) }
                    } else if early {
                        try? await connection.send(.string("cue_skipped:" + token))
                    }
                } else if let ticket = decision.ticket {
                    let chimed = ticket == chimedWake || decision.already_chimed == true || recovery.alreadyChimed
                    disconnect(retryLater: false, cancelTask: false)
                    await accepted(ticket, decision.named == true, chimed)
                    return
                } else if decision.kind == "decision" {
                    if let end = decision.end { recovery.acknowledge(through: end) }
                    else { recovery = StandbyRecovery() }
                }
            }
        } catch {
            if socket === connection { disconnect(retryLater: true, cancelTask: false) }
        }
    }

    private func forward(_ frame: StandbyFrame, to connection: URLSessionWebSocketTask, early: Bool) async throws {
        let pcm = frame.pcm
        for start in stride(from: 0, to: pcm.count, by: 4096) {
            try await connection.send(.data(pcm.subdata(in: start..<min(start + 4096, pcm.count))))
        }
        if early && frame.wakeHint { try await connection.send(.string("wake_hint")) }
    }

    private func event(_ connection: URLSessionWebSocketTask) async throws -> Decision {
        guard case .string(let text) = try await connection.receive() else { throw URLError(.badServerResponse) }
        return try JSONDecoder().decode(Decision.self, from: Data(text.utf8))
    }

    func stop() { disconnect(retryLater: false) }

    private func disconnect(retryLater: Bool, cancelTask: Bool = true) {
        if cancelTask { task?.cancel() }
        task = nil
        frames?.finish()
        frames = nil
        socket?.cancel(with: .normalClosure, reason: nil)
        socket = nil
        ready = false
        if !retryLater { recovery = StandbyRecovery() }
        retry = retryLater ? Date.now.addingTimeInterval(delay) : .distantPast
        delay = retryLater ? min(30, delay * 2) : Self.initialRetry
    }
}
