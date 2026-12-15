import SwiftUI

struct NexRoot: View {
    @ObservedObject var model: Controller

    var body: some View {
        WorkspaceRoot(model: model, privacy: model.privacy)
            .id(model.serverProfile?.workspaceScope)
            .tint(WorkspaceStyle.accent)
    }
}

private struct WorkspaceRoot: View {
    @Environment(\.scenePhase) private var scene
    @ObservedObject var model: Controller
    @ObservedObject var privacy: AppPrivacy
    private var picture: NexPicture { model.picture }
    @StateObject private var pages = WorkspacePages()
    @StateObject private var chats = WorkspaceChats()
    private var chat: WorkspaceChat { chats.active }
    @State private var tab = WorkspaceTab.chat
    @State private var activityDate = Calendar.current.startOfDay(for: .now)
    #if os(macOS)
    @Environment(\.openSettings) private var openMacSettings
    #else
    @State private var tool: WorkspaceTool?
    #endif
    @State private var goalDraft: GoalDraft?
    @State private var selectedGoal: String?
    @State private var pendingPrompt: String?

    private var availableTabs: [WorkspaceTab] {
        WorkspaceTab.allCases.filter { $0 != .pages && $0.isAvailable(in: model.workspaceFeatures) }
    }

    private var pagesAvailable: Bool {
        privacy.unlocked && privacy.connected && model.workspaceFeatures?[.pages] == true
    }

    private var selection: WorkspaceTab {
        if pagesAvailable, pages.selection != nil { return .pages }
        return availableTabs.contains(tab) ? tab : .chat
    }

    private var creatingImage: Bool {
        privacy.unlocked && privacy.connected && privacy.items.contains {
            $0.threadID == chat.chatID && $0.isCreatingImage
        }
    }

    var body: some View {
        windowContent
            .environmentObject(picture)
            .sheet(item: $pages.editor) { target in
                if pagesAvailable {
                    PageEditor(model: model, pages: pages, target: target)
                }
            }
            .onChange(of: pagesAvailable) { _, available in
                if !available { pages.reset() }
            }
            .modifier(AvatarStatus(model: model, chat: chat, creatingImage: creatingImage))
            .task(id: privacy.unlocked && privacy.connected && scene == .active) {
                guard privacy.unlocked, privacy.connected else { picture.clear(); return }
                if scene == .active { await picture.load(model) }
            }
            .modifier(WorkspaceRecordingMonitor(model: model))
            #if os(iOS)
            .safeAreaInset(edge: .top, spacing: 0) {
                privateInbox.background(.regularMaterial, in: RoundedRectangle(cornerRadius: 16))
            }
            #endif
            .environmentObject(pages)
            .sheet(item: $goalDraft) { draft in
                GoalEditor(model: model, draft: draft) { goal in openGoal(goal.id) }
            }
            .onChange(of: availableTabs) { _, tabs in
                if !tabs.contains(tab) { tab = .chat }
                if !tabs.contains(.goals) {
                    goalDraft = nil
                    selectedGoal = nil
                }
            }
            .onReceive(model.voiceChatMessages) { chats.main.receiveVoiceMessage($0) }
            .onReceive(model.$voiceReplyIssue) { issue in
                if let issue, let id = issue.id { chats.main.receiveVoiceFailure(id: id, reason: issue.failure) }
            }
            .onReceive(chat.$directory) { if let snapshot = $0 { chats.apply(snapshot) } }
            .onChange(of: chats.directory, refreshRemovedChats)
            .onChange(of: ObjectIdentifier(chat)) {
                pendingPrompt = nil
                if model.chatSpeechID != nil { model.stopPlayback() }
            }
            .onReceive(privacy.$items) { chats.reconcilePrivate($0) }
            .onChange(of: privacy.generation) {
                pendingPrompt = nil
                pages.reset()
                chats.clearPrivateReplies()
                model.stopPrivateChatSpeech()
            }
            .onReceive(NotificationCenter.default.publisher(for: .nexInboxChanged)) { _ in
                if privacy.connected { Task { await chat.load(model) } }
            }
            .onReceive(NotificationCenter.default.publisher(for: .nexOpenInbox)) { _ in
                chats.select(.main)
                selectTab(.chat)
                if privacy.connected { Task { await chat.load(model) } }
            }
            .task(id: privacy.connected) { await privacy.observeInbox(model) }
            .task(id: scene != .background && privacy.connected ? ObjectIdentifier(chat) : nil) {
                guard scene != .background, privacy.connected else { return }
                let observed = chats.active
                await observed.observe(model)
            }
            .task(id: scene != .background && model.workspaceFeatureEnabled(.goals)) {
                guard scene != .background else { return }
                await syncGoalAlerts()
            }
            #if os(iOS)
            .onAppear {
                if model.accountSignIn.takeSettingsReturn() { tool = .settings(.accounts) }
            }
            #endif
    }

