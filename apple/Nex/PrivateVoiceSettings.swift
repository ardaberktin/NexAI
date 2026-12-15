import CryptoKit
import SwiftUI

struct PrivateVoiceBanner: View {
    let model: Controller
    @ObservedObject var voice: PrivateVoice

    var body: some View {
        if voice.active {
            HStack(spacing: 12) {
                Label(voice.status ?? "Private voice", systemImage: "lock.shield.fill")
                    .font(.subheadline)
                Spacer()
                Button("End") { voice.stop() }
                Button("Lock", systemImage: "lock") { Task { await voice.lock(model) } }
            }
            .buttonStyle(.bordered)
            .padding(.horizontal)
            .padding(.vertical, 6)
            .background(.regularMaterial)
        }
    }
}

struct PrivateVoiceControls: View {
    let model: Controller
    @ObservedObject var voice: PrivateVoice

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            ViewThatFits(in: .horizontal) {
                HStack { controls }
                VStack(alignment: .leading) { controls }
            }
            if voice.remotePause, model.willResumeCheckInRecording {
                Text("Recording will resume when the private check-in ends.")
            } else if voice.remotePause {
                Text("Recording paused for a private conversation on another device.")
            } else if let status = voice.status {
                Text(status).foregroundStyle(.secondary)
            }
            Text("Starting private voice pauses recording across connected devices. Presence checks may use the camera. Restart recording yourself after a conversation you start here.")
                .font(.footnote).foregroundStyle(.secondary)
        }
        .buttonStyle(.bordered)
    }

    @ViewBuilder private var controls: some View {
        if voice.active {
            Button("End private voice", systemImage: "stop.circle") { voice.stop() }
        } else {
            Button("Start private voice", systemImage: "lock.shield") { Task { await voice.start(model) } }
                .disabled(voice.remotePause)
        }
        Button("Lock Private Conversations Now", systemImage: "lock") { Task { await voice.lock(model) } }
    }
}

struct PrivateVoiceSettings: View {
    let model: Controller
    @ObservedObject var voice: PrivateVoice
    @State private var settings = PrivateVoicePolicy()
    @State private var saved: PrivateVoicePolicy?
    @State private var face: Face?
    @State private var working = false
    @State private var all = false
    @State private var issue: String?
    @State private var custom = false

    private struct Face: Decodable { let available, enrolled: Bool }

    var body: some View {
        Section {
            PrivateVoiceControls(model: model, voice: voice)
            if saved != nil {
                DisclosureGroup("Conversation settings") {
                    controls.disabled(working || voice.active)
                }
            } else if issue == nil {
                ProgressView("Checking settings…")
            }
            if let issue { Text(issue).foregroundStyle(.secondary) }
        } header: {
            Text("Private Conversations")
        } footer: {
            Text("A private conversation can access your history, activities, habits and goals. It cannot change your data or access connected accounts. Biometrics for the workspace and approvals stay separate.")
        }
        .task { await load() }
    }

    @ViewBuilder private var controls: some View {
        Menu("Apply a preset") {
            ForEach(PrivateVoicePolicy.Preset.allCases, id: \.self) { preset in
                Button(preset.rawValue) {
                    settings = PrivateVoicePolicy(preset)
                    custom = false
                }
            }
        }
        Toggle("Require authentication", isOn: Binding(
            get: { settings.frequency != .never },
            set: { settings.frequency = $0 ? .timed : .never }
        ))
        Picker("Authenticate", selection: $settings.frequency) {
            Text("Every conversation").tag(PrivateVoicePolicy.Frequency.always)
            Text("Timed").tag(PrivateVoicePolicy.Frequency.timed)
            Text("Until manually locked").tag(PrivateVoicePolicy.Frequency.manual)
            Text("Never").tag(PrivateVoicePolicy.Frequency.never)
        }
        if settings.frequency == .timed { duration }
        if settings.frequency == .timed || settings.frequency == .manual {
            Toggle("Remember authorization across launches", isOn: $settings.remember)
        }
        Toggle("Continue while device is locked", isOn: $settings.locked)
        Divider()
        Toggle("Require recognized face", isOn: $settings.face)
        Toggle("Require recognized voice", isOn: $settings.voice)
        Toggle("Pause when another person appears", isOn: $settings.people)
        Toggle("Pause when another speaker is heard", isOn: $settings.speakers)
        Toggle("Require wired headphones", isOn: $settings.headphones)
        Toggle("Automatically resume when alone", isOn: $settings.resume)
        Text("Camera and microphone checks can miss bystanders or mistake a recording for a person. A missing signal pauses private playback. Camera checks require a visible face and the iPhone app in the foreground.")
            .font(.footnote).foregroundStyle(.secondary)
        if settings.frequency == .never || settings.locked || !settings.people || !settings.speakers {
            Label("Anyone nearby could hear private details. With authentication off, anyone using this device can start a new private conversation without unlocking Nex, subject to the selected checks.", systemImage: "exclamationmark.triangle")
                .font(.footnote).foregroundStyle(.orange)
        }
        Toggle("Apply to other signed-in devices", isOn: $all)
        Button("Save private conversation settings") { Task { await save() } }
            .disabled((settings == saved && !all) || !(1...31_536_000).contains(settings.seconds))
        Divider()
        faceControls
    }

