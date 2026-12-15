import Combine
import Foundation

struct ReauthenticationDelay: Equatable {
    static let immediately = Self(seconds: 0)
    static let noAwayTimer = Self(seconds: -1)
    static let dontLock = Self(seconds: -3)
    static let maximumSeconds = 12 * 60 * 60

    let seconds: Int

    init(seconds: Int) {
        self.seconds = seconds == -3 || (-1...Self.maximumSeconds).contains(seconds) ? seconds : 0
    }

    func deadline(from start: ContinuousClock.Instant) -> ContinuousClock.Instant? {
        guard seconds >= 0 else { return nil }
        return start + .seconds(seconds)
    }
}

@MainActor
final class AppAutoLock: ObservableObject {
    private static let preferenceKey = "biometricReauthenticationDelaySeconds"
    private static let rememberedDeviceKey = "nex.rememberedUnlockDevice"

    @Published private(set) var delay: ReauthenticationDelay
    @Published private(set) var isAway = false
    private let defaults: UserDefaults
    private(set) var deviceSlot: String?
    private var deadline: ContinuousClock.Instant?
    private var expiry: Task<Void, Never>?
    private var attemptedUnlock = false
    private var requestingPermission = false

    init(deviceSlot: String? = nil, defaults: UserDefaults = .standard) {
        self.defaults = defaults
        delay = .immediately
        bind(to: deviceSlot)
    }

    func bind(to slot: String?) {
        deviceSlot = slot
        if let slot, defaults.string(forKey: Self.rememberedDeviceKey) == slot {
            delay = .dontLock
        } else {
            let saved = ReauthenticationDelay(seconds: defaults.object(forKey: Self.preferenceKey) as? Int ?? 0)
            delay = saved == .dontLock ? .immediately : saved
        }
    }

    func setDelay(_ delay: ReauthenticationDelay) {
        if delay == .dontLock {
            guard let deviceSlot else { return }
            defaults.set(deviceSlot, forKey: Self.rememberedDeviceKey)
        } else {
            defaults.removeObject(forKey: Self.rememberedDeviceKey)
            defaults.set(delay.seconds, forKey: Self.preferenceKey)
        }
        self.delay = delay
    }

    /// A system permission dialog can resign active without leaving the app.
    /// Background transitions must still run the normal lock policy.
    func requestPermission(_ prompt: @MainActor () async -> Bool) async -> Bool {
        guard !requestingPermission, !isAway else { return false }
        requestingPermission = true
        defer { requestingPermission = false }
        return await prompt()
    }

    func leave(at now: ContinuousClock.Instant = .now, temporarilyInactive: Bool = false,
               lock: @escaping @MainActor () -> Void) {
        if temporarilyInactive && requestingPermission { return }
        guard !isAway else { return }
        isAway = true
        attemptedUnlock = false
        guard let deadline = delay.deadline(from: now) else { return }
        self.deadline = deadline
        if deadline <= now {
            lockIfDue(at: now, lock: lock)
        } else {
            expiry = Task { [weak self] in
                do { try await Task.sleep(until: deadline, clock: .continuous) }
                catch { return }
                guard !Task.isCancelled else { return }
                self?.lockIfDue(at: .now, lock: lock)
            }
        }
    }

    func enter(at now: ContinuousClock.Instant = .now, lock: () -> Void) {
        guard isAway else { return }
        // iOS can suspend the expiry task while Nex is in the background.
        lockIfDue(at: now, lock: lock)
        cancelExpiry()
        isAway = false
    }

    func cancelExpiry() {
        expiry?.cancel()
        expiry = nil
        deadline = nil
    }

    func takeAutomaticUnlockAttempt() -> Bool {
        guard !isAway, !attemptedUnlock else { return false }
        attemptedUnlock = true
        return true
    }

    private func lockIfDue(at now: ContinuousClock.Instant, lock: () -> Void) {
        guard let deadline, deadline <= now else { return }
        self.deadline = nil
        lock()
    }
}
