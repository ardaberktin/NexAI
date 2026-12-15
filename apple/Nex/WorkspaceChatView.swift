import NexVoiceCapture
import SwiftUI

struct WorkspaceChatView: View {
    @ObservedObject var model: Controller
    @ObservedObject var chat: WorkspaceChat
    @ObservedObject var privacy: AppPrivacy
    let openGoal: (String) -> Void
    let openActivities: (Date) -> Void
    let pair: () -> Void
    let openMainChat: () -> Void
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @State private var showingActivity = false
    @State private var source: MemoryItem?
    @State private var sourceError: String?
    @State private var pdf: NexArtifact?
    @State private var pendingActions: [PendingAction] = []
    @State private var decidingActionID: String?
    #if os(iOS)
    @State private var selection: ChatTextSelection?
    #endif

    var body: some View {
        let inbox = privacy.unlocked && privacy.connected ? privacy.items : nil
        let messages = chat.timeline(unlockedInbox: inbox)
        VStack(spacing: 0) {
            #if os(macOS)
            if messages.isEmpty && !chat.sending && model.liveState == nil {
                VStack(spacing: 12) {
                    welcome
                    historyIssue
                }
                .padding(WorkspaceStyle.inset)
                .frame(maxWidth: .infinity, maxHeight: .infinity)
            } else {
                thread(messages)
            }
            #else
            thread(messages)
            #endif
            if model.serverProfile != nil {
                if let error = chat.sendIssue(in: messages) ?? sourceError ?? model.chatSpeechError
                    ?? model.liveError ?? voiceIssue(in: messages) {
                    WorkspaceIssue(message: error)
                        .padding(.horizontal, WorkspaceStyle.inset)
                }
                ChatComposer(model: model, chat: chat, openMainChat: openMainChat) { thinking in
                    sourceError = nil
                    Task { await chat.send(model, thinking: thinking, afterGoalUpdate: messages.last?.goalUpdateID) }
                }
            }
        }
        .safeAreaInset(edge: .top, spacing: 0) { chatStatus }
        #if os(iOS)
        .frame(maxWidth: WorkspaceStyle.readable)
        .frame(maxWidth: .infinity)
        #endif
        .sheet(item: $source) { item in SourceSheet(item: item, model: model) }
        .sheet(item: $pdf) { artifact in
            WorkspaceSheet(title: "File") { PDFArtifactDocument(model: model, artifact: artifact) }
                .privacySensitive()
        }
        #if os(iOS)
        .sheet(item: $selection) { ChatSelectionSheet(selection: $0) }
        #endif
        .task(id: privacy.connected) {
            if privacy.connected {
                try? await model.refreshStatus()
                await refreshPendingActions()
            } else {
                pendingActions = []
            }
        }
        .onChange(of: chat.messages.count) {
            if privacy.unlocked && privacy.connected {
                Task { await refreshPendingActions() }
            }
        }
        .onChange(of: privacy.generation) {
            pdf = nil
            #if os(iOS)
            if selection?.isPrivate == true { selection = nil }
            #endif
        }
    }

    private var chatStatus: some View {
        VStack(spacing: 0) {
            #if os(iOS)
            if model.serverProfile != nil && !privacy.connected {
                PrivateInbox(model: model, privacy: privacy)
            }
            #endif
            ChatStudio(model: model, privacy: privacy, sending: chat.sending, showingActivity: $showingActivity)
            if model.workspaceFeatureEnabled(.activities) {
                RecordingChatActivity(model: model, capture: model.capture, open: openActivities)
            }
            if privacy.unlocked && privacy.connected && !pendingActions.isEmpty {
                pendingApprovalsBar
            }
        }
    }

    private func thread(_ messages: [WorkspaceMessage]) -> some View {
        ChatThreadScrollView(firstMessageID: messages.first?.id, latestMessageID: messages.last?.id, isSending: chat.sending,
                             latestRequestState: messages.last?.failure?.rawValue ?? messages.last?.privateRequest?.state,
                             nextBefore: chat.olderError == nil ? chat.nextBefore : nil,
                             loadOlder: { await chat.loadOlder(model) },
                             refresh: { if privacy.connected { await chat.load(model) } }) {
            #if os(iOS)
            if messages.isEmpty && !chat.sending { welcome }
            #endif
            historyIssue
            ForEach(ChatDay.sections(messages)) { day in
                if let date = day.date { DaySeparator(date: date) }
                ForEach(day.messages) { message in
                    row(message).id(message.id)
                        .transition(reduceMotion ? .opacity : .move(edge: .bottom).combined(with: .opacity))
                }
                .animation(reduceMotion ? nil : .smooth(duration: 0.24), value: day.messages.last?.id)
            }
            if chat.awaitingReplyRow && !showingActivity {
                ReplyProgress().frame(maxWidth: .infinity, alignment: .leading)
            }
            if let voice = model.liveState {
                Label(voice.label, systemImage: "waveform")
                    .font(.subheadline).foregroundStyle(WorkspaceStyle.accent)
            }
        } pagingStatus: { olderHistoryStatus }
    }

    @ViewBuilder private var olderHistoryStatus: some View {
        if chat.loadingOlder {
            ProgressView("Loading older messages…")
                .controlSize(.small)
                .padding(10)
                .background(.regularMaterial, in: Capsule())
                .allowsHitTesting(false)
        } else if chat.olderError != nil {
            Button("Retry loading older messages", systemImage: "arrow.clockwise") {
                Task { await chat.loadOlder(model) }
            }
            .buttonStyle(.borderedProminent)
        }
    }

