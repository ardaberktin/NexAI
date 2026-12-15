import SwiftUI

struct ChatPrivacySettings: View {
    @ObservedObject var model: Controller
    @ObservedObject var privacy: AppPrivacy
    @State private var error: String?

    var body: some View {
        Section {
            option(.enabled)
            if let settings = model.chatPrivacy {
                if settings.supports(.all) {
                    option(.all).disabled(!settings[.enabled])
                }
                ForEach(ChatPrivacyGroup.allCases, id: \.self) { group in
                    let rules = group.rules.filter(settings.supports)
                    if !rules.isEmpty {
                        DisclosureGroup {
                            Text(group.detail)
                                .font(.callout).foregroundStyle(.secondary)
                                .fixedSize(horizontal: false, vertical: true)
                            ForEach(rules, id: \.self) { setting in
                                option(setting)
                                    .disabled(!settings[.enabled] || settings[.all])
                                    #if os(macOS)
                                    .padding(.leading, 18)
                                    .padding(.vertical, 3)
                                    #endif
                            }
                        } label: {
                            HStack {
                                Label(group.title, systemImage: group.icon)
                                Spacer()
                                Text("\(rules.filter { settings[$0] }.count) of \(rules.count)")
                                    .font(.caption).foregroundStyle(.secondary)
                            }
                        }
                    }
                }
            }
            explanation
            if model.savingChatPrivacy {
                ProgressView("Saving Chat privacy…").controlSize(.small)
            }
            if let error { Text(error).foregroundStyle(.red) }
        } header: {
            Text("Private Chat")
        } footer: {
            VStack(alignment: .leading, spacing: 4) {
                if !privacy.connected {
                    Text("Connect and unlock Nex to change these settings.")
                } else if model.chatPrivacy == nil && error == nil {
                    Text("Update Excalibur if these settings remain unavailable.")
                } else if model.chatPrivacy?[.enabled] == false {
                    Text("Your rules are paused. Messages that need protected information still go to the private inbox.")
                } else if model.chatPrivacy?[.all] == true {
                    Text("Every new Automatic message goes to the private inbox. Turn this off to use your individual rules again.")
                } else {
                    Text("In Automatic mode, any match sends the message to the private inbox. Rules apply to new typed messages across your devices.")
                }
                Text("Private exchanges stay out of Chat history and search. The inbox keeps answers for up to seven days.")
            }
        }
        .task(id: privacy.connected) {
            error = nil
            guard privacy.connected else { return }
            do { try await model.refreshStatus() }
            catch is CancellationError { }
            catch { self.error = error.localizedDescription }
        }
    }

    private var explanation: some View {
        DisclosureGroup {
            VStack(alignment: .leading, spacing: 10) {
                Text("In Message options, Private applies to one message. Chat history skips your optional rules. Automatic uses them.")
                Text("Nex checks the chat, attached photos and planned tools. If needed, the model checks the text and relevant conversation against your selected topics. It can miss a match. Choose Private for anything sensitive.")
                Text("Generated images, PDF creation, account tools, memory, recordings, Daybook, screen access, goals and replies quoting private answers always use the private inbox.")
                Text("Voice requests that need protected information wait for approval in Main chat. Approving a request keeps the answer on screen. Use Read aloud to hear it.")
                Text("Private Chat controls where messages are saved. Web and connected services still receive the details needed to run a tool. Files and scheduled actions have their own storage.")
            }
            .font(.callout).foregroundStyle(.secondary)
            .fixedSize(horizontal: false, vertical: true)
        } label: {
            Label("How Nex decides", systemImage: "info.circle")
        }
    }

    private func option(_ setting: ChatPrivacy.Setting) -> some View {
        Toggle(setting.title, isOn: binding(setting))
            .disabled(!privacy.connected || model.chatPrivacy == nil || model.savingChatPrivacy)
    }

    private func binding(_ setting: ChatPrivacy.Setting) -> Binding<Bool> {
        Binding(get: { model.chatPrivacy?[setting] ?? (setting == .enabled) }, set: { enabled in
            Task {
                error = nil
                do { try await model.setChatPrivacy(setting, enabled: enabled) }
                catch is CancellationError { }
                catch { self.error = error.localizedDescription }
            }
        })
    }
}

struct PrivateMessageBadge: View {
    let item: PrivateAnswer
    @State private var showingRule = false

    var body: some View {
        Group {
            if let rule = item.privacyRule {
                Button { showingRule = true } label: {
                    HStack(spacing: 4) {
                        badge
                        Image(systemName: "info.circle")
                    }
                }
                .buttonStyle(.plain)
                .accessibilityHint("Show why this message is private")
                .popover(isPresented: $showingRule) {
                    VStack(alignment: .leading, spacing: 6) {
                        Text("Why this message is private").font(.headline)
                        explanation(rule)
                    }
                    .frame(idealWidth: 255, maxWidth: 280, alignment: .leading)
                    .fixedSize(horizontal: false, vertical: true)
                    .padding()
                    .presentationCompactAdaptation(.popover)
                }
            } else {
                badge
            }
        }
        .font(.caption).foregroundStyle(.secondary)
    }

    private var badge: some View {
        Label(item.speaker == "recognized" ? "Private · Recognized voice" : "Private", systemImage: "lock.fill")
    }

    private func explanation(_ rule: String) -> Text {
        switch rule {
        case "manual": Text("You chose Private for this message.")
        case "reply": Text("You replied to protected content.")
        case "uncertain": Text("Nex couldn’t rule out a match with one of your selected topics.")
        default:
            if let setting = ChatPrivacy.Setting(rawValue: rule) {
                Text("This message matched your “\(setting.title)” rule when sent.")
            } else {
                Text("This message matched a Private Chat rule when sent.")
            }
        }
    }
}
