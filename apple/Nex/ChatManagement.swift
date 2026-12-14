import SwiftUI

struct ChatDialogs {
    var creating = false
    var removing: ChatThread?
    var working = false
}

extension View {
    func chatActions(for thread: ChatThread, dialogs: Binding<ChatDialogs>, enabled: Bool = true) -> some View {
        modifier(ChatActions(thread: thread, dialogs: dialogs, enabled: enabled))
    }
}

private struct ChatActions: ViewModifier {
    let thread: ChatThread
    @Binding var dialogs: ChatDialogs
    let enabled: Bool

    func body(content: Content) -> some View {
        content
            .contextMenu { action }
            .swipeActions(edge: .trailing, allowsFullSwipe: false) { action }
    }

    @ViewBuilder private var action: some View {
        if enabled {
            Button(role: .destructive) {
                dialogs.removing = thread
            } label: {
                if thread.isMain {
                    Label("Clear", systemImage: "eraser")
                } else {
                    Label("Delete", systemImage: "trash")
                }
            }
            .disabled(dialogs.working)
        }
    }
}

struct ChatManagement: ViewModifier {
    let model: Controller
    @ObservedObject var chats: WorkspaceChats
    @Binding var dialogs: ChatDialogs
    let open: (ChatThread) -> Void
    @State private var name = ""
    @State private var failure: String?

    private var title: String { name.trimmingCharacters(in: .whitespacesAndNewlines) }

    func body(content: Content) -> some View {
        content
            .alert("New side chat", isPresented: $dialogs.creating) {
                TextField("Chat name", text: $name)
                Button("Cancel", role: .cancel) { name = "" }
                Button("Create") {
                    change(["action": "create", "title": title])
                    name = ""
                }
                .disabled(title.isEmpty || title.count > 80)
            } message: {
                if title.count > 80 { Text("Use up to 80 characters.") }
            }
            .alert(removalTitle, isPresented: isRemoving, presenting: dialogs.removing) { thread in
                Button("Cancel", role: .cancel) {}
                Button(thread.isMain ? "Clear" : "Delete", role: .destructive) {
                    change(["action": thread.isMain ? "clear" : "delete", "chat_id": thread.id])
                }
            } message: { thread in
                if thread.isMain {
                    Text("All messages in Main chat will be permanently removed. Recordings, goals, files, and saved memories will stay.")
                } else {
                    Text("This chat and its messages will be permanently deleted. Recordings, goals, files, and saved memories will stay.")
                }
            }
            .alert("Couldn’t update chats", isPresented: hasFailure) {
                Button("OK") { failure = nil }
            } message: { Text(failure ?? "") }
            .overlay { if dialogs.working { ProgressView().padding().background(.regularMaterial, in: Circle()) } }
    }

    private var removalTitle: Text {
        if let thread = dialogs.removing, !thread.isMain { return Text("Delete “\(thread.title)”?") }
        return Text("Clear Main chat?")
    }

    private var isRemoving: Binding<Bool> {
        Binding(get: { dialogs.removing != nil }, set: { if !$0 { dialogs.removing = nil } })
    }

    private var hasFailure: Binding<Bool> {
        Binding(get: { failure != nil }, set: { if !$0 { failure = nil } })
    }

    private func change(_ request: [String: String]) {
        guard !dialogs.working else { return }
        dialogs.working = true
        let generation = model.privacy.generation
        Task {
            defer { dialogs.working = false }
            do {
                let result = try await model.changeChats(request)
                guard generation == model.privacy.generation else { return }
                chats.apply(result.directory)
                if let id = result.created, let thread = chats.directory?.sides.first(where: { $0.id == id }) {
                    open(thread)
                }
            } catch {
                if generation == model.privacy.generation { failure = error.localizedDescription }
            }
        }
    }
}
