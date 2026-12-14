import SwiftUI

struct SpeechRecordingSettings: View {
    @ObservedObject var model: Controller

    var body: some View {
        Section("Speech") {
            Picker("Speech language", selection: $model.language) {
                ForEach(NexLanguage.allCases) { Text($0.title).tag($0) }
            }
            QuestionChimeVolumeSetting()
            Toggle("Live Conversation", isOn: $model.liveVoice)
            if model.liveVoice {
                Text("Talk and interrupt naturally while connected to Excalibur. Recording can continue during the conversation.")
                    .foregroundStyle(.secondary)
            }
            Toggle("On-device transcription fallback", isOn: $model.useDeviceTranscription)
            if model.useDeviceTranscription {
                Text("Use Whisper on this device when Excalibur has no transcription model.")
                    .foregroundStyle(.secondary)
            }
            Toggle("Respond without a wake word", isOn: $model.automaticVoice)
            if model.automaticVoice {
                if model.liveVoice {
                    Toggle("Continuous listening while recording", isOn: $model.continuousListening)
                }
                Text(model.continuousListening && model.liveVoice
                     ? "While recording, microphone audio streams to Excalibur so Nex can hear longer requests and decide when to answer. This uses about 115 MB per hour before network overhead."
                     : "Nex checks short speech clips for questions while Live Conversation is enabled.")
                    .foregroundStyle(.secondary)
            } else {
                Toggle("Listen for “Hey Nex” questions", isOn: $model.handsFree)
                if model.handsFree {
                    Text("While recording, say “Hey Nex” followed by a question. Voice clips are processed locally when Excalibur is reachable.")
                        .foregroundStyle(.secondary)
                }
            }
        }
        if model.serverProfile != nil {
            CameraStorageSettings(model: model, cameras: model.cameras)
        }
        AppleRecoverySettings()
    }
}

private struct AppleRecoverySettings: View {
    @AppStorage(AppleModelRecovery.preferenceKey) private var enabled = false

    var body: some View {
        Section {
            Toggle("Allow Apple on-device AI recovery", isOn: $enabled)
        } footer: {
            #if os(macOS)
            Text("Use Apple’s offline speech and screen text recognition and system voice when Nex’s local engines are unavailable. For Apple speech recognition, select English or Turkish.")
            if !enabled && ScreenOCR.installed() == nil {
                Text("Screen text recognition needs Tesseract with its English and Turkish language data on this Mac.")
            }
            #else
            Text("Use Apple’s offline speech recognition and system voice when Nex’s local engines are unavailable. For Apple speech recognition, select English or Turkish.")
            #endif
        }
    }
}

private struct QuestionChimeVolumeSetting: View {
    @AppStorage(QuestionChime.volumeKey) private var volume = QuestionChime.defaultVolume

    var body: some View {
        let title: LocalizedStringKey = "Acknowledgement chime volume"
        VStack(alignment: .leading) {
            LabeledContent(title) {
                Text(volume, format: .percent.precision(.fractionLength(0)))
            }
            .accessibilityHidden(true)
            Slider(value: $volume, in: 0...1, step: 0.01) {
                Text(title)
            }
            .labelsHidden()
        }
    }
}
