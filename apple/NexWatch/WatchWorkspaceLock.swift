import Foundation

struct WatchWorkspaceLock {
    private let defaults: UserDefaults
    private let remembered = "watch.rememberedWorkspaceScope"
    private let manuallyLocked = "watch.rememberedWorkspaceLocked"

    init(defaults: UserDefaults = .standard) { self.defaults = defaults }

    func remembers(_ scope: String?) -> Bool {
        guard let scope else { return false }
        return defaults.string(forKey: remembered) == scope
    }

    func canResume(_ scope: String?) -> Bool {
        remembers(scope) && !defaults.bool(forKey: manuallyLocked)
    }

    func remember(_ scope: String) {
        defaults.set(scope, forKey: remembered)
        defaults.removeObject(forKey: manuallyLocked)
    }

    func requireConfirmation(_ scope: String?) {
        if remembers(scope) { defaults.set(true, forKey: manuallyLocked) }
    }

    func forget() {
        defaults.removeObject(forKey: remembered)
        defaults.removeObject(forKey: manuallyLocked)
    }
}
