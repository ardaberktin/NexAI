#if os(macOS)
import SwiftUI

struct MacWorkspaceView<Content: View>: View {
    @ObservedObject var model: Controller
    @ObservedObject var chats: WorkspaceChats
    let creatingImage: Bool
    @State private var dialogs = ChatDialogs()
    private enum Destination: Hashable {
        case tab(WorkspaceTab)
        case chat(ChatThread)
    }
    @Binding var selection: WorkspaceTab
    let availableTabs: [WorkspaceTab]
    @ViewBuilder var content: () -> Content
    @State private var visibility: NavigationSplitViewVisibility = .all
    @State private var showingCapture = false

    var body: some View {
        NavigationSplitView(columnVisibility: $visibility) {
            sidebar
                .navigationSplitViewColumnWidth(min: 174, ideal: 216, max: 300)
        } detail: {
            content()
                .frame(maxWidth: .infinity, maxHeight: .infinity)
                .background(Color(nsColor: .textBackgroundColor))
                .overlay(alignment: .top) {
                    if selection == .chat { ChatHeaderFade().frame(height: 10).opacity(0.65) }
                }
                .toolbarBackground(selection == .chat ? .hidden : .automatic, for: .windowToolbar)
                .modifier(WorkspaceWindowTitle(selection: selection))
                .toolbar {
                    if selection == .chat {
                        ToolbarItem(placement: .principal) {
                            PictureButton(model: model, size: 26, title: chats.headerTitle, creatingImage: creatingImage)
                                .frame(maxWidth: 260)
                        }
                    }
                    ToolbarItem(placement: .automatic) {
                        HStack(spacing: 0) {
                            if model.serverProfile != nil {
                                RecordingStatusPeers(local: .mac)
                            }
                            MacCaptureButton(capture: model.capture, showsTitle: selection == .chat) {
                                showingCapture = true
                            }
                        }
                        .fixedSize()
                    }
                }
        }
        .focusedSceneValue(\.workspaceTab, $selection)
        .focusedSceneValue(\.availableWorkspaceTabs, availableTabs)
        .sheet(isPresented: $showingCapture) {
            WorkspaceSheet(title: "Voice & recording") {
                CaptureWorkspaceControls(model: model, capture: model.capture)
            }
        }
    }

    private var destination: Binding<Destination?> {
        Binding(get: { selection == .chat ? .chat(chats.selected) : .tab(selection) }, set: { item in
            switch item {
            case .tab(let tab): selection = tab
            case .chat(let thread): open(thread)
            case nil: break
            }
        })
    }

    private func open(_ thread: ChatThread) {
        chats.select(thread)
        selection = .chat
    }

    private func chatRow(_ thread: ChatThread) -> some View {
        Label(thread.title, systemImage: thread.isMain ? WorkspaceTab.chat.symbol : "bubble.left")
            .lineLimit(1)
            .padding(.vertical, 3)
            .tag(Destination.chat(thread))
            .chatActions(for: thread, dialogs: $dialogs, enabled: chats.directory != nil)
    }