    @ViewBuilder private var welcome: some View {
        if model.serverProfile == nil {
            VStack(spacing: 6) {
                WorkspaceEmpty(
                    title: "Your conversations", symbol: "waveform",
                    detail: "Connect to Excalibur to talk with Nex and see updates from your goals.")
                Button("Connect Nex", action: pair).buttonStyle(.borderedProminent)
            }
            #if os(iOS)
            .padding(.top, 46)
            #endif
        } else if chat.isOpeningHistory(connected: privacy.connected) {
            ProgressView("Opening Chat…").frame(maxWidth: .infinity).padding(.vertical, 44)
        } else if privacy.connected && chat.historyError == nil {
            VStack(spacing: 14) {
                NexPortrait(size: 76)
                    .shadow(color: WorkspaceStyle.accent.opacity(0.18), radius: 16, y: 6)
                Text("What’s on your mind?").font(.system(.title2, design: .rounded, weight: .semibold))
                Text("Ask about your day, research a topic or describe an image to create.")
                    .multilineTextAlignment(.center).foregroundStyle(.secondary).frame(maxWidth: 320)
            }
            .frame(maxWidth: .infinity).padding(.vertical, 32)
        }
    }

    @ViewBuilder private var historyIssue: some View {
        if privacy.connected, let error = chat.historyError {
            WorkspaceIssue(message: error, retry: { await chat.load(model) })
        }
    }

    private func openSource(_ id: String) async {
        let opening = privacy.generation
        do {
            let item = try await model.source(id)
            if opening == privacy.generation, privacy.unlocked { source = item }
        } catch {
            if opening == privacy.generation, privacy.unlocked { sourceError = error.localizedDescription }
        }
    }

    private func openPDF(_ artifact: NexArtifact) {
        if privacy.unlocked && privacy.connected { pdf = artifact }
    }

    private func row(_ message: WorkspaceMessage) -> some View {
        let read = { model.readChatMessage(message, language: speechLanguage(for: message)) }
        let reply = {
            if !message.isPrivate || (privacy.unlocked && privacy.connected) { chat.insertReply(to: message) }
        }
        #if os(iOS)
        return ChatMessageRow(
            message: message, model: model, openGoal: openGoal, openPDF: openPDF, openSource: openSource,
            readAloud: read, reply: reply
        ) { text in
            if !message.isPrivate || (privacy.unlocked && privacy.connected) {
                selection = ChatTextSelection(id: message.id, text: text, isPrivate: message.isPrivate)
            }
        }
        #else
        return ChatMessageRow(message: message, model: model, openGoal: openGoal, openPDF: openPDF,
                              openSource: openSource, readAloud: read, reply: reply)
        #endif
    }

    private func speechLanguage(for message: WorkspaceMessage) -> String {
        SpokenLanguage.forReadAloud(message.text, replyLanguage: message.language, preference: model.language.rawValue)
    }

    private func voiceIssue(in messages: [WorkspaceMessage]) -> String? {
        guard chat.chatID == ChatThread.main.id else { return nil }
        if let issue = model.voiceReplyIssue, let id = issue.id {
            let resolved = messages.contains {
                $0.exchangeID == id && ($0.role == .assistant || $0.failure != nil)
            }
            if !resolved { return issue.failure.message }
        }
        return model.voiceUnrecognized && model.liveState == nil ? "Nex couldn’t hear that clearly. Try again." : nil
    }

    private var pendingApprovalsBar: some View {
        VStack(alignment: .leading, spacing: 8) {
            ForEach(pendingActions) { action in
                VStack(alignment: .leading, spacing: 6) {
                    HStack {
                        Label("Action approval required", systemImage: "shield.lefthalf.filled")
                            .font(.caption.weight(.semibold))
                            .foregroundStyle(WorkspaceStyle.accent)
                        Spacer()
                        Text(action.serverName).font(.caption).foregroundStyle(.secondary)
                    }
                    Text(action.summary).font(.subheadline.weight(.medium))
                    if !action.reason.isEmpty {
                        Text(action.reason).font(.caption).foregroundStyle(.secondary)
                    }
                    HStack(spacing: 8) {
                        Button("Allow once") { decide(action, "approve_once") }
                            .buttonStyle(.borderedProminent).controlSize(.small)
                        if action.goalId != nil {
                            Button("Allow for goal") { decide(action, "approve_goal") }
                                .buttonStyle(.bordered).controlSize(.small)
                        }
                        Button("Deny", role: .destructive) { decide(action, "deny") }
                            .buttonStyle(.bordered).controlSize(.small)
                    }
                    .disabled(decidingActionID == action.id)
                }
                .padding(10)
                .background(.regularMaterial, in: RoundedRectangle(cornerRadius: 10))
            }
        }
        .padding(.horizontal, WorkspaceStyle.inset)
        .padding(.vertical, 8)
    }

    private func refreshPendingActions() async {
        guard privacy.unlocked && privacy.connected else {
            pendingActions = []
            return
        }
        if let items = try? await model.pendingActions() {
            pendingActions = items
        }
    }

    private func decide(_ action: PendingAction, _ decision: String) {
        guard decidingActionID == nil else { return }
        decidingActionID = action.id
        Task {
            defer { decidingActionID = nil }
            do {
                _ = try await model.decidePendingAction(action.id, decision: decision)
                await refreshPendingActions()
            } catch {
                sourceError = error.localizedDescription
            }
        }
    }
}
