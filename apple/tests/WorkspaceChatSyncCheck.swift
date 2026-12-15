import Foundation

// Stand-in for HTTP calls used by the shared SwiftUI chat model.
@MainActor
final class Controller {
    var snapshot = WorkspaceHistory(items: [], cursor: "empty", watch: true)
    var historyFailure: URLError?
    var pages: [String: WorkspaceHistoryPage] = [:]
    var answer: (String) async throws -> Reply = { _ in throw URLError(.notConnectedToInternet) }
    var requestedAccess = ChatAccess.automatic
    var requestedThinking: ThinkingMode?
    var requestedTools = ChatToolModes()
    var requestedUpdate: String?
    var requestedText = ""
    var requestedAttachments: [String] = []

    var requestedChatID = ""

    func workspaceHistory(chatID: String, cursor: String?, wait: Bool) async throws -> WorkspaceHistory {
        requestedChatID = chatID
        if let historyFailure { throw historyFailure }
        return snapshot
    }

    func olderWorkspaceHistory(chatID: String, before: String) async throws -> WorkspaceHistoryPage {
        requestedChatID = chatID
        guard let page = pages[before] else { throw URLError(.notConnectedToInternet) }
        return page
    }

    func ask(_ question: String, id: String, publishReply: Bool, access: ChatAccess,
             thinking: ThinkingMode, tools: ChatToolModes, afterGoalUpdate: String?,
             attachments: [String] = [], chatID: String) async throws -> Reply {
        requestedChatID = chatID
        requestedThinking = thinking
        requestedTools = tools
        requestedUpdate = afterGoalUpdate
        requestedAccess = access
        requestedText = question
        requestedAttachments = attachments
        return try await answer(id)
    }
}

@main
enum WorkspaceChatSyncCheck {
    static let reply = Reply(text: "Ready.", language: "en", sources: [], engine: "local_model")

    static func pair(_ id: String) -> [WorkspaceMessage] {
        let date = "2026-11-21T12:00:00.000+00:00"
        return [WorkspaceMessage(id: "q-" + id, role: .user, text: "Ready?", date: date, sources: []),
                WorkspaceMessage(id: "a-" + id, role: .assistant, text: reply.text, date: date, sources: [])]
    }

    @MainActor
    static func main() async {
        precondition(WebLookup.sourceIndices(in: "[5] [2][5] [0] [18]", count: 6) == [4, 1, 0, 2, 3, 5])
        precondition(WebLookup.sourceIndices(in: "No markers", count: 3) == [0, 1, 2])
        precondition(WebLookup.sourceIndices(in: "[1]", count: 0).isEmpty)
        let page = "https://stay.example.com/rooms/42?date=2026-12-21"
        precondition(WebLookup.website(page)?.absoluteString == page)
        for unsafe in ["file:///etc", "http://stay.example.com", "https://device.local", "https://127.0.0.1",
                       "https://localhost", "https://id@example.org", "https://example.org:8765"] {
            precondition(WebLookup.website(unsafe) == nil)
        }
        for loseResponse in [false, true] {
            let model = Controller()
            let chat = WorkspaceChat()
            model.answer = { id in
                let rows = pair(id)
                precondition(chat.sending && chat.draft.isEmpty && chat.messages.isEmpty)
                precondition(chat.timeline(unlockedInbox: nil).isEmpty)
                await chat.load(model)
                let preview = chat.timeline(unlockedInbox: [])
                precondition(preview.map(\.id) == [rows[0].id] && preview.first?.text == "Ready?")
                precondition(preview.first?.isPrivate == true)

                model.snapshot = WorkspaceHistory(items: [rows[0]], cursor: "accepted", watch: true)
                await chat.load(model)
                let accepted = chat.timeline(unlockedInbox: [])
                precondition(accepted.map(\.id) == [rows[0].id] && accepted.first?.isPrivate == false)

                model.snapshot = WorkspaceHistory(items: rows, cursor: "complete", watch: true)
                await chat.load(model)
                if loseResponse { throw URLError(.networkConnectionLost) }
                return reply
            }
            chat.draft = "Ready?"
            await chat.send(model)
            precondition(model.requestedAccess == .automatic)
            precondition(model.requestedThinking == .auto)
            precondition(chat.messages.map(\.text) == ["Ready?", "Ready."])
            precondition(chat.messages[0].date == chat.messages[1].date)
            precondition(chat.sendError == nil && chat.draft.isEmpty)
            chat.receiveVoiceMessage(chat.messages[1])
            precondition(chat.messages.count == 2)
        }

        let model = Controller()
        let chat = WorkspaceChat()
        var requestID = ""
        model.answer = { id in
            requestID = id
            throw URLError(.networkConnectionLost)
        }
        chat.draft = "Ready?"
        chat.attachments = ["offline-image"]
        await chat.send(model)
        precondition(chat.attachments == ["offline-image"])
        precondition(chat.sendError != nil && chat.draft == "Ready?")
        precondition(!chat.sending && chat.timeline(unlockedInbox: []).isEmpty)
        chat.draft = "A new draft"
        model.snapshot = WorkspaceHistory(items: pair(requestID), cursor: "recovered", watch: true)
        await chat.load(model)
        precondition(chat.messages.count == 2 && chat.sendError == nil && chat.draft == "A new draft")
        await checkHistoryOpening()
        await checkChatAccess()
        await checkThinkingRetry()
        await checkToolChoices()
        await checkVoiceQuestionSync()
        await checkFailureSync()
        await checkRoutingRetry()
        let privateAnswer = checkPrivateTimeline()
        await checkHistoryPages()
        await checkThreads()
        await checkReplyActions(privateAnswer)
        checkSpeechChunks()
        checkStudio()
        print("Chat sync, message actions, and speech chunk checks passed.")
    }