    private var sidebar: some View {
        VStack(alignment: .leading, spacing: 0) {
            PictureButton(model: model, size: 38)
            .padding(.horizontal, 18)
            .padding(.top, 8)
            .padding(.bottom, 14)

            List(selection: destination) {
                Section("Workspace") {
                    chatRow(.main)
                    rows([.daybook, .activities, .feed, .ideas, .goals])
                }
                Section("Library") { rows([.files, .memory, .archive]) }
                Section("Side chats") {
                    Button("New side chat", systemImage: "square.and.pencil") { dialogs.creating = true }
                        .buttonStyle(.plain)
                        .foregroundStyle(WorkspaceStyle.accent)
                        .disabled(chats.directory == nil || dialogs.working)
                        .padding(.vertical, 3)
                    ForEach(chats.directory?.sides ?? []) { chatRow($0) }
                }
            }
            .modifier(ChatManagement(model: model, chats: chats, dialogs: $dialogs, open: open))
            .listStyle(.sidebar)
            .accessibilityLabel("Workspace navigation")

            Divider().padding(.horizontal, 14)
            HStack(spacing: 9) {
                Image(systemName: "externaldrive")
                    .foregroundStyle(.secondary)
                    .accessibilityHidden(true)
                VStack(alignment: .leading, spacing: 2) {
                    Text("Excalibur").font(.subheadline.weight(.medium))
                    Text(connectionStatus).font(.caption).foregroundStyle(.secondary)
                }
                Spacer(minLength: 4)
                SettingsLink { Label("Settings", systemImage: "gearshape") }
                    .labelStyle(.iconOnly)
                    .buttonStyle(.borderless)
                    .help("Open Settings")
            }
            .padding(.horizontal, 18)
            .padding(.vertical, 14)
        }
    }

    private func rows(_ tabs: [WorkspaceTab]) -> some View {
        ForEach(tabs.filter(availableTabs.contains), id: \.self) { tab in
            Label(tab.title, systemImage: tab.symbol)
                .padding(.vertical, 3)
                .tag(Destination.tab(tab))
        }
    }

    private var connectionStatus: LocalizedStringKey {
        if model.serverProfile == nil { return "Signed out" }
        if model.statusUnavailable { return "Unavailable" }
        return model.status == nil ? "Connecting…" : "Connected"
    }
}

private struct WorkspaceWindowTitle: ViewModifier {
    let selection: WorkspaceTab

    @ViewBuilder func body(content: Content) -> some View {
        if #available(macOS 15, *) {
            content
                .navigationTitle(selection == .chat ? "Nex" : selection.title)
                .toolbar(removing: selection == .chat ? .title : nil)
        } else {
            content.navigationTitle(selection == .chat ? "" : selection.title)
        }
    }
}

private struct MacCaptureButton: View {
    @ObservedObject var capture: Capture
    let showsTitle: Bool
    let open: () -> Void

    var body: some View {
        Button(action: open) {
            if showsTitle || capture.recording { label.labelStyle(.titleAndIcon) } else { label.labelStyle(.iconOnly) }
        }
        .help("Voice and recording controls")
        .accessibilityLabel(
            capture.recording ? "Voice and recording controls, recording active" : "Voice and recording controls")
    }

    private var label: some View {
        Label {
            Text(capture.recording ? "Mac recording" : "Voice & recording")
        } icon: {
            if capture.recording {
                Image(systemName: "record.circle.fill").foregroundStyle(.red)
            } else {
                Image(systemName: "waveform")
            }
        }
    }
}

private struct WorkspaceTabKey: FocusedValueKey {
    typealias Value = Binding<WorkspaceTab>
}

private struct AvailableWorkspaceTabsKey: FocusedValueKey {
    typealias Value = [WorkspaceTab]
}

extension FocusedValues {
    fileprivate var workspaceTab: Binding<WorkspaceTab>? {
        get { self[WorkspaceTabKey.self] }
        set { self[WorkspaceTabKey.self] = newValue }
    }

    fileprivate var availableWorkspaceTabs: [WorkspaceTab]? {
        get { self[AvailableWorkspaceTabsKey.self] }
        set { self[AvailableWorkspaceTabsKey.self] = newValue }
    }
}

struct MacWorkspaceCommands: Commands {
    @FocusedBinding(\.workspaceTab) private var selection
    @FocusedValue(\.availableWorkspaceTabs) private var availableTabs

    var body: some Commands {
        CommandMenu("Go") {
            ForEach(availableTabs ?? [], id: \.self) { tab in
                Button {
                    selection = tab
                } label: {
                    Text(tab.title)
                }
                .keyboardShortcut(KeyEquivalent(Character(String(tab.rawValue))), modifiers: .command)
            }
            .disabled(selection == nil)
        }
    }
}
#endif
