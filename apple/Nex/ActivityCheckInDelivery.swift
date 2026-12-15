import Foundation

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
                        isCurrent: () -> Bool) async {
        func ready() -> Bool { !Task.isCancelled && isCurrent() && model.canStartChatSpeech }
        guard let prompt, !prompt.isEmpty, let invitation, !invitation.isEmpty, ready() else { return }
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