    @ViewBuilder private var windowContent: some View {
        #if os(macOS)
        MacWorkspaceView(model: model, chats: chats, creatingImage: creatingImage,
                         selection: Binding(get: { selection }, set: selectTab), availableTabs: availableTabs) {
            VStack(spacing: 0) {
                privateInbox
                content.frame(maxWidth: .infinity, maxHeight: .infinity)
            }
        }
        #else
        PhoneWorkspaceView(model: model, chats: chats, creatingImage: creatingImage, selection: selection, availableTabs: availableTabs,
                           select: selectTab, tool: $tool) { content }
        #endif
    }

    @ViewBuilder private var privateInbox: some View {
        if selection == .chat {
            PrivateInbox(model: model, privacy: privacy)
        }
    }

    private func refreshRemovedChats(_ previous: ChatDirectory?, _ updated: ChatDirectory?) {
        guard let previous, let updated else { return }
        let retained = Set(updated.sides.map(\.id))
        let cleared = previous.cleared != updated.cleared
        guard cleared || previous.sides.contains(where: { !retained.contains($0.id) }) else { return }
        privacy.inboxFetch += 1
        privacy.items.removeAll { $0.threadID == ChatThread.main.id ? cleared : !retained.contains($0.threadID) }
        Task { try? await privacy.refresh(model) }
    }

    private func syncGoalAlerts() async {
        #if os(macOS)
        await GoalNotifications.removeAll()
        #else
        if model.serverProfile == nil || !model.workspaceFeatureEnabled(.goals) {
            await GoalNotifications.removeAll()
            return
        }
        while !Task.isCancelled {
            await IPhonePush.shared.refresh(using: model)
            if let goals = try? await model.goals(), !Task.isCancelled {
                await GoalNotifications.sync(goals, using: model)
            }
            do { try await Task.sleep(for: .seconds(5)) } catch { return }
        }
        #endif
    }

    @ViewBuilder private var content: some View {
        if model.serverProfile == nil && selection != .chat && selection != .daybook {
            VStack {
                #if os(macOS)
                Spacer()
                #endif
                WorkspaceEmpty(
                    title: "Connect to Excalibur", symbol: "externaldrive.connected.to.line.below",
                    detail: "Sign in to sync and open your workspace.")
                Button("Open Settings", action: openSettings).buttonStyle(.borderedProminent)
                Spacer()
            }
        } else {
            destination
                .alert("Add to your draft?", isPresented: Binding(
                    get: { pendingPrompt != nil }, set: { if !$0 { pendingPrompt = nil } }
                ), presenting: pendingPrompt) { text in
                    Button("Add to draft") { addToDraft(text) }
                    Button("Cancel", role: .cancel) { }
                } message: { _ in
                    Text("“\(chats.selected.title)” has an unsent draft. The prompt will go at the end. You can edit it before sending.")
                }
        }
    }

    @ViewBuilder private var destination: some View {
        switch selection {
        case .chat:
            WorkspaceChatView(model: model, chat: chat, privacy: privacy,
                              openGoal: openGoal, openActivities: openActivities, pair: openSettings,
                              openMainChat: { chats.select(.main) })
                .id(ObjectIdentifier(chat))
        case .pages:
            if let opening = pages.active {
                PageDetailView(model: model, opening: opening).id(opening)
            }
        case .daybook:
            DaybookView(model: model, openSettings: openSettings)
                .id(model.workspaceFeatureEnabled(.activities))
        case .activities:
            ActivitiesView(model: model, date: $activityDate)
        case .feed:
            NewsFeedView(model: model, discuss: compose)
        case .ideas:
            IdeasView(model: model, compose: compose, newGoal: createGoal)
                .id([model.workspaceFeatureEnabled(.feed), model.workspaceFeatureEnabled(.goals)])
        case .goals:
            if let selectedGoal {
                GoalDetailView(model: model, id: selectedGoal) { self.selectedGoal = nil }
                    .id(selectedGoal)
            } else {
                GoalsView(model: model, open: openGoal) { createGoal("") }
            }
        case .files:
            WorkspaceLibrary(model: model)
        #if os(macOS)
        case .memory: PersonalContextView(model: model)
        case .archive: ArchiveView(model: model)
        #endif
        }
    }

    private func selectTab(_ item: WorkspaceTab) {
        guard availableTabs.contains(item) else { return }
        pages.close()
        if item == .goals && tab == .goals { selectedGoal = nil }
        if item == .activities && tab != .activities { activityDate = Calendar.current.startOfDay(for: .now) }
        tab = item
    }

    private func openActivities(_ date: Date) {
        guard availableTabs.contains(.activities) else { return }
        selectTab(.activities)
        activityDate = Calendar.current.startOfDay(for: min(date, .now))
    }

    private func compose(_ text: String) {
        if chat.hasDraft {
            pendingPrompt = text
        } else {
            addToDraft(text)
        }
    }

    private func addToDraft(_ text: String) {
        chat.appendPrompt(text)
        selectTab(.chat)
    }

    private func openGoal(_ identifier: String) {
        guard availableTabs.contains(.goals) else { return }
        selectTab(.goals)
        selectedGoal = identifier
    }

    private func createGoal(_ prompt: String) {
        guard availableTabs.contains(.goals) else { return }
        goalDraft = GoalDraft(prompt: prompt)
    }

    private func openSettings() {
        #if os(macOS)
        openMacSettings()
        #else
        tool = .settings(.excalibur)
        #endif
    }
}
