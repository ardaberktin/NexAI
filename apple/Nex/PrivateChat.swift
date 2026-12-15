import Foundation

enum ChatAccess: String {
    case automatic
    case privateMessage = "private"
    case standard
    case privateReply

    var requestValue: String? {
        switch self {
        case .automatic: nil
        case .privateReply: Self.privateMessage.rawValue
        default: rawValue
        }
    }

    var requiresPrivateReply: Bool { self == .privateMessage || self == .privateReply }
}

struct PrivateAnswer: Decodable, Identifiable, Equatable {
    struct PageLink: Decodable, Equatable {
        let id: String
        let title: String
        let draft: Bool
    }

    let id: String
    let device: String
    let question: String
    let subject: String
    let speaker: String
    let state: String
    let answer: String?
    let needsLocation: Bool
    let sources: [String]
    let askedAt: String?
    let updatedAt: String?
    var chatId: String? = nil
    var threadID: String { chatId ?? ChatThread.main.id }
    var goalId: String? = nil
    var clockAlert: ClockAlert? = nil
    var hasImage: Bool? = nil
    var imageRequest: Bool? = nil
    var privateMessage: Bool? = nil
    var privacyRule: String? = nil
    var page: PageLink? = nil
    var pdfAttachment: NexArtifact? = nil
    var failureCode: String? = nil

    var isCreatingImage: Bool { state == "working" && imageRequest == true }
    var failure: ReplyFailure? {
        guard state == "failed" else { return nil }
        return failureCode.flatMap(ReplyFailure.init(rawValue:)) ?? .failed
    }

    func showsPrivateBadge(settings: ChatPrivacy?) -> Bool {
        // A protected attachment alone doesn't imply that the sender chose Private Chat.
        guard settings?[.enabled] != false else { return false }
        if let privateMessage { return privateMessage }
        return imageRequest != true && hasImage != true
    }

    var chatMessages: [WorkspaceMessage] {
        // Servers predating Chat timestamps still present these items in the private inbox.
        guard let askedAt else { return [] }
        let questionRow = WorkspaceMessage(id: "q-" + id, role: .user, text: question,
                                           date: askedAt, sources: [], privateQuestion: true)
        let complete = state == "ready"
        let answerRow = WorkspaceMessage(id: "a-" + id, role: .assistant, text: complete ? answer ?? "" : "",
                                        date: complete ? max(askedAt, updatedAt ?? askedAt) : askedAt,
                                        sources: complete ? sources : [], goalId: goalId,
                                        pdfAttachment: pdfAttachment, privateRequest: self)
        return [questionRow, answerRow]
    }
}

extension WorkspaceMessage {
    var exchangeID: String? {
        guard id.hasPrefix("q-") || id.hasPrefix("a-") else { return nil }
        return String(id.dropFirst(2))
    }

    var isPrivate: Bool { privateQuestion || privateRequest != nil || privateNotice }
    var goalUpdateID: String? { role == .update && goalId != nil ? id : nil }
    var failure: ReplyFailure? {
        if let privateRequest { return privateRequest.failure }
        guard role == .user, let failureCode else { return nil }
        return ReplyFailure(rawValue: failureCode) ?? .failed
    }

    var copyableText: String? {
        if !text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty { return text }
        return title ?? pdfAttachment?.title
    }

    var offersReply: Bool {
        role != .user && !privateNotice && copyableText != nil
    }

    var offersReadAloud: Bool { offersReply }

    static func chronological(_ first: Self, _ second: Self) -> Bool {
        (first.date, first.role == .user ? 0 : 1, first.id) < (second.date, second.role == .user ? 0 : 1, second.id)
    }

    static func timeline(_ ordinary: [Self], privateItems: [PrivateAnswer]) -> [Self] {
        guard !privateItems.isEmpty else { return ordinary }
        var rows = Dictionary(uniqueKeysWithValues: ordinary.map { ($0.id, $0) })
        for item in privateItems {
            // The inbox and shared history refresh independently. A retry can finish
            // routing before the provisional, protected failure leaves the inbox.
            if item.failure == .routing, let question = rows["q-" + item.id], !question.isPrivate { continue }
            for message in item.chatMessages { rows[message.id] = message }
        }
        return rows.values.sorted(by: chronological)
    }
}
