#if os(macOS)
import SwiftUI

struct MacWorkspaceView<Content: View>: View {
    @ObservedObject var model: Controller
    @ObservedObject var chats: WorkspaceChats
    let creatingImage: Bool
    @State private var pageSearch = ""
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
    @State private var recordingWidth: CGFloat = 0

    var body: some View {
        NavigationSplitView(columnVisibility: $visibility) {
            sidebar
                .navigationSplitViewColumnWidth(min: 174, ideal: 216, max: 300)
        } detail: {
            GeometryReader { bounds in detail(width: bounds.size.width) }
                .toolbarBackground(selection == .chat ? .hidden : .automatic, for: .windowToolbar)
                .modifier(WorkspaceWindowTitle(selection: selection))
                .toolbar {
                    if #available(macOS 26, *), selection == .chat {
                        ToolbarSpacer(.flexible, placement: .automatic)
                    }
                    ToolbarItem(placement: .automatic) {
                        HStack(spacing: 0) {
                            if model.serverProfile != nil {
                                RecordingStatusPeers(local: .mac)
                            }
                            MacCaptureButton(capture: model.capture, cameras: model.cameras, showsTitle: selection == .chat) {
                                showingCapture = true
                            }
                        }
                        .fixedSize()
                        .onGeometryChange(for: CGFloat.self) { $0.size.width } action: { recordingWidth = $0 }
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

    private func detail(width: CGFloat) -> some View {
        // Reserve matching space on both sides so peer recording labels never push the portrait off center.
        let centeredWidth = width - 2 * (recordingWidth + 24)
        let sharesToolbar = selection == .chat && centeredWidth >= 120
        return content()
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            .background(Color(nsColor: .textBackgroundColor))
            .safeAreaInset(edge: .top, spacing: 0) {
                if selection == .chat {
                    PictureButton.chatHeader(model: model, title: chats.headerTitle, creatingImage: creatingImage)
                        .frame(maxWidth: sharesToolbar ? min(260, centeredWidth) : 260)
                        .padding(.top, sharesToolbar ? 8 : 0)
                        .frame(maxWidth: .infinity)
                        .background { ChatHeaderFade() }
                }
            }
            .ignoresSafeArea(.container, edges: sharesToolbar ? .top : [])
    }

    private var destination: Binding<Destination?> {
        Binding(get: {
            if selection == .pages { return nil }
            return selection == .chat ? .chat(chats.selected) : .tab(selection)
        }, set: { item in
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
            List(selection: destination) {
                Section("Workspace") {
                    chatRow(.main)
                    rows([.daybook, .activities, .feed, .ideas, .goals])
                }
                Section("Library") { rows([.files, .memory, .archive]) }
                if model.workspaceFeatures?[.pages] == true, model.privacy.connected {
                    PageDirectory(search: $pageSearch)
                }
                Section("Side chats") {
                    Button("New side chat", systemImage: "square.and.pencil") { dialogs.creating = true }
                        .buttonStyle(.plain)
                        .foregroundStyle(WorkspaceStyle.accent)
                        .disabled(chats.directory == nil || dialogs.working)
                        .padding(.vertical, 3)
                    ForEach(chats.directory?.sides ?? []) { chatRow($0) }
                }
            }
            .modifier(PageDirectorySync(model: model, search: pageSearch))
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
    @ObservedObject var cameras: CameraCoordinator
    let showsTitle: Bool
    let open: () -> Void

    var body: some View {
        Button(action: open) {
            if showsTitle || capture.recording || cameras.active { label.labelStyle(.titleAndIcon) } else { label.labelStyle(.iconOnly) }
        }
        .help("Voice and recording controls")
        .accessibilityLabel(
            cameras.active ? "Camera controls, camera active" : capture.recording ? "Recording controls, recording active" : "Voice and recording controls")
    }

    private var label: some View {
        Label {
            Text(cameras.active ? (cameras.recording ? "Video recording" : "Camera on") : capture.recording ? "Mac recording" : "Voice & recording")
        } icon: {
            if cameras.active {
                Image(systemName: "video.fill").foregroundStyle(cameras.recording || capture.recording ? Color.red : Color.accentColor)
            } else if capture.recording {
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
