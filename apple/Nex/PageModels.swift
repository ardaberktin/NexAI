import Foundation

struct PageSummary: Decodable, Identifiable, Equatable {
    let id: String
    let title: String
    let icon: String
    let revision: Int
    let draftRevision: Int
    let updated: String
    let version: Int

    var draftOnly: Bool { revision == 0 }
    var hasDraft: Bool { draftRevision > 0 }

    var removalOptions: [PageRemovalKind] {
        if draftOnly { return [.draft] }
        return hasDraft ? [.draft, .page] : [.page]
    }
}

enum PageRemovalKind: Hashable {
    case draft, page

    var operation: PageChange.Operation { self == .draft ? .discard : .delete }

    func removesEntry(_ page: PageSummary) -> Bool { self == .page || page.draftOnly }
}

struct PageListing: Decodable {
    let version: Int
    let items: [PageSummary]
    let nextCursor: String?
    let unchanged: Bool?
}

struct PageResults {
    private(set) var items: [PageSummary] = []
    private(set) var version: Int?
    private(set) var next: String?

    // A directory change between requests invalidates the old pagination boundary.
    mutating func apply(_ listing: PageListing, after cursor: String?) -> Bool {
        if listing.unchanged == true { return true }
        if let version, listing.version < version { return false }
        if let cursor {
            guard cursor == next, version == listing.version else { return false }
            let known = Set(items.map(\.id))
            items.append(contentsOf: listing.items.filter { !known.contains($0.id) })
        } else {
            items = listing.items
        }
        next = listing.nextCursor
        version = listing.version
        return true
    }
}

struct PageDocument: Codable, Equatable {
    var title = ""
    var icon = "rectangle.grid.2x2"
    var html = ""
    var css = ""
    var javascript = ""
    var bindingsJson = "[]"
    var actionsJson = "[]"
    var frequencyMinutes = 0
    var timeZone: String

    var validationIssue: String? {
        guard title.unicodeScalars.count <= 100 else { return "Use up to 100 characters for the title." }
        guard [html, css, javascript].allSatisfy({ $0.utf8.count <= 128 * 1024 }) else {
            return "Each code file must fit in 128 KiB."
        }
        for (name, json) in [("Sources", bindingsJson), ("Actions", actionsJson)] {
            guard json.utf8.count <= 32 * 1024 else { return "\(name) must fit in 32 KiB." }
            guard let entries = try? JSONSerialization.jsonObject(with: Data(json.utf8)) as? [[String: Any]],
                  entries.count <= 12 else { return "\(name) must be a JSON array of up to 12 objects." }
            var names = Set<String>()
            for entry in entries {
                guard let id = entry["id"] as? String,
                      id.range(of: #"^[a-z][a-z0-9_]{0,39}\z"#, options: .regularExpression) != nil,
                      names.insert(id).inserted else {
                    return "\(name) need unique IDs starting with a lowercase letter. Use up to 40 lowercase letters, numbers and underscores."
                }
                let key = name == "Sources" ? "source" : "tool"
                guard let value = entry[key] as? String, !value.isEmpty else { return "Missing \(key) for \(id)." }
            }
        }
        return nil
    }

    var canSave: Bool {
        !title.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty &&
        !(html + javascript).trimmingCharacters(in: .whitespacesAndNewlines).isEmpty && validationIssue == nil
    }

    var readsData: Bool { hasEntries(bindingsJson) }
    var requestsActions: Bool { hasEntries(actionsJson) }

    private func hasEntries(_ json: String) -> Bool {
        (try? JSONSerialization.jsonObject(with: Data(json.utf8)) as? [Any])?.isEmpty != true
    }
}

struct PageDetail: Decodable {
    struct Turn: Decodable {
        let role: String
        let text: String
    }

    let summary: PageSummary
    let document: PageDocument
    let draft: PageDocument?
    var stateJson: String
    let dataJson: String
    var stateRevision: Int
    let dataRevision: Int
    let refreshed: String?
    let issues: [String]
    let refreshing: Bool
    let canRestore: Bool
    let conversation: [Turn]
    let pendingPrompt: String?

    func canReplace(_ current: PageDetail?) -> Bool {
        guard let current else { return true }
        return summary.id == current.summary.id && summary.version >= current.summary.version &&
            stateRevision >= current.stateRevision && dataRevision >= current.dataRevision
    }
}

struct PageUpdate: Decodable {
    let detail: PageDetail?

    private enum Keys: String, CodingKey { case unchanged }

    init(from decoder: Decoder) throws {
        let result = try decoder.container(keyedBy: Keys.self)
        detail = try result.decodeIfPresent(Bool.self, forKey: .unchanged) == true ? nil : PageDetail(from: decoder)
    }
}

struct PageChange: Encodable {
    enum Operation: String, Encodable { case draft, save, ask, delete, duplicate, discard, restore, refresh }
    static let promptLimit = 8_000

    let operation: Operation
    let revision: Int
    let draftRevision: Int
    let document: PageDocument?
    let question: String?
    let pendingPrompt: String?
    let diagnostic: String?
    let requestId: String

    init(_ operation: Operation, summary: PageSummary?, document: PageDocument? = nil,
         question: String? = nil, pendingPrompt: String? = nil, diagnostic: String? = nil,
         retrying previous: PageChange? = nil) {
        self.operation = operation
        revision = summary?.revision ?? 0
        draftRevision = summary?.draftRevision ?? 0
        self.document = document
        self.question = question
        self.pendingPrompt = operation == .draft ? pendingPrompt : nil
        self.diagnostic = diagnostic
        // Reuse the server receipt only for an identical command in this Page session.
        if let previous, previous.operation == operation, previous.revision == revision,
           previous.draftRevision == draftRevision, previous.document == document,
           previous.question == question, previous.pendingPrompt == self.pendingPrompt, previous.diagnostic == diagnostic {
            requestId = previous.requestId
        } else {
            requestId = UUID().uuidString.lowercased()
        }
    }
}

struct PageCatalog: Decodable {
    struct Entry: Decodable {
        let name: String
        let description: String
        let schemaJson: String?
    }

    let sources: [Entry]
    let actions: [Entry]
}

struct PageAction: Decodable, Identifiable {
    let id: String
    let serverName: String
    let toolName: String
    let argumentsJson: String
    let status: String
    let receiptJson: String?
}

enum PageWire {
    static func encode(_ value: some Encodable) throws -> Data {
        let encoder = JSONEncoder()
        encoder.keyEncodingStrategy = .convertToSnakeCase
        return try encoder.encode(value)
    }

    static func decode<Value: Decodable>(_ type: Value.Type, from data: Data) throws -> Value {
        let decoder = JSONDecoder()
        decoder.keyDecodingStrategy = .convertFromSnakeCase
        return try decoder.decode(type, from: data)
    }
}
