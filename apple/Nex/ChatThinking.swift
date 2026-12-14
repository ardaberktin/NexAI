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

#if os(watchOS)
struct ChatThinkingPicker: View {
    @Binding var selection: ThinkingMode

    var body: some View {
        ThinkingPicker(title: "Typed chat thinking", icon: "brain.head.profile", selection: $selection)
    }
}
#else
struct ChatToolsPicker: View {
    @Binding var thinking: ThinkingMode
    @Binding var tools: ChatToolModes

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            VStack(alignment: .leading, spacing: 6) {
                Label("Thinking", systemImage: "brain.head.profile")
                Picker("Thinking", selection: $thinking) {
                    Text("Auto").tag(ThinkingMode.auto)
                    Text("On").tag(ThinkingMode.on)
                    Text("Off").tag(ThinkingMode.off)
                }
                .labelsHidden()
                Text("Auto lets Nex decide when to think before answering.")
                    .font(.caption)
                    .foregroundStyle(.secondary)
            }
            Divider()
            tool("Web search", icon: "globe", selection: $tools.web)
            tool("Image generation", icon: "photo", selection: $tools.image)
            Text("On runs the tool with your next message. Off lasts for this chat session. Auto lets Nex decide.")
                .font(.caption)
                .foregroundStyle(.secondary)
        }
        .pickerStyle(.segmented)
        .padding(16)
        .frame(width: 280)
        .fixedSize(horizontal: false, vertical: true)
    }

    private func tool(_ title: LocalizedStringKey, icon: String, selection: Binding<ChatToolMode>) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            Label(title, systemImage: icon)
            Picker(title, selection: selection) {
                Text("Auto").tag(ChatToolMode.auto)
                Text("On").tag(ChatToolMode.on)
                Text("Off").tag(ChatToolMode.off)
            }
            .labelsHidden()
        }
    }
}
#endif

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