    @MainActor
    static func checkHistoryOpening() async {
        let model = Controller()
        let chat = WorkspaceChat()
        precondition(!chat.isOpeningHistory(connected: false))
        precondition(chat.isOpeningHistory(connected: true))
        model.historyFailure = URLError(.cannotConnectToHost)
        await chat.load(model)
        precondition(!chat.isOpeningHistory(connected: true) && chat.historyError != nil)

        model.historyFailure = nil
        model.snapshot = WorkspaceHistory(items: pair("reconnected"), cursor: "reconnected", watch: true)
        await chat.load(model)
        precondition(chat.historyError == nil && chat.messages.map(\.id) == ["q-reconnected", "a-reconnected"])
    }

    @MainActor
    static func checkVoiceQuestionSync() async {
        let model = Controller()
        let chat = WorkspaceChat()
        let question = pair("voice")[0]
        chat.receiveVoiceMessage(question)
        await chat.load(model)
        precondition(chat.timeline(unlockedInbox: []).map(\.id) == [question.id])
        precondition(chat.timeline(unlockedInbox: []).first?.isPrivate == true)
        precondition(chat.timeline(unlockedInbox: nil).isEmpty)
        chat.receiveVoiceFailure(id: "other", reason: .failed)
        precondition(chat.messages.count == 1 && chat.messages.first?.failure == nil)
        chat.receiveVoiceFailure(id: "voice", reason: .interrupted)
        precondition(chat.timeline(unlockedInbox: []).first?.failure == .interrupted)
        precondition(chat.timeline(unlockedInbox: nil).isEmpty)

        model.snapshot = WorkspaceHistory(items: [question], cursor: "accepted-voice", watch: true)
        await chat.load(model)
        precondition(chat.timeline(unlockedInbox: []).map(\.id) == [question.id])
        precondition(chat.timeline(unlockedInbox: []).first?.isPrivate == false)
        chat.receiveVoiceMessage(question)
        chat.receiveVoiceMessage(pair("unclassified")[0])
        chat.clearPrivateReply()
        precondition(chat.timeline(unlockedInbox: []).map(\.id) == [question.id])

        let reopened = WorkspaceChat()
        await reopened.load(model)
        precondition(reopened.timeline(unlockedInbox: []).map(\.id) == [question.id])
        precondition(reopened.timeline(unlockedInbox: []).first?.text == question.text)
    }

