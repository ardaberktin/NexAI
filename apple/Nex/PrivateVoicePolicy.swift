import Foundation

struct PrivateVoicePolicy: Codable, Equatable {
    enum Frequency: String, Codable { case always, timed, manual, never }
    enum Preset: String, CaseIterable {
        case maximum = "Maximum privacy"
        case balanced = "Balanced"
        case handsFree = "Hands-free"
        case voiceOnly = "Voice only"
        case unrestricted = "Unrestricted"
    }

    var frequency = Frequency.timed
    var seconds = 1800
    var inactivity = false
    var locked = false
    var remember = false
    var face = false
    var voice = false
    var people = true
    var speakers = true
    var headphones = false
    var resume = true

    var needsCamera: Bool { people || face }
    static let durations = [60, 300, 900, 1800, 3600, 7200, 14400, 28800, 86400]

    init(_ preset: Preset = .balanced) {
        switch preset {
        case .balanced: break
        case .maximum:
            frequency = .always
            face = true
            voice = true
            resume = false
        case .handsFree:
            frequency = .never
            face = true
            voice = true
        case .voiceOnly:
            frequency = .never
            voice = true
            people = false
        case .unrestricted:
            frequency = .never
            people = false
            speakers = false
        }
    }
}

struct PrivateVoiceAuthorization: Decodable {
    let authentication: Bool
    let ticket: String?
    let policy: PrivateVoicePolicy?
}

struct PrivateVoicePause: Decodable {
    let pause: Bool
    let checkIn: Int?

    func releases(_ previous: PrivateVoicePause?) -> Bool {
        guard !pause, let checkIn, let previous, previous.pause else { return false }
        return previous.checkIn == checkIn
    }
}

enum PrivateVoicePath {
    static let base = "/v1/privacy/private-voice/"
    static let socket = "/v1/private-live"
}
