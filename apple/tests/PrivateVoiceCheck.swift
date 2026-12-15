import Foundation

@main
struct PrivateVoiceCheck {
    static func main() throws {
        let defaults = PrivateVoicePolicy()
        precondition(defaults.frequency == .timed && defaults.seconds == 1800)
        precondition(defaults.people && defaults.speakers && !defaults.locked && !defaults.remember)
        precondition(PrivateVoicePolicy.durations == [60, 300, 900, 1800, 3600, 7200, 14400, 28800, 86400])
        for preset in PrivateVoicePolicy.Preset.allCases {
            var policy = PrivateVoicePolicy(preset)
            switch preset {
            case .maximum:
                precondition(policy.frequency == .always && policy.face && policy.voice && !policy.resume)
            case .balanced:
                precondition(policy == defaults)
            case .handsFree:
                precondition(policy.frequency == .never && policy.face && policy.voice)
            case .voiceOnly:
                precondition(policy.voice && !policy.needsCamera && policy.frequency == .never)
            case .unrestricted:
                precondition(!policy.needsCamera && !policy.voice && !policy.speakers && policy.frequency == .never)
            }
            policy.seconds = 37
            for frequency in [PrivateVoicePolicy.Frequency.always, .timed, .manual, .never] {
                policy.frequency = frequency
                let wire = try JSONEncoder().encode(policy)
                let read = try JSONDecoder().decode(PrivateVoicePolicy.self, from: wire)
                precondition(read == policy)
            }
        }
        let payload = Data(#"{"authentication":true}"#.utf8)
        let grant = try JSONDecoder().decode(PrivateVoiceAuthorization.self, from: payload)
        precondition(grant.authentication && grant.ticket == nil)
        precondition(PrivateVoicePath.socket != "/v1/live")
        try checkPauseBoundaries()
    }

    private static func checkPauseBoundaries() throws {
        func decode(_ value: String) throws -> PrivateVoicePause {
            try JSONDecoder().decode(PrivateVoicePause.self, from: Data(value.utf8))
        }
        let manual = try decode(#"{"pause":true}"#)
        let oldServer = try decode(#"{"pause":false}"#)
        let initial = try decode(#"{"pause":true,"checkIn":8}"#)
        let another = try decode(#"{"pause":true,"checkIn":10}"#)
        let ended = try decode(#"{"pause":false,"checkIn":8}"#)
        precondition(ended.releases(initial))
        precondition(!initial.releases(initial) && !ended.releases(ended) && !ended.releases(nil))
        precondition(!ended.releases(manual) && !ended.releases(another))
        precondition(!oldServer.releases(manual) && !oldServer.releases(initial))
    }
}