    @MainActor
    static func checkFailureSync() async {
        let decoder = JSONDecoder()
        decoder.keyDecodingStrategy = .convertFromSnakeCase
        let model = Controller()
        let sender = WorkspaceChat(), peer = WorkspaceChat()
        var firstID = ""
        model.answer = { id in
            firstID = id
            model.snapshot = try decoder.decode(WorkspaceHistory.self, from: Data("""
                {"items":[{"id":"q-\(id)","text":"Ready?","role":"user","date":"2026-12-15T03:51:31Z",
                "sources":[],"failure_code":"web_verification_failed"}],"cursor":"failed","watch":true}
                """.utf8))
            await sender.load(model)
            throw URLError(.timedOut)
        }
        sender.draft = "Ready?"
        await sender.send(model, thinking: .on)
        await peer.load(model)
        for chat in [sender, peer] {
            let rows = chat.timeline(unlockedInbox: [])
            precondition(rows.count == 1 && rows[0].failure == .webVerification)
            precondition(!rows[0].offersReadAloud && rows[0].copyableText == "Ready?")
            precondition(chat.sendIssue(in: rows) == nil)
        }
        precondition(sender.canRetryDraft && !peer.canRetryDraft)
        model.answer = { id in
            precondition(firstID == id && model.requestedThinking == .on)
            precondition(sender.timeline(unlockedInbox: []).first?.failure == nil)
            return reply
        }
        await sender.send(model)
        precondition(sender.messages.count == 2 && sender.messages.first?.failure == nil)
        model.snapshot = WorkspaceHistory(items: pair(firstID), cursor: "completed", watch: true)
        await peer.load(model)
        precondition(peer.messages.count == 2 && peer.messages.first?.failure == nil)
    }

    @MainActor
    static func checkRoutingRetry() async {
        let decoder = JSONDecoder()
        decoder.keyDecodingStrategy = .convertFromSnakeCase
        let model = Controller(), chat = WorkspaceChat(), peer = WorkspaceChat()
        var firstID = ""
        model.answer = { id in firstID = id; throw URLError(.badServerResponse) }
        chat.draft = "Ready?"
        await chat.send(model)
        func failure(_ id: String) -> PrivateAnswer {
            try! decoder.decode(PrivateAnswer.self, from: Data("""
                {"id":"\(id)","device":"mac","question":"Ready?","state":"failed","subject":"s",
                "speaker":"unverified","asked_at":"2026-12-15T03:51:31Z","failure_code":"routing_failed",
                "needs_location":false,"sources":[]}
                """.utf8))
        }
        let failed = failure(firstID)
        for client in [chat, peer] {
            client.reconcilePrivate([failed])
            let rows = client.timeline(unlockedInbox: [failed])
            precondition(rows.allSatisfy(\.isPrivate) && rows.last?.failure == .routing)
            precondition(rows.last?.copyableText == nil && client.timeline(unlockedInbox: nil).isEmpty)
        }
        let locked = WorkspaceChat()
        locked.draft = "Ready?"
        model.answer = { id in
            locked.reconcilePrivate([failure(id)])
            throw URLError(.badServerResponse)
        }
        await locked.send(model)
        precondition(locked.canRetryDraft)
        locked.clearPrivateReply()
        precondition(locked.draft.isEmpty && !locked.canRetryDraft)
        precondition(chat.canRetryDraft)
        chat.tools.web = .off
        precondition(!chat.canRetryDraft)
        chat.tools = .init()
        model.answer = { id in
            precondition(firstID == id && chat.timeline(unlockedInbox: [failed]).count == 1)
            return reply
        }
        await chat.send(model)
        model.snapshot = WorkspaceHistory(items: pair(firstID), cursor: "routed", watch: true)
        await peer.load(model)
        for client in [chat, peer] {
            let rows = client.timeline(unlockedInbox: [failed])
            precondition(rows.map(\.text) == ["Ready?", reply.text] && rows.allSatisfy { !$0.isPrivate })
        }
    }

    @MainActor
    static func checkThinkingRetry() async {
        let model = Controller()
        let chat = WorkspaceChat()
        var attempts: [String] = []
        model.answer = { id in
            attempts.append(id)
            if attempts.count == 1 { throw URLError(.networkConnectionLost) }
            return reply
        }
        chat.draft = "Compare the two schedules."
        await chat.send(model, thinking: .on, afterGoalUpdate: "first")
        await chat.send(model, thinking: .off, afterGoalUpdate: "second")
        precondition(attempts.count == 2 && attempts[0] == attempts[1] && model.requestedThinking == .on)
        precondition(model.requestedUpdate == "first")
        chat.draft = "What's next?"
        await chat.send(model, thinking: .off)
        precondition(attempts.last != attempts.first && model.requestedThinking == .off)
        precondition(model.requestedTools == .init())
    }

