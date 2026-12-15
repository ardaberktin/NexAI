import SwiftUI

@MainActor
final class WorkspaceChat: ObservableObject {
    let chatID: String
    @Published private(set) var directory: ChatDirectory?

    init(chatID: String = ChatThread.main.id) {
        self.chatID = chatID
    }

    var hasLocalWork: Bool {
        sending || pending != nil || hasDraft || tools != .init()
    }

    var hasDraft: Bool { !draft.isEmpty || !attachments.isEmpty }

    @Published var draft = "" {
        didSet { if draft.isEmpty { privateDraftBackup = nil } }
    }
    @Published var attachments: [String] = []
    @Published var access = ChatAccess.automatic
    @Published var tools = ChatToolModes()
    @Published private(set) var replyInsertion = 0
    @Published private(set) var messages: [WorkspaceMessage] = []
    @Published private(set) var sending = false
    @Published private var loaded = false
    @Published private(set) var historyError: String?
    @Published private(set) var sendError: String?
    @Published private(set) var nextBefore: String?
    @Published private(set) var loadingOlder = false
    @Published private(set) var olderError: String?
    @Published private var sendingMessage: WorkspaceMessage?
    private var archived: [WorkspaceMessage] = []
    private var current: [WorkspaceMessage] = []
    private struct PendingSend {
        let text: String
        let id: String
        let access: ChatAccess
        let attachments: [String]
        let thinking: ThinkingMode
        let tools: ChatToolModes
        let afterGoalUpdate: String?
        var protectedUntilRetry = false
    }
    private var pending: PendingSend?
    private var privateDraftBackup: String?
    private var privateDraftGeneration = UUID()
    private var cursor: String?
    private var oldestArchived: WorkspaceMessage?
    private var newestArchived: WorkspaceMessage?
    private var privateExchangeIDs: Set<String> = []

    var replyingPrivately: Bool { privateDraftBackup != nil }
    var sendingPrivately: Bool { replyingPrivately || access.requiresPrivateReply }
    var awaitingReplyRow: Bool { sending && sendingMessage.map { !isPrivateEcho($0) } == true }
    private var requestAccess: ChatAccess { replyingPrivately ? .privateReply : access }
    var canRetryDraft: Bool {
        guard !sending, let pending else { return false }
        return pending.access == requestAccess && pending.tools == tools && pending.attachments == attachments
            && pending.text == draft.trimmingCharacters(in: .whitespacesAndNewlines)
    }

    func sendIssue(in timeline: [WorkspaceMessage]) -> String? {
        guard let sendError, let pending else { return nil }
        return timeline.contains { $0.exchangeID == pending.id && $0.failure != nil } ? nil : sendError
    }

    func isOpeningHistory(connected: Bool) -> Bool {
        connected && !loaded
    }

    func timeline(unlockedInbox: [PrivateAnswer]?) -> [WorkspaceMessage] {
        guard let unlockedInbox else { return messages.filter { !$0.privateQuestion } }
        var timeline = WorkspaceMessage.timeline(messages, privateItems: unlockedInbox.filter {
            $0.threadID == chatID && !($0.failure == .routing && $0.id == sendingMessage?.exchangeID)
        })
        guard let sendingMessage, !isPrivateEcho(sendingMessage) else { return timeline }
        if let index = timeline.firstIndex(where: { $0.id == sendingMessage.id }) {
            timeline[index].failureCode = nil
            return timeline
        }
        return (timeline + [sendingMessage]).sorted(by: WorkspaceMessage.chronological)
    }

    func insertReply(to message: WorkspaceMessage) {
        guard message.offersReply, let text = message.copyableText else { return }
        if (message.isPrivate || message.goalUpdateID != nil) && !replyingPrivately { privateDraftBackup = draft }
        appendPrompt(text + "\n\n")
        replyInsertion += 1
    }

    func appendPrompt(_ text: String) {
        draft = draft.isEmpty ? text : draft + "\n\n" + text
    }

    func clearPrivateReply() {
        privateDraftGeneration = UUID()
        sendingMessage = nil
        attachments = []
        current.removeAll(where: \.privateQuestion)
        publish()
        if access.requiresPrivateReply { draft = "" }
        else if let backup = privateDraftBackup { draft = backup }
        else if pending?.protectedUntilRetry == true, draft == pending?.text { draft = "" }
        privateDraftBackup = nil
        pending = nil
        sendError = nil
        access = .automatic
        tools = tools.afterSending
    }

