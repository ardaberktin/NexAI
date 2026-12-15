import Foundation

@main
struct AppAutoLockCheck {
    @MainActor
    static func main() async throws {
        let suite = "Nex.AppAutoLockCheck.\(UUID())"
        guard let defaults = UserDefaults(suiteName: suite) else { fatalError("Could not create test preferences") }
        defer { defaults.removePersistentDomain(forName: suite) }
        await checkCameraPermission(defaults)
        let policy = AppAutoLock(defaults: defaults)
        let start = ContinuousClock.now
        var locks = 0
        let lock: @MainActor () -> Void = { locks += 1 }

        precondition(policy.delay == .immediately)
        precondition(policy.takeAutomaticUnlockAttempt())
        precondition(!policy.takeAutomaticUnlockAttempt())
        policy.leave(at: start, lock: lock)
        policy.enter(at: start, lock: lock)
        precondition(locks == 1)
        precondition(policy.takeAutomaticUnlockAttempt())

        let custom = ReauthenticationDelay(seconds: 75)
        policy.setDelay(custom)
        precondition(AppAutoLock(defaults: defaults).delay == custom)
        policy.leave(at: start, lock: lock)
        precondition(policy.isAway && !policy.takeAutomaticUnlockAttempt())
        policy.enter(at: start + .seconds(74), lock: lock)
        precondition(!policy.isAway && locks == 1)

        policy.leave(at: start, lock: lock)
        policy.leave(at: start + .seconds(20), lock: lock)
        policy.enter(at: start + .seconds(75), lock: lock)
        precondition(locks == 2, "Duplicate away events must keep the original deadline")

        policy.setDelay(.noAwayTimer)
        policy.leave(at: start, lock: lock)
        policy.enter(at: start + .seconds(100_000), lock: lock)
        precondition(locks == 2)
        precondition(AppAutoLock(defaults: defaults).delay == .noAwayTimer)
        precondition(ReauthenticationDelay(seconds: -2) == .immediately)
        precondition(ReauthenticationDelay(seconds: ReauthenticationDelay.maximumSeconds + 1) == .immediately)

        policy.bind(to: "iphone-fixture")
        policy.setDelay(.dontLock)
        policy.leave(at: start, lock: lock)
        policy.enter(at: start + .seconds(200_000), lock: lock)
        precondition(locks == 2)
        let relaunched = AppAutoLock(defaults: defaults)
        relaunched.bind(to: "iphone-fixture")
        precondition(relaunched.delay == .dontLock)
        relaunched.bind(to: "other-login")
        precondition(relaunched.delay == .noAwayTimer)
        relaunched.bind(to: nil)
        precondition(relaunched.delay == .noAwayTimer)

        policy.setDelay(ReauthenticationDelay(seconds: 1))
        relaunched.bind(to: "iphone-fixture")
        precondition(relaunched.delay.seconds == 1)
        policy.leave(lock: lock)
        try await Task.sleep(for: .milliseconds(1200))
        precondition(locks == 3, "Nex must lock if it can run when the timer expires")
        policy.enter(lock: lock)
        precondition(locks == 3, "Returning after expiry must not lock again")

        policy.leave(lock: lock)
        policy.enter(lock: lock)
        try await Task.sleep(for: .milliseconds(1200))
        precondition(locks == 3, "A quick return must cancel the scheduled lock")
        let watch = WatchWorkspaceLock(defaults: defaults)
        precondition(!watch.canResume(nil))
        watch.remember("paired-workspace")
        precondition(WatchWorkspaceLock(defaults: defaults).canResume("paired-workspace"))
        precondition(!watch.canResume("other-workspace"))
        watch.requireConfirmation("paired-workspace")
        precondition(watch.remembers("paired-workspace") && !watch.canResume("paired-workspace"))
        watch.remember("paired-workspace")
        precondition(watch.canResume("paired-workspace"))
        watch.forget()
        precondition(!watch.canResume("paired-workspace"))
        print("App auto-lock checks passed")
    }

    @MainActor
    private static func checkCameraPermission(_ defaults: UserDefaults) async {
        let policy = AppAutoLock(defaults: defaults)
        var locks = 0
        let lock: @MainActor () -> Void = { locks += 1 }
        for answer in [true, false] {
            let allowed = await policy.requestPermission {
                policy.leave(temporarilyInactive: true, lock: lock)
                await Task.yield()
                precondition(!policy.isAway && locks == 0, "Camera prompt closed enrollment")
                return answer
            }
            policy.enter(lock: lock)
            precondition(allowed == answer && locks == 0)
        }
        policy.leave(temporarilyInactive: true, lock: lock)
        precondition(locks == 1 && policy.isAway, "Ordinary inactivity must still lock")
        policy.enter(lock: lock)

        _ = await policy.requestPermission {
            policy.leave(temporarilyInactive: true, lock: lock)
            policy.leave(lock: lock)
            precondition(locks == 2 && policy.isAway, "Backgrounding during permission must lock")
            return false
        }
        policy.enter(lock: lock)
    }
}