    @MainActor
    static func checkToolChoices() async {
        let model = Controller()
        let chat = WorkspaceChat(chatID: "side")
        let choices = ChatToolModes(web: .on, image: .off)
        let encoded = try! JSONEncoder().encode(choices)
        let wire = try! JSONDecoder().decode([String: String].self, from: encoded)
        precondition(wire == ["web": "on", "create_image": "off"])
        chat.tools = choices
        chat.draft = "Blue lighthouse"
        var attempts: [String] = []
        model.answer = { id in
            attempts.append(id)
            if attempts.count < 3 { throw URLError(.timedOut) }
            return reply
        }
        await chat.send(model)
        precondition(chat.tools == choices && chat.draft == "Blue lighthouse")
        await chat.send(model)
        precondition(attempts[0] == attempts[1] && model.requestedTools == choices)
        precondition(model.requestedChatID == "side" && model.requestedText == "Blue lighthouse")
        chat.tools = ChatToolModes(web: .off, image: .on)
        await chat.send(model)
        precondition(attempts[2] != attempts[1] && model.requestedTools.image == .on)
        precondition(chat.tools == ChatToolModes(web: .off) && chat.hasLocalWork)
        chat.draft = "Another"
        chat.tools = ChatToolModes(web: .on, image: .on)
        await chat.send(model)
        precondition(chat.tools == .init() && model.requestedTools == ChatToolModes(web: .on, image: .on))
    }

    @MainActor
    static func checkChatAccess() async {
        let model = Controller()
        let chat = WorkspaceChat()
        let privateReply = Reply(text: "", language: "en", sources: [], engine: "private_request")
        model.answer = { id in
            precondition(chat.awaitingReplyRow)
            precondition(chat.messages.isEmpty)
            let preview = chat.timeline(unlockedInbox: [])
            precondition(preview.map(\.id) == ["q-" + id] && preview.first?.text == "A private draft")
            precondition(preview.first?.isPrivate == true && chat.timeline(unlockedInbox: nil).isEmpty)

            let item = PrivateAnswer(id: id, device: "iphone", question: "A private draft", subject: "fixture",
                                     speaker: "unverified", state: "pending", answer: nil, needsLocation: false,
                                     sources: [], askedAt: "2026-11-21T12:01:00.000+00:00", updatedAt: nil)
            chat.reconcilePrivate([item])
            precondition(!chat.awaitingReplyRow)
            let inbox = chat.timeline(unlockedInbox: [item])
            precondition(inbox.map(\.id) == ["q-" + id, "a-" + id] && inbox[0].date == item.askedAt)
            precondition(chat.timeline(unlockedInbox: []).isEmpty)
            return privateReply
        }
        for access in [ChatAccess.automatic, .privateMessage] {
            chat.access = access
            chat.draft = "A private draft"
            await chat.send(model)
            precondition(model.requestedAccess == access && chat.access == .automatic)
            precondition(chat.messages.isEmpty && chat.draft.isEmpty && chat.sendError == nil)
        }
        chat.access = .standard
        chat.draft = "Keep this in Chat history"
        chat.attachments = ["fixture-image"]
        model.answer = { id in
            precondition(chat.timeline(unlockedInbox: []).map(\.id) == ["q-" + id])
            precondition(model.requestedAttachments == ["fixture-image"] && chat.attachments.isEmpty)
            return reply
        }
        await chat.send(model)
        precondition(model.requestedAccess == .standard && chat.messages.count == 2)
        precondition(chat.timeline(unlockedInbox: []).count == 2 && chat.messages.allSatisfy { !$0.isPrivate })
        precondition(ChatAccess.privateReply.requestValue == ChatAccess.privateMessage.requestValue)

        chat.access = .privateMessage
        chat.draft = "Unsent private draft"
        chat.clearPrivateReply()
        precondition(chat.draft.isEmpty && chat.access == .automatic)
    }

