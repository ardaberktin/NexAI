import Foundation

enum AvatarStyle: String, Codable {
    case animation, image

    static func key(for scope: String) -> String { "nex.avatarStyle." + scope }
}

enum AvatarActivity: CaseIterable {
    case idle, listening, thinking, speaking

    static func shouldAnimate(enabled: Bool, reduceMotion: Bool, active: Bool) -> Bool {
        enabled && !reduceMotion && active
    }

    static func current(live: LiveConversation.State?, speaking: Bool, listening: Bool, working: Bool) -> Self {
        if speaking || live == .speaking { return .speaking }
        if live == .thinking || working { return .thinking }
        if live == .listening || listening { return .listening }
        return .idle
    }
}

/// All movement is a function of the same clock. No microphone, transcript or model output is sampled.
struct AvatarPose: Equatable {
    let activity: AvatarActivity
    let lift: Double
    let tilt: Double
    let ear: Double
    let wave: Double
    let gaze: Double
    let eyeHeight: Double
    let mouth: Double
    let pulse: Double

    init(_ activity: AvatarActivity, time: TimeInterval? = nil) {
        self.activity = activity
        let t = time ?? 0
        let breath = sin(1.9 * t)
        let rhythm = sin(5.2 * t)
        lift = 1.15 * breath + (activity == .speaking ? 0.7 * rhythm : 0)
        pulse = 0.5 + rhythm * 0.5
        // A quick blink and an occasional double blink, separated by long open intervals.
        let cycle = t.truncatingRemainder(dividingBy: 9)
        let blink = min(abs(cycle - 2.4), abs(cycle - 6.8), abs(cycle - 7.15))
        eyeHeight = min(1, max(0.08, blink / 0.115))
        let greeting = max(0, 1 - abs(cycle - 1.25) / 1.05)
        let twitch = max(0, 1 - abs(cycle - 5.1) / 0.34)
        ear = (activity == .listening ? 9 + 4 * rhythm : 0) + 14 * twitch
        wave = activity == .idle ? min(1, greeting * 2.6) * (78 + 17 * sin(12 * t)) : 0
        switch activity {
        case .idle:
            tilt = 2 * sin(1.4 * t) - 4 * greeting
            gaze = sin(0.9 * t)
        case .listening:
            tilt = -10 + 2 * breath
            gaze = -1.5
        case .thinking:
            tilt = 7 + 3 * breath
            gaze = 1.8 * cos(2.4 * t)
        case .speaking:
            tilt = 3 * sin(3.4 * t)
            gaze = 0.6 * breath
        }
        mouth = activity == .speaking ? 1.4 + 3.6 * abs(sin(12 * t) * cos(3.2 * t)) : 0
    }
}
