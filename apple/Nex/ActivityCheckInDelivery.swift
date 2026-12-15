import Foundation

/// The live service resolves and revalidates the invitation. Never pass card text to public voice.
@MainActor
struct LiveCheckIn {
    let id: String
    let unlocked: Bool
    let recording: Bool
    let isCurrent: () -> Bool
    let authorized: () -> Bool

    func canContinue(accepted: Bool) -> Bool {
        !Task.isCancelled && authorized() && (accepted || isCurrent())
    }

    func canOpen(on model: Controller) -> Bool {
        canContinue(accepted: false) && model.capture.recording == recording
    }
}

struct ActivityCheckIn: Decodable {
    let message: String?
    let prompt: String?
    let habit: String?
    let speech: String?
    let invitation: String?

    private struct Confirmation: Encodable {
        let id: String
        let unlocked: Bool
    }

    static func claim(using api: NexAPI, unlocked: Bool) async throws -> Self {
        try await api.send("/v1/privacy/check-in", body: ["unlocked": unlocked, "revalidate": true])
    }

    // Only the separately generated general invitation may use public playback.
    @MainActor
    func playInvitation(on model: Controller, using api: NexAPI, unlocked: Bool, language: String,
                        isCurrent: @escaping () -> Bool) async {
        guard let prompt, !prompt.isEmpty, let invitation, !invitation.isEmpty, !Task.isCancelled,
              isCurrent(), model.canStartChatSpeech, !model.hasPendingVoiceRequest else { return }
        if model.canReplyToCheckIn {
            let recording = model.capture.ambient
            let checkIn = LiveCheckIn(id: invitation, unlocked: unlocked, recording: recording, isCurrent: isCurrent) {
                !model.signingOut && (try? model.connection()) === api &&
                    model.canReplyToCheckIn && model.capture.ambient == recording &&
                    !model.hasPendingVoiceRequest && !model.capture.voice && !model.capture.listeningForQuestion &&
                    !model.playing && !model.privateVoice.active && !model.privateVoice.remotePause
            }
            guard checkIn.canOpen(on: model) else { return }
            await model.startLiveCheckIn(checkIn)
            // The ticket may have been consumed even if the connection failed.
            return
        }

        // Standalone playback would suspend an active recorder. If Live is disabled,
        // leave the private card visible and keep the recorder running.
        func ready() -> Bool {
            !Task.isCancelled && isCurrent() && model.canStartChatSpeech && !model.hasPendingVoiceRequest &&
                !model.capture.ambient && !model.capture.recording && !model.capture.interrupted
        }
        guard ready() else { return }
        let audio = try? await model.serverSpeech(prompt, language: language, using: api)
        guard ready() else { return }

        // Synthesis can take long enough for the activity to change. Confirm immediately
        // before either server audio or the device speech fallback can start.
        let request = Confirmation(id: invitation, unlocked: unlocked)
        let result: [String: Bool]? = try? await api.send("/v1/privacy/check-in/confirm", body: request, timeout: 2)
        guard result?["authorized"] == true, ready() else { return }
        model.playSpeech(audio, text: prompt, language: language, invitation: invitation)

        let deadline = ContinuousClock.now.advanced(by: .seconds(32))
        while model.playingInvitation == invitation {
            guard !Task.isCancelled, isCurrent(), ContinuousClock.now < deadline,
                  !model.privateVoice.active, !model.privateVoice.remotePause else {
                model.stopPlayback()
                return
            }
            try? await Task.sleep(for: .milliseconds(100))
        }
    }
}