    @MainActor
    static func checkHistoryPages() async {
        let model = Controller()
        let chat = WorkspaceChat()
        func rows(_ range: ClosedRange<Int>) -> [WorkspaceMessage] {
            range.map { number in
                WorkspaceMessage(id: "q-\(number)", role: .user, text: "Message \(number)",
                                 date: String(format: "2026-11-21T12:00:%02d.000+00:00", number), sources: [])
            }
        }

        model.snapshot = WorkspaceHistory(items: rows(4...6), cursor: "v1", watch: true, nextBefore: "4")
        await chat.load(model)
        precondition(chat.messages.map(\.id) == rows(4...6).map(\.id))
        await chat.loadOlder(model)
        precondition(chat.olderError != nil && chat.nextBefore == "4")
        model.pages["4"] = WorkspaceHistoryPage(items: rows(2...3), nextBefore: "2")
        await chat.loadOlder(model)
        precondition(chat.olderError == nil && chat.nextBefore == "2")
        precondition(chat.messages.map(\.id) == rows(2...6).map(\.id))

        model.snapshot = WorkspaceHistory(items: rows(10...12), cursor: "v2", watch: true, nextBefore: "10")
        model.pages["10"] = WorkspaceHistoryPage(items: rows(7...9), nextBefore: "7")
        model.pages["7"] = WorkspaceHistoryPage(items: rows(4...6), nextBefore: "4")
        await chat.load(model)
        precondition(chat.nextBefore == "2" && chat.messages.map(\.id) == rows(2...12).map(\.id))
        model.pages["2"] = WorkspaceHistoryPage(items: rows(1...1), nextBefore: nil)
        await chat.loadOlder(model)
        precondition(chat.nextBefore == nil && chat.messages.map(\.id) == rows(1...12).map(\.id))
        model.snapshot = WorkspaceHistory(items: rows(11...13), cursor: "v3", watch: true, nextBefore: "11")
        await chat.load(model)
        precondition(chat.nextBefore == nil && chat.messages.map(\.id) == rows(1...13).map(\.id))
    }

    @MainActor
    static func checkPrivateTimeline() -> WorkspaceMessage {
        let chat = WorkspaceChat()
        let original = pair("private")
        original.forEach(chat.receiveVoiceMessage)
        let publicRows = pair("public")
        publicRows.forEach(chat.receiveVoiceMessage)

        func item(_ text: String? = nil) -> PrivateAnswer {
            PrivateAnswer(id: "private", device: "iphone", question: "Private question?", subject: "fixture",
                          speaker: "unverified", state: text == nil ? "pending" : "ready", answer: text,
                          needsLocation: false, sources: text == nil ? [] : ["fixture-source"],
                          askedAt: "2026-11-21T12:01:00.000+00:00", updatedAt: "2026-11-21T12:02:00.000+00:00")
        }
        chat.reconcilePrivate([item()])
        let pending = WorkspaceMessage.timeline(chat.messages, privateItems: [item()])
        precondition(pending.map(\.id) == ["q-public", "a-public", "q-private", "a-private"])
        precondition(pending.last?.text == "" && pending.last?.privateRequest?.state == "pending")
        precondition(pending.last?.offersReadAloud == false && pending[1].offersReadAloud)

        var ready = item("Private answer.")
        ready.goalId = "goal-from-chat"
        let decoder = JSONDecoder()
        decoder.keyDecodingStrategy = .convertFromSnakeCase
        let update = try! decoder.decode(WorkspaceMessage.self, from: Data("""
            {"id":"update","role":"update","text":"Saved.","date":"2026-11-21T12:02:00.000+00:00","sources":[],
             "pdf_attachment":{"id":"fixture-pdf","title":"Morning Edition","subtitle":"PDF",
                               "date":"2026-11-21T12:02:00.000+00:00","kind":"pdf","text":"","page_count":1}}
            """.utf8))
        precondition(update.pdfAttachment?.id == "fixture-pdf" && update.pdfAttachment?.pageCount == 1)
        ready.pdfAttachment = update.pdfAttachment
        let history = WorkspaceMessage.timeline(chat.messages, privateItems: [ready])
        precondition(history.map(\.id) == pending.map(\.id))
        precondition(history.last?.text == ready.answer && history.last?.sources == ready.sources)
        precondition(history.last?.goalId == "goal-from-chat")
        precondition(history.last?.pdfAttachment == ready.pdfAttachment)
        precondition(history.dropLast().allSatisfy { $0.pdfAttachment == nil })
        precondition(history.last?.offersReadAloud == true && history.last?.offersReply == true)
        precondition(history[2].isPrivate && history.last?.isPrivate == true)
        precondition(history[2].copyableText == ready.question && history.last?.copyableText == ready.answer)
        // A late device echo must not bring an expired or dismissed exchange back into Chat.
        chat.reconcilePrivate([])
        original.forEach(chat.receiveVoiceMessage)
        precondition(WorkspaceMessage.timeline(chat.messages, privateItems: []).map(\.id) == publicRows.map(\.id))
        let reopened = WorkspaceMessage.timeline([], privateItems: [ready])
        precondition(reopened.map(\.text) == [ready.question, "Private answer."])
        precondition(reopened.last?.pdfAttachment?.pageCount == 1)
        return history[3]
    }

