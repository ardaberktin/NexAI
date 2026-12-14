import SwiftUI

struct AccountConnectionsView: View {
    @ObservedObject var model: Controller
    @ObservedObject private var signIn: AccountSignIn
    @ObservedObject private var privacy: AppPrivacy
    @State private var refreshing = false
    @State private var clientToSave: GoogleAccountClient?

    init(model: Controller) {
        self.model = model
        signIn = model.accountSignIn
        privacy = model.privacy
    }

    var body: some View {
        Section {
            account("Gmail", .gmail, actions: "Send email.")
            account("Google Calendar", .calendar, actions: "Create events on your primary calendar.")
            if model.serverProfile != nil {
                HStack {
                    Button(googleButton, systemImage: "person.badge.key") { signIn.start(.google, model: model) }
                    if !signIn.busy {
                        Button("Google client setup") { signIn.showGoogleSetup = true }
                    }
                }
                .buttonStyle(.borderless)
                .disabled(signIn.busy || refreshing)
                if hasGoogleGrant || signIn.disconnecting == .google {
                    disconnectButton("Disconnect Google", provider: .google)
                }
            }

            account("TickTick", .ticktick, actions: "Create and complete tasks.")
            if model.serverProfile != nil {
                Button(tickTickButton, systemImage: "person.badge.key") { signIn.start(.ticktick, model: model) }
                    .disabled(signIn.busy || refreshing)
                if hasGrant("ticktick") || signIn.disconnecting == .ticktick {
                    disconnectButton("Disconnect TickTick", provider: .ticktick)
                }
                if signIn.awaitingUnlock {
                    Text("Unlock your workspace to continue.").foregroundStyle(.secondary)
                }
                if signIn.provider != nil {
                    Button("Cancel sign-in", action: signIn.cancel)
                } else if signIn.awaitingUnlock {
                    Button("Cancel", action: signIn.cancel)
                }
                Button(refreshing ? "Refreshing…" : "Refresh connection status", systemImage: "arrow.clockwise") {
                    Task { await refresh() }
                }
                .disabled(signIn.busy || refreshing)
            } else {
                Text("Pair with Excalibur to connect these accounts.")
                    .foregroundStyle(.secondary)
            }
            if let error = signIn.error { Text(error).foregroundStyle(.red) }
            if let confirmation = signIn.confirmation { Text(confirmation).foregroundStyle(.secondary) }
        }
        .task(id: privacy.connected ? model.serverProfile?.account.deviceId : nil) { await refresh() }
        .sheet(isPresented: $signIn.showGoogleSetup, onDismiss: saveSelectedClient) {
            GoogleConnectionSetup { client in
                clientToSave = client
                signIn.showGoogleSetup = false
            }
        }
    }

    private var googleButton: LocalizedStringKey {
        if signIn.provider == .google { return "Connecting Google…" }
        return hasGoogleGrant ? "Reconnect Google" : "Connect Google"
    }

    private var tickTickButton: LocalizedStringKey {
        if signIn.provider == .ticktick { return "Connecting TickTick…" }
        return hasGrant("ticktick") ? "Reconnect TickTick" : "Connect TickTick"
    }

    private var hasGoogleGrant: Bool { hasGrant("gmail") || hasGrant("calendar") }

    private func disconnectButton(_ label: LocalizedStringKey, provider: AccountProvider) -> some View {
        Button(signIn.disconnecting == provider ? "Disconnecting…" : label,
               systemImage: "minus.circle", role: .destructive) {
            signIn.disconnect(provider, model: model)
        }
        .disabled(signIn.busy || refreshing)
    }

    private func hasGrant(_ key: String) -> Bool {
        guard !model.statusUnavailable, let state = model.status?.connections?[key] else { return false }
        return ["connected", "reconnect", "denied", "unavailable", "unchecked"].contains(state)
    }

    private func account(_ label: LocalizedStringKey, _ account: ConnectedAccount,
                         actions: LocalizedStringKey) -> some View {
        let key = account.rawValue
        let access = model.status?.accountWriteAccess
        return Group {
            if hasGrant(key), let access {
                DisclosureGroup {
                    writeControls(account, goals: access[key], actions: actions)
                } label: {
                    LabeledContent(label) { Text(status(key)) }
                }
            } else {
                LabeledContent(label) { Text(status(key)) }
            }
        }
    }

    private func writeControls(_ account: ConnectedAccount, goals: Bool?, actions: LocalizedStringKey) -> some View {
        Group {
            Toggle("Allow write access", isOn: Binding(get: { goals != nil }, set: { enabled in
                if enabled {
                    signIn.start(account.provider, model: model, enableWrite: account)
                } else {
                    signIn.updateWriteAccess(account, mode: .off, model: model)
                }
            }))
            Text(actions).font(.caption).foregroundStyle(.secondary)
            if let goals {
                Toggle("Allow writes in scheduled goals", isOn: Binding(get: { goals }, set: { enabled in
                    signIn.updateWriteAccess(account, mode: enabled ? .scheduled : .interactive, model: model)
                }))
            }
        }
        .disabled(signIn.busy || refreshing)
    }

    private func status(_ key: String) -> LocalizedStringKey {
        guard model.serverProfile != nil else { return "Pair to connect" }
        if refreshing { return "Checking…" }
        switch model.statusUnavailable ? nil : model.status?.connections?[key] {
        case "connected": return model.status?.accountWriteAccess?[key] == nil
            ? "Connected (read-only)" : "Connected (read & write)"
        case "reconnect": return "Reconnect needed"
        case "disconnected": return "Not connected"
        case "denied": return "Access denied"
        case "unavailable": return "Temporarily unavailable"
        case "unchecked": return "Not verified"
        default: return "Status unavailable"
        }
    }

    private func refresh() async {
        guard privacy.connected, model.serverProfile != nil, !refreshing else { return }
        refreshing = true
        defer { refreshing = false }
        try? await model.refreshStatus(verifyConnections: true)
    }

    private func saveSelectedClient() {
        let enableWrite = signIn.setupWriteAccount
        signIn.clearSetupWriteAccount()
        guard let clientToSave else { return }
        self.clientToSave = nil
        signIn.start(.google, model: model, client: clientToSave, enableWrite: enableWrite)
    }
}
