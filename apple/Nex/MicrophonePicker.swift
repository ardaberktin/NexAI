import SwiftUI

struct MicrophonePicker: View {
    @ObservedObject var capture: Capture
    let canChange: Bool
    let select: (MicrophoneInput?) -> Void
    #if os(iOS)
    @State private var inputError: String?
    #endif

    var body: some View {
        // Read the device actually in use, including changes made outside Nex.
        // Only poll while the recording sheet is visible.
        TimelineView(.periodic(from: .now, by: 2)) { _ in
            let choices = MicrophoneChoices(inputs: available, preferred: capture.preferredMicrophone,
                                            active: capture.currentMicrophone)
            VStack(alignment: .leading, spacing: 6) {
                menu(choices)
                status(choices)
                    .font(.subheadline)
                    .foregroundStyle(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
        #if os(iOS)
        .onChange(of: !capture.recording && canChange, initial: true) { _, idle in
            inputError = nil
            guard idle else { return }
            do { try PhoneMicrophoneRoute.preparePicker() }
            catch { inputError = error.localizedDescription }
        }
        #endif
    }

    private var available: [MicrophoneInput] {
        #if os(macOS)
        MacMicrophoneRoute.available
        #else
        PhoneMicrophoneRoute.available
        #endif
    }

    private func menu(_ choices: MicrophoneChoices) -> some View {
        let selection = Binding<String?>(get: { choices.preferred?.id }, set: { id in
            guard id != choices.preferred?.id else { return }
            if let id {
                if let input = choices.inputs.first(where: { $0.id == id }) { select(input) }
            } else {
                select(nil)
            }
        })
        return LabeledContent("Microphone") {
            Picker("", selection: selection) {
                Text("Automatic").tag(String?.none)
                ForEach(choices.inputs) { input in
                    Text(verbatim: choices.label(for: input)).tag(Optional(input.id))
                }
                if choices.unavailable, let preferred = choices.preferred {
                    Text("\(preferred.name) (unavailable)").tag(Optional(preferred.id)).disabled(true)
                }
            }
            .pickerStyle(.menu)
            .labelsHidden()
            .disabled(!canChange)
        }
    }

    @ViewBuilder private func status(_ choices: MicrophoneChoices) -> some View {
        #if os(macOS)
        if let device = choices.active ?? choices.availablePreference ?? MacMicrophoneRoute.defaultInput,
           MacMicrophoneRoute.blockedByClosedLid(device) {
            Label("\(device.name) is disconnected while the lid is closed. Open the lid or choose another microphone.",
                  systemImage: "mic.slash")
        } else {
            activeStatus(choices)
        }
        #else
        activeStatus(choices)
        if let inputError { Text(inputError) }
        #endif
        if choices.unavailable {
            Text("Nex uses the system input when the selected microphone is unavailable.")
        } else if choices.usingAnotherInput, let preferred = choices.availablePreference {
            Button("Switch to \(choices.label(for: preferred))") { select(preferred) }
                .disabled(!canChange)
        }
    }

    @ViewBuilder private func activeStatus(_ choices: MicrophoneChoices) -> some View {
        if let active = choices.active {
            Label("Using \(choices.label(for: active))", systemImage: "mic.fill")
        } else if capture.recording {
            Label("Active microphone unknown", systemImage: "questionmark.circle")
        } else if choices.inputs.isEmpty && canChange {
            Text("No microphone detected. Check your connection and microphone access.")
        }
    }
}