    @MainActor
    static func checkReplyActions(_ privateAnswer: WorkspaceMessage) async {
        let model = Controller()
        let chat = WorkspaceChat()
        let rows = pair("actions")
        precondition(rows[0].copyableText == "Ready?" && !rows[0].offersReply && !rows[0].offersReadAloud)
        precondition(rows[1].copyableText == reply.text && rows[1].offersReply && rows[1].offersReadAloud)
        precondition(rows.allSatisfy { NexDate.display($0.date) != $0.date })

        chat.draft = "Can you explain this?"
        chat.insertReply(to: rows[0])
        precondition(chat.draft == "Can you explain this?" && chat.replyInsertion == 0)
        chat.insertReply(to: rows[1])
        precondition(chat.draft == "Can you explain this?\n\nReady.\n\n" && chat.replyInsertion == 1)
        precondition(model.requestedText.isEmpty && !chat.replyingPrivately)

        chat.draft = "Keep this draft"
        chat.insertReply(to: privateAnswer)
        precondition(chat.replyingPrivately)
        chat.clearPrivateReply()
        precondition(chat.draft == "Keep this draft" && !chat.replyingPrivately)

        chat.draft = ""
        chat.insertReply(to: privateAnswer)
        await chat.send(model)
        precondition(model.requestedAccess == .privateReply && model.requestedText == privateAnswer.text)
        precondition(chat.replyingPrivately && chat.draft == privateAnswer.text)
        precondition(chat.messages.isEmpty && chat.sendError != nil)

        model.answer = { _ in
            precondition(chat.timeline(unlockedInbox: []).first?.text == privateAnswer.text)
            chat.clearPrivateReply()
            precondition(chat.timeline(unlockedInbox: []).isEmpty)
            throw CancellationError()
        }
        await chat.send(model)
        precondition(!chat.replyingPrivately && chat.draft.isEmpty)
        precondition(chat.messages.isEmpty && chat.sendError == nil)
    }

