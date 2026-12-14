#if os(iOS)
import SwiftUI

struct PhoneWorkspaceView<Content: View>: View {
    @Environment(\.colorScheme) private var scheme
    @Environment(\.verticalSizeClass) private var verticalSizeClass
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @ObservedObject var model: Controller
    @ObservedObject var chats: WorkspaceChats
    let creatingImage: Bool
    @State private var showingTray = false
    let selection: WorkspaceTab
    let availableTabs: [WorkspaceTab]
    let select: (WorkspaceTab) -> Void
    @Binding var tool: WorkspaceTool?
    @ViewBuilder var content: () -> Content

    var body: some View {
        GeometryReader { bounds in
            let width = min(380, bounds.size.width * 0.82)
            ZStack(alignment: .leading) {
                workspace
                    .allowsHitTesting(!showingTray)
                    .accessibilityHidden(showingTray)
                    .overlay {
                        if showingTray {
                            Color.black.opacity(0.28)
                                .ignoresSafeArea()
                                .onTapGesture { showTray(false) }
                                .gesture(DragGesture().onEnded { drag in
                                    if drag.translation.width < -24 { showTray(false) }
                                })
                        }
                    }
                    .offset(x: showingTray ? width : 0)
                if showingTray {
                    PhoneChatTray(model: model, chats: chats, inChat: selection == .chat) { item in
                        showTray(false)
                        tool = item
                    } open: { thread in
                        chats.select(thread)
                        select(.chat)
                        showTray(false)
                    } close: { showTray(false) }
                    .frame(width: width)
                    .transition(.move(edge: .leading))
                }
            }
            .simultaneousGesture(openGesture)
        }
    }

    private var openGesture: some Gesture {
        DragGesture(minimumDistance: 20).onEnded { drag in
            guard !showingTray, drag.startLocation.x < 28,
                  drag.translation.width > 48, drag.translation.width > abs(drag.translation.height) else { return }
            showTray(true)
        }
    }

