import Combine
import Foundation

// Exercise AppPrivacy without a real device profile, saved session or archive.
struct PrivateAnswer {}
struct ServerProfile { let biometricSlot = "fixture" }
enum NexError: Error {
    case api(Int, String)
    case connection(String)
}

struct NexServerLink {
    func signIn(username: String, password: String, publicKey: Data) async throws -> ServerProfile {
        preconditionFailure("Unexpected sign-in")
    }
}

struct MacWorkspaceVisibility {
    init(privacy: AppPrivacy) {}
}

@MainActor
enum RememberedWorkspace {
    static var failure: Error?
    static func read(_ slot: String) throws -> String? {
        precondition(slot == "fixture")
        if let failure { throw failure }
        return "session"
    }
    static func save(_ token: String, for slot: String) throws { preconditionFailure("Unexpected save") }
    static func remove(_ slot: String) throws { precondition(slot == "fixture") }
}

final class NexAPI {
    let biometricSlot: String
    let signingDevice = "fixture"
    var workspaceToken: String?
    @MainActor var validate: () throws -> Void = {}

    init(_ profile: ServerProfile) throws { biometricSlot = profile.biometricSlot }

    @MainActor
    func bytes(_ path: String, method: String = "GET", headers: [String: String]) async throws -> Data {
        precondition(path == "/v1/privacy/session" && method == "GET")
        precondition(headers["X-Nex-Workspace"] == "session" && workspaceToken == nil)
        try validate()
        return Data()
    }

    func send<T>(_ path: String, body: [String: String]) async throws -> T {
        preconditionFailure("Unexpected biometric request")
    }
    func signOut() async throws { preconditionFailure("Unexpected sign-out") }
}

@MainActor
final class Controller {
    var serverProfile: ServerProfile? = ServerProfile()
    let api = try! NexAPI(ServerProfile())
    func connection() throws -> NexAPI { api }
    func signOut(revoke: Bool) async {
        precondition(!revoke)
        serverProfile = nil
    }
}

@main
@MainActor
enum WorkspaceLaunchCheck {
    static func main() async {
        let suite = "Nex.WorkspaceLaunchCheck.\(UUID())"
        let defaults = UserDefaults(suiteName: suite)!
        defer { defaults.removePersistentDomain(forName: suite) }
        func launch() -> AppPrivacy { AppPrivacy(deviceSlot: "fixture", defaults: defaults) }

        let initial = launch()
        precondition(initial.access == .locked)
        initial.autoLock.setDelay(.noAwayTimer)
        precondition(launch().access == .locked)
        initial.autoLock.setDelay(.dontLock)
        precondition(AppPrivacy(deviceSlot: "other", defaults: defaults).access == .locked)
        precondition(AppPrivacy(deviceSlot: nil, defaults: defaults).access == .locked)

        await checkRestore(launch())
        await checkInterruption(launch())
        await checkFailures(launch)
        await checkOffline(launch())
        print("Workspace launch checks passed")
    }

    private static func checkRestore(_ privacy: AppPrivacy) async {
        let model = Controller()
        var frames: [AppPrivacy.Access] = []
        let observation = privacy.$access.sink { frames.append($0) }
        precondition(frames == [.restoring] && !privacy.unlocked && !privacy.connected)
        model.api.validate = {
            precondition(privacy.authenticating && !privacy.presentingBiometrics)
            precondition(privacy.access == .restoring && !privacy.unlocked && !privacy.connected)
        }
        await privacy.unlock(model)
        precondition(frames == [.restoring, .unlocked] && privacy.connected)
        precondition(model.api.workspaceToken == "session")
        observation.cancel()

        privacy.autoLock.leave { privacy.lock() }
        privacy.autoLock.enter { privacy.lock() }
        precondition(privacy.unlocked && privacy.connected)
    }

    private static func checkInterruption(_ interrupted: AppPrivacy) async {
        let concurrent = Controller()
        concurrent.api.validate = { interrupted.lock() }
        await interrupted.unlock(concurrent)
        precondition(interrupted.access == .locked && concurrent.api.workspaceToken == nil)
    }

    private static func checkFailures(_ launch: () -> AppPrivacy) async {
        let failed = launch()
        RememberedWorkspace.failure = NexError.connection("Keychain unavailable")
        await failed.unlock(Controller())
        precondition(failed.access == .locked && failed.error != nil)
        RememberedWorkspace.failure = nil

        for status in [403, 500] {
            let rejected = launch()
            let server = Controller()
            server.api.validate = { throw NexError.api(status, "Rejected") }
            await rejected.unlock(server)
            precondition(rejected.access == .locked && !rejected.connected && !rejected.authenticating)
        }

        let revoked = Controller()
        revoked.api.validate = { throw NexError.api(401, "Revoked") }
        await launch().unlock(revoked)
        precondition(revoked.serverProfile == nil)
    }

    private static func checkOffline(_ local: AppPrivacy) async {
        let offline = Controller()
        offline.api.validate = { throw URLError(.notConnectedToInternet) }
        await local.unlock(offline)
        precondition(local.unlocked && !local.connected && offline.api.workspaceToken == nil)
    }
}
