import SwiftUI

@MainActor
final class LiveThinkingPreference: ObservableObject {
    static let shared = LiveThinkingPreference()
    private let defaults: UserDefaults

    @Published var mode: ThinkingMode {
        didSet { defaults.set(mode.rawValue, forKey: ThinkingMode.livePreferenceKey) }
    }

    init(defaults: UserDefaults = .standard) {
        self.defaults = defaults
        mode = defaults.string(forKey: ThinkingMode.livePreferenceKey).flatMap(ThinkingMode.init(rawValue:)) ?? .off
    }
}

private struct ThinkingPicker: View {
    let title: LocalizedStringKey
    let icon: String
    @Binding var selection: ThinkingMode

    var body: some View {
        Picker(selection: $selection) {
            Text("Auto · Let Nex decide").tag(ThinkingMode.auto)
            Text("On · Think before answering").tag(ThinkingMode.on)
            Text("Off · Answer directly").tag(ThinkingMode.off)
        } label: {
            Label(title, systemImage: icon)
        }
    }
}

struct ChatThinkingPicker: View {
    @Binding var selection: ThinkingMode

    var body: some View {
        ThinkingPicker(title: "Typed chat thinking", icon: "brain.head.profile", selection: $selection)
    }
}

struct LiveThinkingPicker: View {
    @ObservedObject private var preference = LiveThinkingPreference.shared

    var body: some View {
        #if os(watchOS)
        choices.pickerStyle(.navigationLink)
        #else
        Menu {
            choices.pickerStyle(.inline)
        } label: {
            Label("Voice thinking · \(preference.mode.rawValue.capitalized)", systemImage: "waveform")
                #if os(iOS)
                .frame(minHeight: 44)
                #endif
        }
        .fixedSize(horizontal: true, vertical: false)
        .accessibilityLabel("Voice thinking")
        .accessibilityValue(preference.mode.rawValue.capitalized)
        #endif
    }

    private var choices: some View {
        ThinkingPicker(title: "Voice thinking", icon: "waveform", selection: $preference.mode)
    }
}
