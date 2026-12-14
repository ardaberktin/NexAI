import Combine
import Foundation
import LocalAuthentication

@MainActor
final class AppPrivacy: ObservableObject {
    enum Access {
        case restoring, locked, unlocked
    }

    let autoLock: AppAutoLock
    @Published private(set) var access: Access
    var unlocked: Bool { access == .unlocked }
    @Published private(set) var connected = false
    @Published private(set) var authenticating = false
    private(set) var presentingBiometrics = false
    @Published var items: [PrivateAnswer] = []
    @Published var resolvingRequest: String?
    @Published var error: String?
    private var context: LAContext?
    private(set) weak var activeAPI: NexAPI?
    var inboxFetch = 0
    private(set) var generation = UUID()
    #if os(macOS)
    var screenWork: String?
    private(set) lazy var macVisibility = MacWorkspaceVisibility(privacy: self)
    #endif

    init(deviceSlot: String?, defaults: UserDefaults = .standard) {
        let policy = AppAutoLock(deviceSlot: deviceSlot, defaults: defaults)
        autoLock = policy
        // The first frame precedes the scene's automatic unlock task.
        access = policy.delay == .dontLock ? .restoring : .locked
    }

    func lock() {
        autoLock.cancelExpiry()
        if autoLock.delay == .dontLock, let slot = autoLock.deviceSlot {
            do { try RememberedWorkspace.remove(slot) }
            catch { autoLock.setDelay(.immediately) }
        }
        access = .locked
        disconnect()
    }

    func disconnect() {
        generation = UUID()
        cancelBiometrics()
        if let api = activeAPI, let token = api.workspaceToken {
            api.workspaceToken = nil
            revoke(token, on: api)
        }
        activeAPI = nil
        #if os(macOS)
        screenWork = nil
        #endif
        connected = false
        items = []
        resolvingRequest = nil
        error = nil
    }

    func cancelBiometrics() {
        context?.invalidate()
        context = nil
        authenticating = false
        presentingBiometrics = false
    }

    func unlock(_ model: Controller) async {
        guard !authenticating, !autoLock.isAway else { return }
        let opening = generation
        do {
            if autoLock.delay == .dontLock, let profile = model.serverProfile,
               let token = try RememberedWorkspace.read(profile.biometricSlot) {
                try await restore(token, on: model.connection())
                return
            }
            // Lock Nex Now clears the session but keeps the device preference.
            if access == .restoring { access = .locked }
            try await withBiometrics("Open your Nex workspace") { context in
                self.access = .unlocked
                if model.serverProfile != nil {
                    try await self.startSession(model.connection(), context: context, remember: self.autoLock.delay == .dontLock)
                }
            }
        } catch NexError.api(401, _) {
            if opening == generation { await model.signOut(revoke: false) }
        } catch {
            guard opening == generation else { return }
            if access == .restoring { access = .locked }
            if !autoLock.isAway, !Task.isCancelled { self.error = error.localizedDescription }
        }
    }

    private func restore(_ token: String, on api: NexAPI) async throws {
        let opening = generation
        authenticating = true
        error = nil
        defer { if generation == opening { authenticating = false } }
        do {
            _ = try await api.bytes("/v1/privacy/session", headers: ["X-Nex-Workspace": token])
        } catch NexError.api(403, _) {
            if generation == opening { lock() }
            return
        } catch let failure as URLError {
            // This device can still open local features while the archive is offline.
            if generation == opening { access = .unlocked }
            throw failure
        }
        guard opening == generation else { throw CancellationError() }
        attach(token, to: api)
        access = .unlocked
    }