    private func showTray(_ visible: Bool) {
        if visible {
            UIApplication.shared.sendAction(#selector(UIResponder.resignFirstResponder), to: nil, from: nil, for: nil)
        }
        withAnimation(reduceMotion ? nil : .snappy(duration: 0.28)) { showingTray = visible }
    }

    private var workspace: some View {
        VStack(spacing: 0) {
            if selection != .chat {
                VStack(spacing: 0) {
                    workspaceHeader
                    if model.serverProfile != nil { RecordingStatusPeers(local: .iphone) }
                }
                .overlay(alignment: .bottom) { Divider().opacity(0.45) }
            }
            content()
                .frame(maxWidth: .infinity, maxHeight: .infinity)
                .safeAreaInset(edge: .top, spacing: 0) {
                    if selection == .chat { chatHeader }
                }
                .safeAreaInset(edge: .bottom, spacing: 0) {
                    WorkspaceTabBar(selection: selection, availableTabs: availableTabs, select: select)
                }
        }
        .background(WorkspaceStyle.background(scheme).ignoresSafeArea())
        .sheet(item: $tool) { selection in
            switch selection {
            case .settings(let category):
                SettingsView(model: model, initialCategory: category)
            case .memory:
                WorkspaceSheet(title: selection.title) { PersonalContextView(model: model) }
            case .archive:
                WorkspaceSheet(title: selection.title) { ArchiveView(model: model) }
            case .capture:
                WorkspaceSheet(title: selection.title) {
                    CaptureWorkspaceControls(model: model, capture: model.capture)
                }
            }
        }
    }

    private var chatHeader: some View {
        VStack(spacing: 4) {
            ZStack(alignment: .top) {
                HStack {
                    workspaceMenu.chatGlass()
                    Spacer()
                    chatActions
                }
                if verticalSizeClass == .compact {
                    PictureButton(model: model, size: 30, title: chats.headerTitle, creatingImage: creatingImage)
                        .padding(.horizontal, 12)
                        .frame(height: 44)
                        .chatGlass()
                        .padding(.horizontal, 104)
                } else {
                    PictureButton(model: model, size: 64, stacked: true, title: chats.headerTitle, creatingImage: creatingImage)
                        .padding(.horizontal, 100)
                }
            }
            .foregroundStyle(.primary)
            .frame(maxWidth: WorkspaceStyle.readable)
            .padding(.horizontal, WorkspaceStyle.inset)

            if model.serverProfile != nil {
                RecordingStatusPeers(local: .iphone)
                    .background(.regularMaterial, in: RoundedRectangle(cornerRadius: 8))
            }
        }
        .padding(.top, 4)
        .frame(maxWidth: .infinity)
        .background(alignment: .top) { ChatHeaderFade().frame(height: 52) }
    }

    private var chatActions: some View {
        HStack(spacing: 2) {
            captureButton
            Button { tool = .settings() } label: {
                Image(systemName: "gearshape")
                    .font(.system(size: 19, weight: .medium))
                    .frame(width: 44, height: 44)
                    .contentShape(Rectangle())
            }
            .accessibilityLabel("Settings")
        }
        .buttonStyle(.plain)
        .padding(.horizontal, 4)
        // Let each button show its own press feedback without stretching the shared glass.
        .chatGlass(interactive: false)
    }

    private var workspaceHeader: some View {
        HStack {
            workspaceMenu
                .background(.regularMaterial, in: RoundedRectangle(cornerRadius: 14))
            Spacer()
            PictureButton(model: model, size: 36)
            Spacer()
            captureButton
                .background(.regularMaterial, in: RoundedRectangle(cornerRadius: 14))
        }
        .frame(maxWidth: WorkspaceStyle.readable)
        .padding(.horizontal, WorkspaceStyle.inset)
        .padding(.vertical, 8)
        .frame(maxWidth: .infinity)
    }

    private var workspaceMenu: some View {
        Button { showTray(true) } label: {
            Image(systemName: "line.3.horizontal")
                .font(.system(size: 19, weight: .medium))
                .frame(width: 44, height: 44)
                .contentShape(Circle())
        }
        .buttonStyle(.plain)
        .fixedSize()
        .accessibilityLabel("Workspace menu")
    }

    private var captureButton: some View {
        CaptureStatusButton(capture: model.capture, idleColor: selection == .chat ? .primary : .secondary) {
            tool = .capture
        }
    }
}

enum WorkspaceTool: Hashable, Identifiable {
    case memory
    case archive
    case settings(SettingsCategory? = nil)
    case capture

    var id: Self { self }

    var title: LocalizedStringKey {
        switch self {
        case .memory: "Memory"
        case .archive: "Archive"
        case .settings: "Settings"
        case .capture: "Voice & recording"
        }
    }

    var symbol: String {
        switch self {
        case .memory: "person.text.rectangle"
        case .archive: "clock.arrow.circlepath"
        case .settings: "gearshape"
        case .capture: "waveform"
        }
    }
}

private struct CaptureStatusButton: View {
    @ObservedObject var capture: Capture
    let idleColor: Color
    let open: () -> Void

    var body: some View {
        Button(action: open) {
            Image(systemName: capture.recording ? "record.circle.fill" : "waveform")
                .font(.system(size: 18, weight: .medium))
                .foregroundStyle(capture.recording ? Color.red : idleColor)
                .frame(width: 44, height: 44)
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel(capture.recording ? "Recording controls, recording active" : "Voice and recording controls")
    }
}

extension View {
    @ViewBuilder func chatGlass(radius: CGFloat = 100, interactive: Bool = true) -> some View {
        let shape = RoundedRectangle(cornerRadius: radius, style: .circular)
        if #available(iOS 26, *) {
            glassEffect(.regular.interactive(interactive), in: shape)
        } else {
            background(.regularMaterial, in: shape)
                .overlay { shape.strokeBorder(.primary.opacity(0.1)).allowsHitTesting(false) }
        }
    }
}
#endif
