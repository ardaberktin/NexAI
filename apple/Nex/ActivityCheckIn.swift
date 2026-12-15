import SwiftUI

private struct CheckInCard: Identifiable {
    let id = UUID()
    let message: String
    let habit: String?
}

private struct CheckInScope: Equatable {
    let workspace: String?
    let generation: UUID
    let unlocked: Bool
}

struct ActivityCheckInMonitor: ViewModifier {
    @ObservedObject var model: Controller
    @ObservedObject var privacy: AppPrivacy
    @Environment(\.scenePhase) private var scene
    @State private var current: CheckInCard?
    @State private var entry: String?
    @State private var editor = false

    private var available: Bool {
        model.status?.checkIns == true && model.workspaceFeatureEnabled(.activities)
            && model.serverProfile != nil && !model.signingOut
    }

    private var visible: Bool {
        privacy.unlocked && privacy.connected && scene == .active && !privacy.autoLock.isAway
    }

    private var scope: CheckInScope {
        CheckInScope(workspace: available && !model.statusUnavailable ? model.serverProfile?.workspaceScope : nil,
                     generation: privacy.generation, unlocked: visible)
    }

    func body(content: Content) -> some View {
        content
            .safeAreaInset(edge: .top, spacing: 0) {
                if visible, available, let current {
                    checkIn(current.message, habit: current.habit).privacySensitive()
                }
            }
            .sheet(isPresented: $editor) {
                if visible { HabitEditor(model: model, suggestion: entry) }
            }
            .onChange(of: privacy.generation) { clear() }
            .onChange(of: available) { if !available { clear() } }
            .task(id: current?.id) {
                guard let id = current?.id else { return }
                do { try await Task.sleep(for: .seconds(60)) } catch { return }
                if current?.id == id { current = nil }
            }
            .task(id: scope) {
                guard scope.workspace != nil else { return }
                while !Task.isCancelled {
                    if current == nil, !editor, model.canStartChatSpeech, !model.hasPendingVoiceRequest {
                        await receive()
                    }
                    do { try await Task.sleep(for: .seconds(5)) } catch { return }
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
        let opening = scope
        do {
            let api = try model.connection()
            let item = try await ActivityCheckIn.claim(using: api, unlocked: opening.unlocked)
            func eligible() -> Bool {
                !Task.isCancelled && opening == scope && available && !editor && !model.hasPendingVoiceRequest
                    && (try? model.connection()) === api
            }
            guard eligible(), model.canStartChatSpeech else { return }
            if opening.unlocked, let message = item.message {
                current = CheckInCard(message: message, habit: item.habit)
            }
            let cardID = current?.id
            func isCurrent() -> Bool { eligible() && current?.id == cardID }
            let language = model.language == .auto ? "en" : model.language.rawValue
            if opening.unlocked, let speech = item.speech, let message = item.message {
                let handled = await PrivateCheckInPlayback.play(
                    speech, text: message, language: language, on: model, isCurrent: isCurrent)
                if handled { return }
            }
            await item.playInvitation(on: model, using: api, unlocked: opening.unlocked,
                                      language: language, isCurrent: isCurrent)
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

    static func play(_ id: String, text: String, language: String, on model: Controller,
                     isCurrent: () -> Bool) async -> Bool {
        let initialRoute = PrivateVoiceDevice.headphones
        let player = DeviceSpeech()
        defer { player.stop() }
        var started = false
        func eligible() -> Bool {
            isCurrent() && model.privacy.connected &&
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
            guard eligible(), model.canStartChatSpeech, try await authorized(renew: false) else { return false }
            // Give recorders on other devices time to observe the private suppression window.
            try await Task.sleep(for: .seconds(1.5))
            guard eligible(), !model.capture.recording, try await authorized(renew: true),
                  eligible(), !model.capture.recording else { return true }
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
            while player.active, eligible(), !model.capture.recording, ContinuousClock.now < deadline {
                try await Task.sleep(for: .milliseconds(100))
            }
        } catch {
            return started
        }
        return true
    }
}