    func observe(_ model: Controller) async {
        var wait = false
        var retrySeconds = 1
        while !Task.isCancelled {
            let watching = await refresh(model, wait: wait)
            if historyError != nil {
                do { try await Task.sleep(for: .seconds(retrySeconds)) } catch { return }
                retrySeconds = min(retrySeconds * 2, 8)
            } else {
                retrySeconds = 1
                // An older server answers immediately and ignores the wait parameter.
                if wait && !watching {
                    do { try await Task.sleep(for: .seconds(1)) } catch { return }
                }
            }
            wait = true
        }
    }

    func load(_ model: Controller) async {
        _ = await refresh(model, wait: false)
    }

    func loadOlder(_ model: Controller) async {
        guard let before = nextBefore, !loadingOlder else { return }
        loadingOlder = true
        olderError = nil
        defer { loadingOlder = false }
        do {
            let page = try await model.olderWorkspaceHistory(chatID: chatID, before: before)
            guard !Task.isCancelled, nextBefore == before else { return }
            oldestArchived = page.items.first ?? oldestArchived
            nextBefore = page.nextBefore
            archived.insert(contentsOf: page.items.filter { !isPrivateEcho($0) }, at: 0)
            reconcileRestored(page.items)
        } catch {
            guard !Task.isCancelled, nextBefore == before else { return }
            olderError = error.localizedDescription
        }
    }

    private func refresh(_ model: Controller, wait: Bool) async -> Bool {
        let previous = cursor
        do {
            let snapshot = try await model.workspaceHistory(chatID: chatID, cursor: previous, wait: wait)
            guard !Task.isCancelled, cursor == previous else { return snapshot.watch == true }
            if let updated = snapshot.directory, directory != updated { directory = updated }
            if let items = snapshot.items {
                let page = try await catchUp(items, before: snapshot.nextBefore, using: model)
                guard !Task.isCancelled, cursor == previous else { return snapshot.watch == true }
                restore(page)
            }
            cursor = snapshot.cursor
            if historyError != nil { historyError = nil }
            if !loaded { loaded = true }
            return snapshot.watch == true
        } catch {
            guard !Task.isCancelled, cursor == previous else { return false }
            historyError = error.localizedDescription
            loaded = true
            return false
        }
    }

    private func catchUp(_ items: [WorkspaceMessage], before: String?, using model: Controller) async throws
        -> WorkspaceHistoryPage {
        var page = WorkspaceHistoryPage(items: items, nextBefore: before)
        guard let newestArchived else { return page }
        var pages = [items]
        // A long disconnect can create more messages than fit in the latest page.
        while let next = page.nextBefore, let first = page.items.first,
              WorkspaceMessage.chronological(newestArchived, first) {
            try Task.checkCancellation()
            page = try await model.olderWorkspaceHistory(chatID: chatID, before: next)
            pages.append(page.items)
        }
        return WorkspaceHistoryPage(items: pages.reversed().flatMap { $0 }, nextBefore: page.nextBefore)
    }

    private func restore(_ page: WorkspaceHistoryPage) {
        let first = page.items.first
        if let first, page.nextBefore != nil {
            archived.removeAll { !WorkspaceMessage.chronological($0, first) }
        } else {
            archived.removeAll()
        }
        let includesOlderBoundary = if let first, let oldestArchived {
            !WorkspaceMessage.chronological(oldestArchived, first)
        } else { true }
        if includesOlderBoundary || page.nextBefore == nil {
            oldestArchived = first
            if nextBefore != page.nextBefore { olderError = nil }
            nextBefore = page.nextBefore
        }
        newestArchived = page.items.last
        archived.append(contentsOf: page.items.filter { !isPrivateEcho($0) })
        reconcileRestored(page.items)
    }

    private func reconcileRestored(_ history: [WorkspaceMessage]) {
        let restored = Set(history.map(\.id))
        current.removeAll { restored.contains($0.id) }
        if !sending, let pending, restored.contains("a-" + pending.id) {
            clearRecoveredSend()
        }
        publish()
    }

