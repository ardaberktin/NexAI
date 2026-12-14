import SwiftUI

private struct ActivityCheckIn: Decodable {
    let message: String?
    let prompt: String?
    let habit: String?
    let speech: String?
}

struct ActivityCheckInMonitor: ViewModifier {
    @ObservedObject var model: Controller
    @ObservedObject var privacy: AppPrivacy
    @Environment(\.scenePhase) private var scene
    @State private var current: ActivityCheckIn?
    @State private var entry: String?
    @State private var editor = false

    private var available: Bool {
        model.status?.checkIns == true && model.workspaceFeatureEnabled(.activities)
            && model.serverProfile != nil && !model.signingOut
    }

    private var visible: Bool {
        privacy.unlocked && privacy.connected && scene == .active && !privacy.autoLock.isAway
    }

    func body(content: Content) -> some View {
        content
            .safeAreaInset(edge: .top, spacing: 0) {
                if visible, available, let item = current, let message = item.message {
                    checkIn(message, habit: item.habit).privacySensitive()
                }
            }
            .sheet(isPresented: $editor) {
                if visible { HabitEditor(model: model, suggestion: entry) }
            }
            .onChange(of: privacy.generation) { clear() }
            .onChange(of: available) { if !available { clear() } }
            .task(id: available ? model.serverProfile?.workspaceScope : nil) {
                guard available else { return }
                while !Task.isCancelled {
                    if current == nil, !editor, model.canStartChatSpeech, !model.privateVoice.active, !model.privateVoice.remotePause {
                        await receive()
                    }
                    do { try await Task.sleep(for: .seconds(15)) } catch { return }
                }
            }
    }

    private func clear() {
        current = nil
        entry = nil
        editor = false
    }

    private func checkIn(_ message: String, habit: String?) -> some View {
        VStack(alignment: .leading, spacing: 9) {
            HStack {
                Label("Private check-in", systemImage: "bubble.left.and.sparkles").font(.headline)
                Spacer()
                Button("Dismiss", systemImage: "xmark") { current = nil }
                    .labelStyle(.iconOnly)
            }
            Text(message).textSelection(.enabled)
            HStack {
                Button("Talk privately", systemImage: "lock.fill") {
                    current = nil
                    Task { await model.privateVoice.start(model) }
                }
                .disabled(model.playing || model.liveState != nil)
                if let habit {
                    Button("Review entry") {
                        current = nil
                        entry = habit
                        editor = true
                    }
                }
            }
            .buttonStyle(.bordered)
        }
        .padding(14)
        .frame(maxWidth: WorkspaceStyle.readable, alignment: .leading)
        .background(.regularMaterial, in: RoundedRectangle(cornerRadius: 16))
        .padding(.horizontal, 12)
    }

    private func receive() async {
        let opening = privacy.generation
        let showDetails = visible
        do {
            let item: ActivityCheckIn = try await model.connection().send(
                "/v1/privacy/check-in", body: ["unlocked": showDetails])
            guard !Task.isCancelled, opening == privacy.generation, available, !model.privateVoice.active else { return }
            if showDetails && visible { current = item.message == nil ? nil : item }
            let language = model.language == .auto ? "en" : model.language.rawValue
            if showDetails, visible, let speech = item.speech, let message = item.message {
                let handled = await PrivateCheckInPlayback.play(speech, text: message, language: language, on: model)
                if handled { return }
            }
            // This prompt is generated without any personal input, even on an unlocked device.
            if let prompt = item.prompt, model.canStartChatSpeech, showDetails == visible,
               !model.privateVoice.active, !model.privateVoice.remotePause, opening == privacy.generation, !Task.isCancelled {
                await model.speak(Reply(text: prompt, language: language, sources: [], engine: "local_model"))
            }
        } catch {
            // Offline clients retry on the next poll. Pending check-ins expire on the server.
        }
    }
}

@MainActor
private enum PrivateCheckInPlayback {
    struct Request: Encodable {
        let id: String
        let launch: String
        let locked: Bool
        let headphones: Bool
        let renew: Bool
    }

    static func play(_ id: String, text: String, language: String, on model: Controller) async -> Bool {
        let opening = model.privacy.generation
        let initialRoute = PrivateVoiceDevice.headphones
        let player = DeviceSpeech()
        defer { player.stop() }
        var started = false
        func eligible() -> Bool {
            !Task.isCancelled && model.privacy.generation == opening && model.privacy.connected &&
                model.privacy.unlocked && !model.privacy.autoLock.isAway && !PrivateVoiceDevice.locked &&
                PrivateVoiceDevice.headphones == initialRoute && !model.privateVoice.active &&
                model.liveState == nil && !model.playing && !model.capture.voice &&
                !model.capture.listeningForQuestion && !model.signingOut
        }
        do {
            let api = try model.connection()
            func authorized(renew: Bool) async throws -> Bool {
                let body = Request(id: id, launch: PrivateVoiceDevice.launch, locked: PrivateVoiceDevice.locked,
                                   headphones: PrivateVoiceDevice.headphones, renew: renew)
                let result: [String: Bool] = try await api.send("/v1/workspace/activity-speech", body: body, timeout: 2)
                return result["authorized"] == true
            }
            guard eligible() else { return false }
            let data = try await model.serverSpeech(text, language: language, using: api)
            let deadline = ContinuousClock.now.advanced(by: .seconds(32))
            guard eligible(), try await authorized(renew: false) else { return false }
            // Give recorders on other devices time to observe the private suppression window.
            try await Task.sleep(for: .seconds(1.5))
            guard eligible(), !model.capture.recording, try await authorized(renew: true), eligible() else { return true }
            try player.play(data, isReply: true) {}
            started = true
            let renewal = Task { @MainActor in
                while !Task.isCancelled, player.active {
                    do {
                        try await Task.sleep(for: .seconds(1))
                        guard try await authorized(renew: true) else { player.stop(); break }
                    } catch { player.stop(); break }
                }
            }
            defer { renewal.cancel() }
            while player.active, eligible(), ContinuousClock.now < deadline {
                try await Task.sleep(for: .milliseconds(100))
            }
        } catch {
            return started
        }
        return true
    }
}
