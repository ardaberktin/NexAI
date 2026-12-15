import SwiftUI
import UniformTypeIdentifiers

struct ChatComposer: View {
    @ObservedObject var model: Controller
    @ObservedObject var chat: WorkspaceChat
    let openMainChat: () -> Void
    let send: (ThinkingMode) -> Void
    @AppStorage(ThinkingMode.chatPreferenceKey) private var thinking: ThinkingMode = .auto
    @FocusState private var focused: Bool
    @State private var pickingImage = false
    @State private var showingTools = false

    private var canSend: Bool {
        !chat.sending && !chat.draft.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            if chat.tools != .init() {
                toolSummary
            }
            if !chat.attachments.isEmpty {
                HStack(spacing: 8) {
                    Label("\(chat.attachments.count) image\(chat.attachments.count == 1 ? "" : "s") attached",
                          systemImage: "photo")
                        .font(.caption.weight(.medium))
                        .foregroundStyle(WorkspaceStyle.accent)
                    Button("Clear", role: .destructive) { chat.attachments.removeAll() }
                        .font(.caption)
                        .buttonStyle(.borderless)
                }
                .padding(.horizontal, WorkspaceStyle.inset)
            }
            composerBar
        }
        .fileImporter(isPresented: $pickingImage, allowedContentTypes: [.jpeg, .png, .webP]) { result in
            guard case .success(let url) = result else { return }
            attachImage(url)
        }
    }

    @ViewBuilder private var composerBar: some View {
        #if os(macOS)
        HStack(alignment: .bottom, spacing: 10) {
            options
                .menuStyle(.borderlessButton)
                .frame(width: 28, height: 28)
                .help("Message options")
            toolsButton
                .frame(width: 28, height: 28)
            editor.padding(.vertical, 6)
            trailingButton
                .frame(minWidth: 28, minHeight: 28)
        }
        .padding(8)
        .background(Color(nsColor: .controlBackgroundColor), in: RoundedRectangle(cornerRadius: 20))
        .overlay {
            RoundedRectangle(cornerRadius: 20)
                .strokeBorder(focused ? WorkspaceStyle.accent.opacity(0.65) : Color(nsColor: .separatorColor))
                .allowsHitTesting(false)
        }
        .frame(maxWidth: WorkspaceStyle.conversationWidth)
        .padding(.horizontal, WorkspaceStyle.inset)
        .padding(.top, 6)
        .padding(.bottom, 18)
        #else
        HStack(alignment: .bottom, spacing: 6) {
            options
            toolsButton
            editor.padding(.vertical, 10)
            trailingButton
        }
        .padding(6)
        .background(.regularMaterial, in: RoundedRectangle(cornerRadius: 26))
        .overlay {
            RoundedRectangle(cornerRadius: 26)
                .strokeBorder(focused ? WorkspaceStyle.accent.opacity(0.48) : Color.primary.opacity(0.1))
                .allowsHitTesting(false)
        }
        .shadow(color: .black.opacity(0.05), radius: 9, y: 3)
        .padding(.horizontal, WorkspaceStyle.inset)
        .padding(.top, 5)
        #endif
    }

    private var options: some View {
        Menu {
            if model.chatPrivacy?[.enabled] != false || chat.access != .automatic {
                Picker("Message privacy", selection: $chat.access) {
                    Label("Automatic", systemImage: "sparkle").tag(ChatAccess.automatic)
                    if model.chatPrivacy?[.enabled] != false || chat.access == .privateMessage {
                        Label("Private", systemImage: "lock").tag(ChatAccess.privateMessage)
                    }
                    if model.chatPrivacy?.hasPrivateDefaults == true || chat.access == .standard {
                        Label("Chat history", systemImage: "tray").tag(ChatAccess.standard)
                    }
                }
                .disabled(chat.sending || chat.replyingPrivately)
            }
            Button("Attach image…", systemImage: "photo") { pickingImage = true }
                .disabled(chat.sending || chat.attachments.count >= 3)
            if model.playing { Button("Stop playback", systemImage: "stop.fill", action: model.stopPlayback) }
        } label: {
            #if os(macOS)
            Label("Message options", systemImage: "plus.circle").labelStyle(.iconOnly)
            #else
            Image(systemName: "plus").frame(width: 38, height: 40)
            #endif
        }
        .menuIndicator(.hidden)
        .fixedSize()
        .accessibilityLabel("Message options")
    }

    private var editor: some View {
        TextField("Message Nex", text: $chat.draft, axis: .vertical)
            .textFieldStyle(.plain)
            .lineLimit(1...4)
            .focused($focused)
            .onSubmit { submit() }
            .onChange(of: chat.replyInsertion) { focused = true }
    }

    private var toolsButton: some View {
        let active = thinking == .on || chat.tools != .init()
        let summary = "Thinking \(thinking.rawValue), web search \(chat.tools.web.rawValue), image generation \(chat.tools.image.rawValue)"
        return Button {
            showingTools.toggle()
        } label: {
            Image(systemName: "slider.horizontal.3")
                .foregroundStyle(active ? WorkspaceStyle.accent : Color.primary.opacity(0.72))
                #if os(iOS)
                .frame(width: 40, height: 44)
                #else
                .frame(width: 28, height: 28)
                #endif
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel("Chat tools")
        .accessibilityValue(summary)
        .help("Chat tools · \(summary)")
        .popover(isPresented: $showingTools) {
            ChatToolsPicker(thinking: $thinking, tools: $chat.tools)
                .presentationCompactAdaptation(.popover)
        }
        .disabled(chat.sending)
    }

    private var toolSummary: some View {
        HStack(spacing: 12) {
            if chat.tools.web != .auto {
                Label(chat.tools.web == .on ? "Search on" : "Search off", systemImage: "globe")
            }
            if chat.tools.image != .auto {
                Label(chat.tools.image == .on ? "Images on" : "Images off", systemImage: "photo")
            }
            Button("Reset") { chat.tools = .init() }
                .buttonStyle(.borderless)
                .disabled(chat.sending)
                .accessibilityLabel("Reset search and image generation to Auto")
        }
        .font(.caption.weight(.medium))
        .foregroundStyle(WorkspaceStyle.accent)
        .padding(.horizontal, WorkspaceStyle.inset)
    }

    @ViewBuilder private var trailingButton: some View {
        if canSend && chat.canRetryDraft {
            Button("Retry", systemImage: "arrow.clockwise") { submit() }
                .buttonStyle(.borderedProminent)
                .keyboardShortcut(.return, modifiers: .command)
                .accessibilityLabel(chat.sendingPrivately ? "Retry privately" : "Retry message")
        } else if canSend {
            Button(chat.sendingPrivately ? "Send privately" : "Send message",
                   systemImage: chat.sendingPrivately ? "lock.fill" : "arrow.up") { submit() }
                .labelStyle(.iconOnly)
                .buttonStyle(.borderedProminent)
                .buttonBorderShape(.circle)
                #if os(iOS)
            .controlSize(.large)
                #else
            .help(chat.sendingPrivately ? "Send privately (⌘Return)" : "Send message (⌘Return)")
                #endif
                .keyboardShortcut(.return, modifiers: .command)
        } else if chat.sending {
            ProgressView().controlSize(.small).frame(width: 32, height: 40)
        } else {
            WorkspaceVoiceButton(model: model, capture: model.capture, inSideChat: chat.chatID != ChatThread.main.id) {
                focused = false
                openMainChat()
            }
        }
    }

    private func submit() {
        guard canSend else { return }
        #if os(iOS)
        focused = false
        #endif
        showingTools = false
        send(thinking)
    }

    private func attachImage(_ url: URL) {
        let accessed = url.startAccessingSecurityScopedResource()
        defer { if accessed { url.stopAccessingSecurityScopedResource() } }
        guard let data = try? Data(contentsOf: url), data.count <= 1_400_000 else { return }
        let ext = url.pathExtension.lowercased()
        let mime = ext == "png" ? "image/png" : (ext == "webp" ? "image/webp" : "image/jpeg")
        let encoded = "data:\(mime);base64,\(data.base64EncodedString())"
        if chat.attachments.count < 3 { chat.attachments.append(encoded) }
    }
}

private struct WorkspaceVoiceButton: View {
    @ObservedObject var model: Controller
    @ObservedObject var capture: Capture
    let inSideChat: Bool
    let willStart: () -> Void

    private var title: LocalizedStringKey {
        if model.liveState != nil { return "End voice conversation" }
        if inSideChat { return "Ask by voice in Main chat" }
        return capture.voice ? "Send voice question" : "Ask by voice"
    }

    var body: some View {
        Button(title, systemImage: model.liveState != nil || capture.voice ? "stop.circle" : "mic") {
            willStart()
            Task { await model.toggleVoice() }
        }
        .labelStyle(.iconOnly)
        #if os(macOS)
        .buttonStyle(.borderless)
        .help(Text(title))
        #else
        .buttonStyle(.plain)
        .frame(width: 44, height: 44)
        .contentShape(Rectangle())
        #endif
        .disabled(model.playing)
    }
}
