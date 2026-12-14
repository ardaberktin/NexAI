#if os(iOS)
import SwiftUI

struct PhoneChatTray: View {
    @Environment(\.colorScheme) private var scheme
    @ObservedObject var model: Controller
    @ObservedObject var chats: WorkspaceChats
    let inChat: Bool
    let showTool: (WorkspaceTool) -> Void
    let open: (ChatThread) -> Void
    let close: () -> Void
    @State private var search = ""
    @FocusState private var searching: Bool
    @State private var dialogs = ChatDialogs()

    private var visibleChats: [ChatThread] {
        let query = search.trimmingCharacters(in: .whitespacesAndNewlines)
        return (chats.directory?.sides ?? []).filter { query.isEmpty || $0.title.localizedStandardContains(query) }
    }

    var body: some View {
        VStack(spacing: 0) {
            header
            List {
                if search.isEmpty && !searching { shortcuts }
                if model.workspaceFeatures?[.pages] == true, model.privacy.connected {
                    PageDirectory(search: $search, close: close)
                }
                sideChats
            }
            .modifier(PageDirectorySync(model: model, search: search))
            .listStyle(.plain)
            .scrollContentBackground(.hidden)
            .scrollDismissesKeyboard(.interactively)
            .environment(\.defaultMinListRowHeight, 0)
            .padding(.horizontal, 10)
            footer
        }
        .background(WorkspaceStyle.background(scheme).ignoresSafeArea())
        .accessibilityAction(.escape, close)
        .modifier(ChatManagement(model: model, chats: chats, dialogs: $dialogs, open: open))
    }

    @ViewBuilder private var shortcuts: some View {
        ForEach([WorkspaceTool.capture, .memory, .archive, .settings()]) { item in
            row(item.symbol, title: Text(item.title)) { showTool(item) }
        }
        Rectangle()
            .fill(.primary.opacity(0.12))
            .frame(height: 1)
            .padding(.horizontal, 14)
            .padding(.vertical, 12)
            .listRowInsets(EdgeInsets())
            .listRowSeparator(.hidden)
            .listRowBackground(Color.clear)
        thread(.main)
    }

    private var header: some View {
        HStack(spacing: 10) {
            NexMark(size: 34)
            Text("Nex").font(.system(.title2, design: .rounded, weight: .bold))
            Spacer()
            Button("Close menu", systemImage: "xmark", action: close)
                .labelStyle(.iconOnly)
                .font(.body.weight(.medium))
                .foregroundStyle(.secondary)
                .frame(width: 44, height: 44)
                .contentShape(Circle())
        }
        .padding(.leading, 22)
        .padding(.trailing, 12)
        .padding(.vertical, 12)
    }

    private var sideChats: some View {
        Section {
            if chats.directory == nil {
                Text("Connect to an updated Nex server to manage chats.")
                    .font(.callout).foregroundStyle(.secondary)
            } else if chats.directory?.sides.isEmpty == true {
                row("plus", title: Text("New side chat")) { dialogs.creating = true }
            } else if visibleChats.isEmpty {
                Text("No matching chats").font(.callout).foregroundStyle(.secondary)
            } else {
                ForEach(visibleChats) { thread($0) }
            }
        } header: {
            Text("Side chats")
                .textCase(.uppercase)
                .font(.caption.weight(.semibold))
                .foregroundStyle(.secondary)
                .padding(.top, 6)
                .padding(.bottom, 4)
        }
        .listRowBackground(Color.clear)
        .listRowSeparator(.hidden)
    }

    private func thread(_ item: ChatThread) -> some View {
        row(item.isMain ? "bubble.left.and.bubble.right" : "bubble.left",
            title: Text(verbatim: item.title), selected: inChat && chats.selected == item) {
            open(item)
        }
        .chatActions(for: item, dialogs: $dialogs, enabled: chats.directory != nil)
    }

    private func row(_ icon: String, title: Text, selected: Bool = false, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            HStack(spacing: 14) {
                Image(systemName: icon)
                    .frame(width: 24)
                    .foregroundStyle(WorkspaceStyle.accent)
                title
                    .lineLimit(2)
                    .multilineTextAlignment(.leading)
                    .fontWeight(selected ? .semibold : .regular)
                Spacer(minLength: 0)
            }
            .font(.body)
            .padding(.horizontal, 14)
            .padding(.vertical, 10)
            .frame(minHeight: 48)
            .background(WorkspaceStyle.accent.opacity(selected ? 0.16 : 0), in: RoundedRectangle(cornerRadius: 22))
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityAddTraits(selected ? .isSelected : [])
        .listRowInsets(EdgeInsets())
        .listRowSeparator(.hidden)
        .listRowBackground(Color.clear)
    }

    private var footer: some View {
        HStack(spacing: 10) {
            HStack(spacing: 8) {
                Image(systemName: "magnifyingglass").foregroundStyle(.secondary)
                TextField(model.workspaceFeatures?[.pages] == true ? "Search Pages and chats" : "Search side chats", text: $search)
                    .textFieldStyle(.plain)
                    .focused($searching)
                    .submitLabel(.search)
                    .onSubmit { searching = false }
                if !search.isEmpty {
                    Button("Clear search", systemImage: "xmark.circle.fill") { search = "" }
                        .labelStyle(.iconOnly)
                        .foregroundStyle(.secondary)
                }
            }
            .padding(.horizontal, 14)
            .frame(minHeight: 46)
            .background(.regularMaterial, in: Capsule())
            Button("New side chat", systemImage: "square.and.pencil") { dialogs.creating = true }
                .labelStyle(.iconOnly)
                .font(.title3)
                .frame(width: 46, height: 46)
                .background(WorkspaceStyle.accent.opacity(0.15), in: Circle())
                .disabled(chats.directory == nil || dialogs.working)
        }
        .padding(.horizontal, 18)
        .padding(.vertical, 12)
    }
}
#endif
