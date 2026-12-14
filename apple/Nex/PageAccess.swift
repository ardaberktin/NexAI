import Foundation

/// Captures the unlocking session. Old tasks must never send state to a newly selected account.
@MainActor
struct PageAccess {
    private let model: Controller
    private let opening: UUID
    private let root = "/v1/workspace/pages"

    init(_ model: Controller) {
        self.model = model
        opening = model.privacy.generation
    }

    private func ensureAccess() throws {
        let privacy = model.privacy
        guard !Task.isCancelled, opening == privacy.generation, privacy.unlocked, privacy.connected,
              model.workspaceFeatures?[.pages] == true else { throw CancellationError() }
    }

    private func request<Value: Decodable>(_ suffix: String = "", method: String = "GET",
                                            query: [URLQueryItem] = [], body: Data? = nil,
                                            timeout: Double = 12) async throws -> Value {
        try ensureAccess()
        let bytes = try await model.connection().bytes(root + suffix, method: method, query: query,
                                                        body: body, timeout: timeout)
        try ensureAccess()
        return try PageWire.decode(Value.self, from: bytes)
    }

    private func conditional(_ version: Int?) -> [URLQueryItem] {
        if let version { return [URLQueryItem(name: "version", value: String(version))] }
        return []
    }

    func directory(_ search: String, cursor: String? = nil, version: Int? = nil) async throws -> PageListing {
        var query = conditional(version)
        if !search.isEmpty { query.append(.init(name: "q", value: search)) }
        if let cursor { query.append(.init(name: "cursor", value: cursor)) }
        return try await request(query: query)
    }

    func catalog() async throws -> PageCatalog {
        try await request("/catalog")
    }

    func detail(_ id: String, version: Int? = nil) async throws -> PageDetail? {
        let update: PageUpdate = try await request("/" + id, query: conditional(version))
        return update.detail
    }

    func change(_ id: String, _ operation: PageChange) async throws -> PageDetail {
        try await request("/" + id, method: operation.document == nil ? "POST" : "PUT",
                          body: PageWire.encode(operation), timeout: operation.operation == .ask ? 220 : 30)
    }

    func remove(_ id: String, command: PageChange) async throws {
        let _: [String: Bool] = try await request("/" + id, method: "POST", body: PageWire.encode(command))
    }

    func saveState(_ json: String, for detail: PageDetail) async throws -> Int {
        struct Body: Encodable { let revision: Int; let stateRevision: Int; let stateJson: String }
        struct Result: Decodable { let stateRevision: Int }
        let body = Body(revision: detail.summary.revision, stateRevision: detail.stateRevision, stateJson: json)
        let result: Result = try await request("/\(detail.summary.id)/state", method: "PUT", body: PageWire.encode(body))
        return result.stateRevision
    }

    func propose(_ action: String, input: String, request id: String, for page: PageSummary) async throws -> PageAction {
        struct Body: Encodable { let revision: Int; let requestId: String; let actionId: String; let inputJson: String }
        let body = Body(revision: page.revision, requestId: id, actionId: action, inputJson: input)
        return try await request("/\(page.id)/actions", method: "POST", body: PageWire.encode(body), timeout: 120)
    }

    func decide(_ action: PageAction, approve: Bool, for page: PageSummary) async throws -> PageAction {
        struct Body: Encodable { let revision: Int; let decision: String }
        let body = Body(revision: page.revision, decision: approve ? "approve_once" : "deny")
        return try await request("/\(page.id)/actions/\(action.id)", method: "POST", body: PageWire.encode(body),
                                 timeout: 120)
    }
}
