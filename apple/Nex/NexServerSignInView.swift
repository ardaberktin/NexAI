import SwiftUI

struct NexServerSignInView: View {
    @ObservedObject var model: Controller

    var body: some View {
        Form {
            NexServerSignInFields(model: model)
        }
        .formStyle(.grouped)
        .frame(maxWidth: 520, maxHeight: 640)
        .frame(maxWidth: .infinity, maxHeight: .infinity)
    }
}

struct NexServerSignInFields: View {
    @ObservedObject var model: Controller
    @State private var link = ""
    @State private var setup: NexServerSetup?
    @State private var username = ""
    @State private var password = ""
    @State private var submitting = false
    @State private var error: String?

    var body: some View {
        Group {
            if let setup {
                Section {
                    HStack {
                        Label(setup.displayName, systemImage: "server.rack")
                        Spacer()
                        Button("Change Server") { reset() }
                    }
                }
                accountFields(setup)
            } else {
                serverFields
            }
        }
        .disabled(submitting || model.signingOut)
        .onAppear {
            if link.isEmpty, let resetLink = model.resetSignInLink {
                link = resetLink
                connect()
            }
        }
    }

    private var serverFields: some View {
        Section {
            Label("Connect to Nex", systemImage: "server.rack")
                .font(.title2.bold())
            Text("Connect to Tailscale and paste your Nex server link. Server owners with HTTPS set up can also enter their full .ts.net name.")
                .foregroundStyle(.secondary)
            TextField("Server link or address", text: $link, prompt: Text("nex://… or server.tailnet.ts.net"))
                .autocorrectionDisabled()
                #if os(iOS)
                .textInputAutocapitalization(.never)
                .keyboardType(.URL)
                #endif
                .onSubmit(connect)
            issue
            Button(submitting ? "Checking Server…" : "Continue", action: connect)
                .buttonStyle(.borderedProminent)
                .disabled(link.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
        }
    }

    private func accountFields(_ setup: NexServerSetup) -> some View {
        let creating = setup.server.createsOwner
        return Section {
            Text(creating ? "Create your owner account" : "Sign in to Nex").font(.title2.bold())
            if creating { protection(setup.storage) }
            HostedUsernameField(username: $username)
            if creating {
                SecureField("New password", text: $password)
                    .textContentType(.newPassword)
                    .onSubmit(signIn)
                Text("Use at least 12 characters. Save this password to sign in on your other devices.")
                    .font(.footnote).foregroundStyle(.secondary)
            } else {
                SecureField("Password", text: $password)
                    .textContentType(.password)
                    .onSubmit(signIn)
            }
            issue
            Button(submitting ? "Connecting…" : creating ? "Create Owner Account" : "Sign In", action: signIn)
                .buttonStyle(.borderedProminent)
                .disabled(!available)
            if creating {
                Button("Sign In Instead") { useExistingAccount(setup) }
            }
        }
    }

    @ViewBuilder private func protection(_ storage: String?) -> some View {
        switch storage {
        case "managed":
            Label("Your server encrypts the archive and unlocks it automatically after a restart. You only need your Nex account password.",
                  systemImage: "lock.shield")
        case "luks2":
            Label("Your server uses encrypted storage managed by its administrator.", systemImage: "lock.shield")
        case "unmanaged":
            Label("Nex couldn’t verify encrypted storage. Camera and activity features may be unavailable.",
                  systemImage: "exclamationmark.triangle").foregroundStyle(.orange)
        default:
            Text("The owner can manage accounts on this server.").foregroundStyle(.secondary)
        }
    }

    @ViewBuilder private var issue: some View {
        if let message = error ?? model.message {
            Text(message).foregroundStyle(.secondary)
        }
    }

    private func reset() {
        link = ""
        setup = nil
        username = ""
        password = ""
        error = nil
    }

    private func connect() {
        guard !submitting, !model.signingOut, !link.isEmpty else { return }
        submitting = true
        error = nil
        Task {
            defer { submitting = false }
            do {
                setup = try await NexServerSetup.resolve(link)
                link = ""
            } catch is CancellationError {
                return
            } catch is DecodingError {
                self.error = "Check your server address. Nex couldn’t read the setup response."
            } catch let error as URLError where [.serverCertificateUntrusted, .secureConnectionFailed,
                                                 .serverCertificateHasBadDate, .serverCertificateNotYetValid,
                                                 .serverCertificateHasUnknownRoot].contains(error.code) {
                self.error = "Nex couldn’t verify the server certificate. Check your server address or use the Nex link from your administrator."
            } catch {
                self.error = error.localizedDescription
            }
        }
    }

    private func useExistingAccount(_ setup: NexServerSetup) {
        do {
            self.setup = NexServerSetup(server: try setup.server.forSignIn(), displayName: setup.displayName, storage: nil)
            password = ""
            error = nil
        } catch {
            self.error = error.localizedDescription
        }
    }

    private var available: Bool {
        guard let setup, !submitting, !model.signingOut, !username.isEmpty else { return false }
        return setup.server.createsOwner ? HostedPasswordFields.meetsRequirements(password) : !password.isEmpty
    }

    private func signIn() {
        guard available, let setup else { return }
        submitting = true
        error = nil
        let enteredPassword = password
        password = ""
        Task {
            defer { submitting = false }
            do {
                try await model.signIn(server: setup.server, username: username, password: enteredPassword)
            } catch is CancellationError {
                return
            } catch {
                self.error = error.localizedDescription
            }
        }
    }
}