    private func startSession(_ api: NexAPI, context: LAContext, remember: Bool = false) async throws {
        let opening = generation
        let key = try OwnerKey.load(using: context, slot: api.biometricSlot)
        let purpose = remember ? "remember_unlock" : "unlock"
        var proof = try await OwnerKey.proof(api, key: key, purpose: purpose)
        proof["purpose"] = purpose
        guard opening == generation, self.context === context, !Task.isCancelled else { throw CancellationError() }
        let reply: [String: String] = try await api.send("/v1/privacy/unlock", body: proof)
        guard let token = reply["token"], !token.isEmpty else { throw NexError.connection("Missing workspace session.") }
        guard opening == generation, self.context === context, !Task.isCancelled else {
            revoke(token, on: api)
            throw CancellationError()
        }
        if remember {
            do {
                try RememberedWorkspace.save(token, for: api.biometricSlot)
                autoLock.setDelay(.dontLock)
            }
            catch {
                revoke(token, on: api)
                lock()
                throw error
            }
        }
        attach(token, to: api)
    }

    private func attach(_ token: String, to api: NexAPI) {
        api.workspaceToken = token
        activeAPI = api
        connected = true
    }

    private func revoke(_ token: String, on api: NexAPI) {
        Task { _ = try? await api.bytes("/v1/privacy/lock", method: "POST", headers: ["X-Nex-Workspace": token]) }
    }

    func changeDelay(_ delay: ReauthenticationDelay) async throws {
        guard delay != autoLock.delay else { return }
        if delay == .dontLock {
            guard let api = activeAPI, connected else { throw NexError.connection("Connect to your workspace to enable Don’t Lock.") }
            try await withBiometrics("Allow Nex to open without biometrics on this device") { context in
                try await self.startSession(api, context: context, remember: true)
            }
        } else if autoLock.delay == .dontLock, let slot = autoLock.deviceSlot {
            try RememberedWorkspace.remove(slot)
            autoLock.setDelay(delay)
            let opening = generation
            do {
                if let api = activeAPI, let token = api.workspaceToken {
                    _ = try await api.bytes("/v1/privacy/forget", method: "POST", headers: ["X-Nex-Workspace": token])
                }
            } catch {
                if generation == opening, autoLock.delay == delay { lock() }
                throw error
            }
        } else {
            autoLock.setDelay(delay)
        }
    }

    func signIn(_ link: NexServerLink, username: String, password: String,
                install: (ServerProfile, NexAPI) throws -> Void) async throws {
        disconnect()
        try await withBiometrics("Register this device for your Nex workspace") { context in
            let key = try OwnerKey.load(using: context, slot: UUID().uuidString)
            let profile = try await link.signIn(username: username, password: password,
                                                publicKey: key.publicKey.x963Representation)
            let api = try NexAPI(profile)
            do {
                guard self.context === context, !Task.isCancelled else { throw CancellationError() }
                try OwnerKey.save(key, slot: profile.biometricSlot)
                try await self.startSession(api, context: context)
                guard self.context === context, !Task.isCancelled else { throw CancellationError() }
                try install(profile, api)
                self.access = .unlocked
            } catch {
                self.lock()
                OwnerKey.discard(profile.biometricSlot)
                try? await api.signOut()
                throw error
            }
        }
    }

    func withBiometrics<Value>(_ reason: String, perform: (LAContext) async throws -> Value) async throws -> Value {
        guard !authenticating else { throw NexError.connection("Finish the current biometric request first.") }
        let current = LAContext()
        current.localizedFallbackTitle = ""
        current.touchIDAuthenticationAllowableReuseDuration = 0
        var failure: NSError?
        guard current.canEvaluatePolicy(.deviceOwnerAuthenticationWithBiometrics, error: &failure) else {
            throw failure ?? NexError.connection("Set up biometrics in system settings to use Nex.") as NSError
        }
        context = current
        authenticating = true
        presentingBiometrics = true
        error = nil
        defer {
            current.invalidate()
            if context === current { context = nil; authenticating = false; presentingBiometrics = false }
        }
        guard try await current.evaluatePolicy(.deviceOwnerAuthenticationWithBiometrics, localizedReason: reason),
              context === current else { throw CancellationError() }
        presentingBiometrics = false
        return try await perform(current)
    }
}
