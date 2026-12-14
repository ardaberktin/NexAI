import SwiftUI

@MainActor
final class WorkspaceChats: ObservableObject {
    @Published private(set) var active: WorkspaceChat
    @Published private(set) var directory: ChatDirectory?
    private(set) var main = WorkspaceChat()
    private var sides: [String: WorkspaceChat] = [:]

    init() {
        active = main
    }

    var selected: ChatThread {
        directory?.sides.first { $0.id == active.chatID } ?? .main
    }

    var headerTitle: String { selected.isMain ? "Nex" : selected.title }

    func select(_ thread: ChatThread) {
        guard active.chatID != thread.id else { return }
        if thread.isMain {
            active = main
        } else if directory?.sides.contains(thread) == true {
            let chat = sides[thread.id] ?? WorkspaceChat(chatID: thread.id)
            sides[thread.id] = chat
            active = chat
        }
        // A send can finish in the background. Retain only chats with local work
        // to restore, and load older pages on demand when a chat is reopened.
        sides = sides.filter { $0.value === active || $0.value.hasLocalWork }
    }

    func apply(_ snapshot: ChatDirectory) {
        guard snapshot.revision > (directory?.revision ?? -1) else { return }
        let retained = Set(snapshot.sides.map(\.id))
        sides = sides.filter { retained.contains($0.key) }
        if let directory, snapshot.cleared != directory.cleared {
            // A new instance also retires any outstanding history and paging requests.
            main = WorkspaceChat()
        }
        if !retained.contains(active.chatID), active !== main { active = main }
        directory = snapshot
    }

    func reconcilePrivate(_ items: [PrivateAnswer]) {
        main.reconcilePrivate(items)
        for chat in sides.values { chat.reconcilePrivate(items) }
    }

    func clearPrivateReplies() {
        main.clearPrivateReply()
        for chat in sides.values { chat.clearPrivateReply() }
    }
}
