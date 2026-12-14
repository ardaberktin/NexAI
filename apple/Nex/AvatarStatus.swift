import SwiftUI

/// Observe the selected thread's send state without refreshing the workspace on every keystroke.
struct AvatarStatus: ViewModifier {
    @ObservedObject var model: Controller
    let chat: WorkspaceChat
    let creatingImage: Bool
    @ObservedObject private var capture: Capture
    @State private var sending = false
    @State private var speaking = false

    init(model: Controller, chat: WorkspaceChat, creatingImage: Bool) {
        self.model = model
        self.chat = chat
        self.creatingImage = creatingImage
        capture = model.capture
    }

    func body(content: Content) -> some View {
        let activity = AvatarActivity.current(
            live: model.liveState,
            speaking: speaking,
            listening: capture.voice || capture.listeningForQuestion,
            working: sending || creatingImage || model.chatSpeechID != nil
        )
        content
            .environment(\.avatarActivity, activity)
            .onReceive(model.replyPlayback.removeDuplicates()) { speaking = $0 }
            .onReceive(chat.$sending.removeDuplicates()) { sending = $0 }
    }
}