    func reconcilePrivate(_ items: [PrivateAnswer]) {
        let items = items.filter { $0.askedAt != nil && $0.threadID == chatID }
        guard !items.isEmpty else { return }
        // A routing failure protects the text until an explicit retry can choose storage.
        // It must not permanently suppress a later shared exchange with the same ID.
        let provisional = Set(items.filter { $0.failure == .routing }.map(\.id))
        if let id = pending?.id, provisional.contains(id) { pending?.protectedUntilRetry = true }
        privateExchangeIDs.formUnion(items.filter { $0.failure != .routing }.map(\.id))
        // Private text is rendered directly from the unlocked inbox. Drop device-local echoes
        // so dismissing or expiring the private request also removes it from Chat.
        current.removeAll { isPrivateEcho($0) || ($0.privateQuestion && provisional.contains($0.exchangeID ?? "")) }
        archived.removeAll { isPrivateEcho($0) }
        if !sending, let pending, privateExchangeIDs.contains(pending.id) {
            clearRecoveredSend()
        }
        publish()
    }

    private func isPrivateEcho(_ message: WorkspaceMessage) -> Bool {
        message.exchangeID.map(privateExchangeIDs.contains) ?? false
    }

    private func clearRecoveredSend() {
        if draft == pending?.text && attachments == pending?.attachments && tools == pending?.tools {
            draft = ""
            attachments = []
            access = .automatic
            tools = tools.afterSending
        }
        pending = nil
        sendError = nil
    }

    func send(_ model: Controller, thinking: ThinkingMode = .auto, afterGoalUpdate: String? = nil) async {
        let value = draft.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !sending, !value.isEmpty else { return }
        let backup = privateDraftBackup
        let generation = privateDraftGeneration
        let attached = attachments
        let requestAccess = self.requestAccess
        let retry = canRetryDraft ? pending : nil
        let request = retry ?? PendingSend(text: value, id: nexID(), access: requestAccess, attachments: attached,
                                           thinking: thinking, tools: tools, afterGoalUpdate: afterGoalUpdate)
        let id = request.id
        pending = request
        sendError = nil
        sending = true
        var question = WorkspaceMessage(id: "q-" + id, role: .user, text: value, date: NexDate.wire(), sources: [])
        // Treat the preview as private until the server confirms where the exchange belongs.
        question.privateQuestion = true
        sendingMessage = question
        draft = ""
        attachments = []
        tools = tools.afterSending
        defer {
            sendingMessage = nil
            sending = false
        }
        do {
            let reply = try await model.ask(value, id: id, publishReply: false, access: requestAccess,
                                            thinking: request.thinking, tools: request.tools,
                                            afterGoalUpdate: request.afterGoalUpdate,
                                            attachments: attached, chatID: chatID)
            guard generation == privateDraftGeneration else { return }
            if !requestAccess.requiresPrivateReply && reply.engine != "private_request" {
                question.privateQuestion = false
                add(question)
                add(WorkspaceMessage(id: "a-" + id, role: .assistant, text: reply.text, date: NexDate.wire(),
                                     sources: reply.sources, language: reply.language))
            }
            pending = nil
            if draft.isEmpty { access = .automatic }
        } catch {
            guard generation == privateDraftGeneration else { return }
            if privateExchangeIDs.contains(id) || archived.contains(where: { $0.id == "a-" + id }) {
                pending = nil
                if draft.isEmpty { access = .automatic }
                return
            }
            if draft.isEmpty {
                privateDraftBackup = backup
                draft = value
                tools = request.tools
                if attachments.isEmpty { attachments = attached }
            }
            sendError = error.localizedDescription
        }
    }

    func receiveVoiceMessage(_ message: WorkspaceMessage) {
        var preview = message
        // The server's history or private inbox confirms where a recognized question belongs.
        if preview.role == .user { preview.privateQuestion = true }
        add(preview)
    }

    func receiveVoiceFailure(id: String, reason: ReplyFailure) {
        // Only annotate a preview already received from this device. A failure
        // carries no transcript and cannot authorize a new row in shared history.
        guard let index = current.firstIndex(where: { $0.id == "q-" + id && $0.privateQuestion }) else { return }
        current[index].failureCode = reason.rawValue
        publish()
    }

    private func add(_ message: WorkspaceMessage) {
        guard !isPrivateEcho(message), !archived.contains(where: { $0.id == message.id }) else { return }
        current.removeAll { $0.id == message.id }
        current.append(message)
        if current.count > 100 { current.removeFirst(current.count - 100) }
        publish()
    }

    private func publish() {
        var unique: [String: WorkspaceMessage] = [:]
        archived.forEach { unique[$0.id] = $0 }
        current.forEach { unique[$0.id] = $0 }
        for message in unique.values where message.failureCode != nil {
            if let id = message.exchangeID, unique["a-" + id] != nil { unique[message.id]?.failureCode = nil }
        }
        messages = unique.values.sorted(by: WorkspaceMessage.chronological)
    }
}
