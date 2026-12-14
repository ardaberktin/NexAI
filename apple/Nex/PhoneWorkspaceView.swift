#if os(iOS)
import SwiftUI

struct PhoneWorkspaceView<Content: View>: View {
    @Environment(\.colorScheme) private var scheme
    @Environment(\.verticalSizeClass) private var verticalSizeClass
    @ObservedObject var model: Controller
    let selection: WorkspaceTab
    let availableTabs: [WorkspaceTab]
    let select: (WorkspaceTab) -> Void
    @Binding var tool: WorkspaceTool?
    @ViewBuilder var content: () -> Content

    var body: some View {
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
                    PictureButton(model: model, size: 30)
                        .padding(.horizontal, 12)
                        .frame(height: 44)
                        .chatGlass()
                } else {
                    PictureButton(model: model, size: 64, stacked: true)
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
        .chatGlass()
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
        Menu {
            ForEach([WorkspaceTool.capture, .memory, .archive, .settings()]) { item in
                Button(item.title, systemImage: item.symbol) { tool = item }
            }
        } label: {
            Image(systemName: "line.3.horizontal")
                .font(.system(size: 19, weight: .medium))
                .frame(width: 44, height: 44)
                .contentShape(Circle())
        }
        .menuIndicator(.hidden)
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
    @ViewBuilder func chatGlass() -> some View {
        if #available(iOS 26, *) {
            glassEffect(.regular.interactive(), in: Capsule())
        } else {
            background(.regularMaterial, in: Capsule())
                .overlay { Capsule().strokeBorder(.primary.opacity(0.1)).allowsHitTesting(false) }
        }
    }
}
#endif
