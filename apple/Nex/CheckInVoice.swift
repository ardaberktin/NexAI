import AVFoundation
import SwiftUI

extension Controller {
    // Keep microphone consent specific to this device and account.
    var checkInMicrophoneKey: String {
        "nex.checkInMicrophone." + (serverProfile?.workspaceScope ?? "signed-out")
    }

    var canReplyToCheckIn: Bool {
        liveVoice && !capture.interrupted && AVCaptureDevice.authorizationStatus(for: .audio) == .authorized &&
            (capture.ambient || UserDefaults.standard.bool(forKey: checkInMicrophoneKey))
    }
}

struct CheckInMicrophoneSetting: View {
    @AppStorage private var enabled: Bool
    @State private var denied = false

    init(model: Controller) {
        _enabled = AppStorage(wrappedValue: false, model.checkInMicrophoneKey)
    }

    var body: some View {
        Toggle("Listen for replies when recording is off", isOn: $enabled)
            .onChange(of: enabled) {
                guard enabled else { return }
                Task { @MainActor in
                    denied = !(await AVCaptureDevice.requestAccess(for: .audio))
                    if denied { enabled = false }
                }
            }
        if denied {
            Text("Allow microphone access in system settings to reply by voice.").foregroundStyle(.secondary)
        }
    }
}

/// A short, private check-in on another device can pause a running recorder.
/// Only that same recorder may resume, and the intent never survives a relaunch.
@MainActor
final class CheckInRecording {
    private weak var connection: NexAPI?

    init(connection: NexAPI) { self.connection = connection }

    func canResume(on model: Controller) -> Bool {
        guard let connection, (try? model.connection()) === connection else { return false }
        return model.canStartChatSpeech && !model.hasPendingVoiceRequest && !model.signingOut &&
            !model.capture.ambient && !model.capture.interrupted && !model.capture.recording
    }
}
