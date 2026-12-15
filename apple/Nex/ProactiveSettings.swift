import SwiftUI

private struct CoachingPreferences: Codable, Equatable {
    var enabled: Bool
    var spoken: Bool
    var personal: Bool
    var locked: Bool
    var device: String
    var zone: String
    var quiet: Bool
    var start: Int
    var end: Int
    var snooze: String
    var cooldown: Int
    var interval: Int
    var interests: String
    var address: String
    var style: String
    var retention: Int
}

private struct CoachingSnapshot: Decodable {
    var settings: CoachingPreferences
    let checked: String?
    let failure: String?
}

struct ProactiveSettings: View {
    @ObservedObject var model: Controller
    @ObservedObject var privacy: AppPrivacy
    @State private var snapshot: CoachingSnapshot?
    @State private var issue: String?
    @State private var loading = false

    var body: some View {
        if !privacy.connected {
            Text("Unlock the workspace to manage check-ins.")
        } else if !model.workspaceFeatureEnabled(.activities) {
            Text("Enable Activities under Workspace to manage check-ins.")
        } else if let snapshot {
            CoachingForm(model: model, snapshot: snapshot)
        } else {
            Section {
                if let issue {
                    Text(issue).foregroundStyle(.secondary)
                    Button("Try again") { Task { await load() } }
                } else {
                    ProgressView("Loading preferences…").task { await load() }
                }
            }
        }
    }

    private func load() async {
        guard !loading else { return }
        loading = true
        defer { loading = false }
        let generation = privacy.generation
        do {
            let result: CoachingSnapshot = try await model.connection().get("/v1/workspace/activity-coaching")
            guard privacy.generation == generation, !Task.isCancelled else { return }
            snapshot = result
        } catch { issue = error.localizedDescription }
    }
}

private struct CoachingForm: View {
    let model: Controller
    @State private var preferences: CoachingPreferences
    @State private var saved: CoachingSnapshot
    @State private var saving = false
    @State private var issue: String?
    @State private var confirmReduction = false

    init(model: Controller, snapshot: CoachingSnapshot) {
        self.model = model
        _preferences = State(initialValue: snapshot.settings)
        _saved = State(initialValue: snapshot)
    }

    var body: some View {
        Group {
            Section {
                Toggle("Proactive conversations", isOn: $preferences.enabled)
                Picker("Receive on", selection: $preferences.device) {
                    Text("First available device").tag("either")
                    Text("Mac").tag("mac")
                    Text("iPhone").tag("iphone")
                }
                Toggle("Spoken invitations", isOn: $preferences.spoken)
                if preferences.spoken {
                    Toggle("Allow invitations while locked", isOn: $preferences.locked)
                    Toggle("Read personal details when authorized", isOn: $preferences.personal)
                }
            } header: {
                Text("Check-ins")
            } footer: {
                Text("Nex uses recent activity to decide when to show a private check-in card.")
                if preferences.spoken {
                    Text("Anyone nearby may hear a general notice. With Live Conversation on, you can reply without a wake word while recording audio.")
                    if preferences.personal {
                        Text("Reading details aloud requires an unlocked workspace, audio recording off and private voice authorization. Other devices pause recording during a private check-in.")
                    } else {
                        Text("Personal details stay on the card. Replying by voice won’t read them aloud.")
                    }
                }
            }
            if preferences.spoken && model.liveVoice {
                CheckInMicrophoneSetting(model: model)
            }
            if preferences.enabled { timing; personalization }
            Section {
                Stepper("Keep observations for \(preferences.retention) days", value: $preferences.retention, in: 1...3650)
            } header: {
                Text("Activity history")
            } footer: {
                Text("Applies to new activity observations and corrections. Confirmed habits stay until deleted. Existing audio and transcript settings are unchanged.")
            }
            Section {
                Button("Save preferences") {
                    if preferences.retention < saved.settings.retention { confirmReduction = true }
                    else { Task { await save() } }
                }
                .disabled(preferences == saved.settings && preferences.zone == NexDate.timeZone)
                .confirmationDialog("Permanently remove older observations?", isPresented: $confirmReduction) {
                    Button("Shorten retention", role: .destructive) { Task { await save() } }
                }
                if saving { ProgressView() }
                if let issue { Text(issue).foregroundStyle(.red) }
                if let checked = saved.checked { Text("Last evaluation · \(NexDate.display(checked))").font(.caption) }
                if saved.failure != nil { Text("Local check-in generation was unavailable.").foregroundStyle(.secondary) }
            }
        }
        .disabled(saving)
    }

    private var timing: some View {
        Section {
            Stepper("Revisit ongoing activity after \(preferences.interval) min", value: $preferences.interval, in: 1...60)
            Stepper("Check-ins at least \(preferences.cooldown) min apart", value: $preferences.cooldown, in: 1...1440)
            Toggle("Quiet hours", isOn: $preferences.quiet)
            if preferences.quiet {
                hour("From", value: $preferences.start)
                hour("Until", value: $preferences.end)
                if preferences.start == preferences.end { Text("Quiet all day").font(.caption) }
            }
            if let end = WorkspaceDate.instant(preferences.snooze), end > .now {
                Button("Resume now") { preferences.snooze = "" }
                Text("Paused until \(end.formatted())").font(.caption)
            } else {
                Menu("Snooze") {
                    ForEach([1, 2, 4, 8, 24], id: \.self) { hours in
                        Button("\(hours) h") {
                            preferences.snooze = Date.now.addingTimeInterval(Double(hours * 3600)).ISO8601Format()
                        }
                    }
                }
            }
        } header: {
            Text("Timing · \(NexDate.timeZone)")
        } footer: {
            Text("Nex can reconsider sooner when your activity changes or it sees a better moment. It needs fresh observations to check in.")
        }
    }

    private func hour(_ title: LocalizedStringKey, value: Binding<Int>) -> some View {
        Picker(title, selection: value) {
            ForEach(0..<24, id: \.self) { hour in Text(String(format: "%02d:00", hour)).tag(hour) }
        }
    }

    private var personalization: some View {
        Section("Conversation preferences") {
            TextField("Coaching interests", text: $preferences.interests, axis: .vertical)
            TextField("How to address you", text: $preferences.address)
            TextField("Conversation style", text: $preferences.style, axis: .vertical)
        }
    }

    private func save() async {
        saving = true
        defer { saving = false }
        preferences.zone = NexDate.timeZone
        let generation = model.privacy.generation
        do {
            let response: CoachingSnapshot = try await model.connection().send(
                "/v1/workspace/activity-coaching", method: "PUT", body: preferences)
            guard generation == model.privacy.generation, !Task.isCancelled else { return }
            saved = response
            preferences = response.settings
            issue = nil
            // Start or stop delivery on this device without waiting for periodic sync.
            try? await model.refreshStatus()
        } catch { issue = error.localizedDescription }
    }
}
