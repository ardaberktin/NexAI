#if os(iOS)
import AVFoundation

@MainActor
enum PhoneMicrophoneRoute {
    private static let session = AVAudioSession.sharedInstance()

    static var available: [MicrophoneInput] {
        (session.availableInputs ?? []).map(input)
    }

    static var current: MicrophoneInput? { session.currentRoute.inputs.first.map(input) }

    // A playback-only category hides all inputs. Listing ports must not start
    // recording, ask for permission or interrupt another app's playback.
    static func preparePicker() throws {
        guard session.category != .playAndRecord || session.mode != .default else { return }
        try session.setCategory(.playAndRecord, mode: .default,
                                options: [.allowBluetoothHFP, .defaultToSpeaker, .mixWithOthers])
    }

    static func activate(preferred: MicrophoneInput?, live: Bool, mixPlayback: Bool) throws {
        var options: AVAudioSession.CategoryOptions = [.allowBluetoothHFP, .defaultToSpeaker]
        if mixPlayback { options.insert(.mixWithOthers) }
        let mode: AVAudioSession.Mode = live ? .voiceChat : .default
        if session.category != .playAndRecord || session.mode != mode || session.categoryOptions != options {
            try session.setCategory(.playAndRecord, mode: mode, options: options)
        }
        try session.setActive(true)
        let port = session.availableInputs?.first { $0.uid == preferred?.id }
        if session.preferredInput?.uid != port?.uid || (port != nil && current?.id != port?.uid) {
            try session.setPreferredInput(port)
        }
    }

    private static func input(_ port: AVAudioSessionPortDescription) -> MicrophoneInput {
        MicrophoneInput(id: port.uid, name: port.portName)
    }
}
#endif