    @ViewBuilder private var duration: some View {
        Picker("Authorization window", selection: Binding(get: { custom ? 0 : settings.seconds }, set: { value in
            custom = value == 0
            if value > 0 { settings.seconds = value }
            if value == -1 { settings.frequency = .manual }
        })) {
            ForEach(PrivateVoicePolicy.durations, id: \.self) { seconds in
                Text(Duration.seconds(seconds).formatted(.units(allowed: [.hours, .minutes]))).tag(seconds)
            }
            Text("Custom").tag(0)
            Text("Unlimited").tag(-1)
        }
        if custom {
            TextField("Duration in seconds", value: $settings.seconds, format: .number)
            Text("Choose 1 second to 1 year.").font(.caption).foregroundStyle(.secondary)
        }
        Toggle("Restart timer after each interaction", isOn: $settings.inactivity)
    }

    @ViewBuilder private var faceControls: some View {
        if let face {
            if face.available {
                Button(face.enrolled ? "Replace face profile" : "Enroll your face") {
                    Task { await changeFace(removing: false) }
                }
                Text("Use the active local camera preview while alone. Nex stores an encrypted face template for your account. Enrolled faces are checked on enabled cameras. Voice profiles are managed in Voice & Recording.")
                    .font(.footnote).foregroundStyle(.secondary)
            } else {
                Text("Install the local presence models on Excalibur to use camera checks.")
            }
            if face.enrolled {
                Button("Delete face profile", role: .destructive) { Task { await changeFace(removing: true) } }
            }
        }
    }

    private func load() async {
        do {
            let api = try model.connection()
            let policy: PrivateVoicePolicy = try await api.get(PrivateVoicePath.base + "settings")
            settings = policy
            saved = policy
            custom = !PrivateVoicePolicy.durations.contains(policy.seconds)
            face = try await api.get(PrivateVoicePath.base + "face")
        } catch { issue = error.localizedDescription }
    }

    private func save() async {
        struct Change: Encodable { let policy: PrivateVoicePolicy; let all: Bool }
        working = true
        defer { working = false }
        do {
            let body = Change(policy: settings, all: all)
            saved = try await model.connection().send(PrivateVoicePath.base + "settings", method: "PUT", body: body)
            all = false
            issue = nil
        } catch { issue = error.localizedDescription }
    }

    private func changeFace(removing: Bool) async {
        working = true
        defer { working = false }
        do {
            let api = try model.connection()
            guard removing || !model.cameras.recording else {
                throw NexError.capture("Stop video recording before face enrollment.")
            }
            let jpeg = removing ? nil : model.cameras.latestPresenceJPEG
            guard removing || jpeg != nil else {
                throw NexError.capture("Start a local camera in Observe only and wait for the preview.")
            }
            let reason = removing ? "Remove your face profile" : "Enroll your face for private conversations"
            face = try await model.privacy.withBiometrics(reason) { context in
                let key = try OwnerKey.load(using: context, slot: api.biometricSlot)
                let subject = jpeg.map { "enroll-" + SHA256.hash(data: $0).map { String(format: "%02x", $0) }.joined() }
                var proof = try await OwnerKey.proof(api, key: key, purpose: "face", subject: subject ?? "delete")
                proof["action"] = removing ? "delete" : "enroll"
                proof["jpeg"] = jpeg?.base64EncodedString()
                return try await api.send(PrivateVoicePath.base + "face", body: proof)
            }
            issue = nil
        } catch { issue = error.localizedDescription }
    }
}
