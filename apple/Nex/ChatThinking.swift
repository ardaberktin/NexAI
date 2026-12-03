import SwiftUI

enum ChatThinkingMode: String, Codable, Sendable {
    case auto, on, off

    static let preferenceKey = "nex.chat.thinkingMode"
}

struct ChatThinkingPicker: View {
    @Binding var selection: ChatThinkingMode

    var body: some View {
        Picker(selection: $selection) {
            Text("Auto · Let Nex decide").tag(ChatThinkingMode.auto)
            Text("On · Think before answering").tag(ChatThinkingMode.on)
            Text("Off · Answer directly").tag(ChatThinkingMode.off)
        } label: {
            Label("Thinking", systemImage: "brain.head.profile")
        }
    }
}
