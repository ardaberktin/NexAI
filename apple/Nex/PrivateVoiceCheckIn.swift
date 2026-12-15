import Foundation

/// A personal greeting and its optional reply share a single private capture
/// exclusion interval. The microphone never feeds the regular live session.
@MainActor
final class PrivateCheckInPlayback {
    private struct Request: Encodable {
        let id: String
        let launch: String
        let locked: Bool
        let headphones: Bool
        let renew: Bool
    }

    private let player = DeviceSpeech()
    private let initialRoute = PrivateVoiceDevice.headphones
    private let model: Controller
    private let id: String
    private let isCurrent: () -> Bool
    private var cancelled = false
    private var started = false
    private var ready = false

    private init(_ id: String, model: Controller, isCurrent: @escaping () -> Bool) {
        self.id = id
        self.model = model
        self.isCurrent = isCurrent
    }

    static func play(_ id: String, text: String, language: String, on model: Controller,
                     isCurrent: @escaping () -> Bool) async -> Bool {
        let playback = PrivateCheckInPlayback(id, model: model, isCurrent: isCurrent)
        return await playback.run(text: text, language: language)
    }

    private var eligible: Bool {
        !Task.isCancelled && !cancelled && isCurrent() && model.privacy.connected &&
            model.privacy.unlocked && !model.privacy.autoLock.isAway && !PrivateVoiceDevice.locked &&
            PrivateVoiceDevice.headphones == initialRoute && !model.capture.ambient &&
            !model.capture.recording && model.liveState == nil && !model.playing && !model.capture.voice &&
            !model.capture.listeningForQuestion && !model.signingOut
    }

    var canReply: Bool { eligible && model.canReplyToCheckIn }
    var finishedSpeaking: Bool { started && !player.active && !cancelled }

    func markReady() { ready = true }

    func cancel() {
        cancelled = true
        player.stop()
    }

    private func request(renew: Bool) -> Request {
        Request(id: id, launch: PrivateVoiceDevice.launch, locked: PrivateVoiceDevice.locked,
                headphones: PrivateVoiceDevice.headphones, renew: renew)
    }

    private func authorized(_ api: NexAPI, renew: Bool) async throws -> Bool {
        let result: [String: Bool] = try await api.send("/v1/workspace/activity-speech",
                                                       body: request(renew: renew), timeout: 2)
        return result["authorized"] == true
    }

    private func run(text: String, language: String) async -> Bool {
        var reserved = false
        defer {
            cancel()
            model.privateVoice.endCheckIn(self)
        }
        do {
            let api = try model.connection()
            guard eligible, model.canStartChatSpeech else { return false }
            let data = try await model.serverSpeech(text, language: language, using: api)
            let deadline = ContinuousClock.now.advanced(by: .seconds(32))
            guard eligible, model.canStartChatSpeech, try await authorized(api, renew: false) else { return false }
            reserved = true
            guard try await prepare(api) else { return true }
            try player.play(data, isReply: true) {}
            started = true
            await monitor(api, deadline: deadline)
        } catch {
            return reserved
        }
        return true
    }

    private var available: Bool {
        eligible && (!model.privateVoice.active || model.privateVoice.owns(self))
    }

    private func prepare(_ api: NexAPI) async throws -> Bool {
        // Warm up private voice while remote recorders observe the suppression
        // window. Discard all microphone frames until the greeting ends.
        let start = ContinuousClock.now
        if available, canReply,
           let grant: PrivateVoiceAuthorization = try? await api.send(
                PrivateVoicePath.base + "check-in", body: request(renew: true), timeout: 2
           ), available, canReply {
            model.privateVoice.startCheckIn(self, grant: grant, on: model, using: api)
        }
        try await Task.sleep(until: start.advanced(by: .seconds(1.5)), clock: .continuous)
        while available, model.privateVoice.owns(self), !ready {
            guard canReply, ContinuousClock.now < start.advanced(by: .seconds(8)) else { return false }
            try await Task.sleep(for: .milliseconds(50))
        }
        guard available, try await authorized(api, renew: true) else { return false }
        return available && (!model.privateVoice.owns(self) || canReply)
    }

    private func monitor(_ api: NexAPI, deadline: ContinuousClock.Instant) async {
        let renewal = Task {
            while !Task.isCancelled, player.active {
                do {
                    try await Task.sleep(for: .seconds(1))
                    guard player.active else { return }
                    guard try await authorized(api, renew: true) else { cancel(); return }
                } catch { if !Task.isCancelled { cancel() } }
            }
        }
        defer { renewal.cancel() }
        while player.active, available, ContinuousClock.now < deadline {
            if model.privateVoice.owns(self), !canReply { return }
            do { try await Task.sleep(for: .milliseconds(50)) } catch { return }
        }
        while finishedSpeaking, canReply, model.privateVoice.owns(self) {
            do { try await Task.sleep(for: .milliseconds(50)) } catch { return }
        }
    }
}