    static func checkMemoryTransfer() {
        let text = String(repeating: "I work on project 🌿.\n", count: 190)
        let chunks = MemoryTransfer.chunks(text)
        precondition(chunks.count > 1 && chunks.allSatisfy { $0.unicodeScalars.count <= 2200 })
        precondition(chunks.allSatisfy { $0.split(separator: "\n").count <= 16 })
        precondition(chunks.joined(separator: "\n") + "\n" == text)
        let long = String(repeating: "🌿", count: 5200)
        precondition(MemoryTransfer.chunks(long).joined() == long)

        let original = "# Memory\n- Tea\n"
        let saved = MemoryTransfer.merging(["Tea", "Coffee", "coffee"], into: original)
        precondition(saved == original + "\n## Imported memories\n- Coffee\n")
        precondition(MemoryTransfer.merging(["Coffee"], into: saved) == saved)

        let response = Data("""
        {"facts":["Coffee","Plays cello.","Skip this."],"updates":[{"previous":"Tea","text":"Green tea"}]}
        """.utf8)
        let decoded = try! JSONDecoder().decode(MemorySuggestions.self, from: response)
        let review = MemoryTransfer.review(decoded.changes + decoded.changes, in: saved)
        precondition(review.count == 3)
        let chosen = review.filter { $0.text != "Skip this." }
        let updated = MemoryTransfer.applying(chosen, to: saved)
        precondition(updated == "# Memory\n- Green tea\n\n## Imported memories\n- Plays cello.\n- Coffee\n")
        precondition(MemoryTransfer.applying([review[0]], to: "- Tea party\n") == nil)
        precondition(MemoryTransfer.applying([review[0]], to: "- Tea\n- Tea\n") == nil)
        precondition(MemoryTransfer.applying([review[0], review[0]], to: original) == nil)
        precondition(MemoryTransfer.applying([], to: saved) == saved)
        let legacy = try! JSONDecoder().decode(MemorySuggestions.self, from: Data(#"{"facts":["Tea"]}"#.utf8))
        precondition(legacy.changes == [MemoryChange(text: "Tea")])
    }

    static func checkChatPrivacy() {
        let decoder = JSONDecoder()
        decoder.keyDecodingStrategy = .convertFromSnakeCase
        func settings(_ values: [String: Bool]) -> ChatPrivacy {
            try! decoder.decode(ChatPrivacy.self, from: JSONEncoder().encode(values))
        }
        let legacy = settings(["enabled": true, "python": true])
        precondition(legacy.hasPrivateDefaults && legacy[.python] && !legacy.supports(.photos))
        precondition(!settings(["enabled": false, "photos": true]).hasPrivateDefaults)
        precondition(!settings(["enabled": true, "future_option": true]).hasPrivateDefaults)
        for setting in ChatPrivacy.Setting.allCases where setting != .enabled {
            let decoded = settings([setting.rawValue: true])
            precondition(decoded.supports(setting) && decoded[setting] && decoded.hasPrivateDefaults)
        }
        let wire = Data("""
            {"id":"rule","device":"mac","question":"Fixture","state":"ready","subject":"s",
             "speaker":"unverified","private_message":true,"privacy_rule":"code",
             "needs_location":false,"sources":[]}
            """.utf8)
        let item = try! decoder.decode(PrivateAnswer.self, from: wire)
        precondition(item.privacyRule == "code" && item.showsPrivateBadge(settings: legacy))
    }

    static func checkStudio() {
        checkChatPrivacy()
        checkMemoryTransfer()

        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = TimeZone(secondsFromGMT: -8 * 3600)!
        let rows = ["2026-12-10T07:59:59Z", "2026-12-10T08:00:00.000Z", "2026-12-11T06:00:00.000Z"]
            .map { WorkspaceMessage(id: $0, role: .user, text: "Fixture", date: $0, sources: []) }
        let days = ChatDay.sections(rows, calendar: calendar)
        precondition(days.map { $0.messages.count } == [1, 2])
        let decoder = JSONDecoder()
        decoder.keyDecodingStrategy = .convertFromSnakeCase
        let data = Data("""
            {"id":"art","device":"mac","question":"Draw a tree","state":"ready","subject":"s",
             "speaker":"unverified","answer":"Fixture","has_image":true,"asked_at":"2026-12-10T08:00:00.000Z",
             "needs_location":false,"sources":[]}
            """.utf8)
        let answer = try? decoder.decode(PrivateAnswer.self, from: data)
        precondition(answer?.chatMessages.last?.privateRequest?.hasImage == true)
        precondition(answer?.chatMessages.first?.privateRequest == nil)
        precondition(answer?.showsPrivateBadge(settings: nil) == false)
        precondition(answer?.chatMessages.last?.isPrivate == true)

        let working = Data("""
            {"id":"art","device":"iphone","question":"A lighthouse","state":"working","subject":"s",
             "speaker":"unverified","image_request":true,"private_message":false,"chat_id":"side",
             "asked_at":"2026-12-10T08:00:00.000Z","needs_location":false,"sources":[]}
            """.utf8)
        var item = try! decoder.decode(PrivateAnswer.self, from: working)
        let disabled = try! decoder.decode(ChatPrivacy.self, from: Data(#"{"enabled":false}"#.utf8))
        precondition(item.threadID == "side" && item.isCreatingImage && item.hasImage == nil)
        precondition(!item.showsPrivateBadge(settings: disabled) && !item.showsPrivateBadge(settings: nil))
        precondition(item.chatMessages.allSatisfy(\.isPrivate) && item.chatMessages.last?.copyableText == nil)
        item.privateMessage = true
        precondition(item.showsPrivateBadge(settings: nil))
        precondition(!item.showsPrivateBadge(settings: disabled))
        item.imageRequest = nil
        item.privateMessage = nil
        precondition(!item.isCreatingImage && !item.showsPrivateBadge(settings: disabled))
        precondition(item.showsPrivateBadge(settings: nil))
    }

    @MainActor
    static func checkThreads() async {
        let chats = WorkspaceChats()
        let model = Controller()
        let side = ChatThread(id: "side", title: "Sketches")
        let created = ChatDirectory(revision: 1, cleared: 0, sides: [side])
        chats.apply(created)
        chats.main.draft = "Main draft"
        chats.select(side)
        let chat = chats.active
        precondition(chat.draft.isEmpty && chats.selected == side)
        model.snapshot = WorkspaceHistory(items: [], cursor: "side", watch: true, directory: created, nextBefore: "older")
        model.pages["older"] = WorkspaceHistoryPage(items: pair("older"), nextBefore: nil)
        await chat.load(model)
        precondition(model.requestedChatID == side.id && chat.directory == created)
        await chat.loadOlder(model)
        precondition(model.requestedChatID == side.id && chat.messages.count == 2)
        var item = PrivateAnswer(id: "private", device: "iphone", question: "Private", subject: "fixture",
                                 speaker: "unverified", state: "ready", answer: "Answer", needsLocation: false,
                                 sources: [], askedAt: NexDate.wire(), updatedAt: nil)
        let legacy = item
        item.chatId = side.id
        chats.reconcilePrivate([item])
        precondition(chat.timeline(unlockedInbox: [item]).count == 4 && chat.timeline(unlockedInbox: nil).count == 2)
        precondition(chats.main.timeline(unlockedInbox: [item]).isEmpty)
        precondition(chats.main.timeline(unlockedInbox: [legacy]).count == 2)
        chat.draft = "Side message"
        model.answer = { _ in
            chats.select(.main)
            precondition(chats.active.draft == "Main draft")
            return reply
        }
        await chat.send(model)
        precondition(model.requestedChatID == side.id && chats.active.messages.isEmpty)
        chats.select(side)
        precondition(chats.active === chat && chat.messages.count == 4)
        chat.draft = "Unsent"
        chats.select(.main)
        chats.apply(ChatDirectory(revision: 2, cleared: 1, sides: [side]))
        precondition(chats.active === chats.main && chats.main.draft.isEmpty)
        chats.select(side)
        precondition(chats.active.draft == "Unsent")
        precondition(chats.active.hasDraft)
        chats.active.attachments = ["existing-image"]
        chats.active.appendPrompt("Discuss this source")
        precondition(chats.active.draft == "Unsent\n\nDiscuss this source")
        precondition(chats.active.attachments == ["existing-image"] && chats.main.draft.isEmpty)
        chats.active.draft = ""
        precondition(chats.active.hasDraft)
        chats.active.attachments = []
        precondition(!chats.active.hasDraft)
        chats.active.appendPrompt("Another source")
        precondition(chats.active.draft == "Another source")
        chats.apply(ChatDirectory(revision: 3, cleared: 1, sides: []))
        chats.apply(created)
        precondition(chats.selected.isMain && chats.active === chats.main && chats.directory?.sides == [])
    }

    static func checkSpeechChunks() {
        let sentence = "Nex reads the full reply, including its last sentence. "
        let text = String(repeating: sentence, count: 100) + "End of the reply."
        let chunks = ChatSpeech.chunks(text)
        precondition(chunks.count > 1 && chunks.joined(separator: " ") == text)
        precondition(chunks.allSatisfy { $0.unicodeScalars.count <= ChatSpeech.requestLimit })

        let unicode = String(repeating: "🎙️", count: 1200)
        let split = ChatSpeech.chunks(unicode)
        precondition(split.count > 1 && split.joined() == unicode)
        precondition(split.allSatisfy { $0.unicodeScalars.count <= ChatSpeech.requestLimit })
        precondition(ChatSpeech.chunks(" \n").isEmpty)
    }
}
