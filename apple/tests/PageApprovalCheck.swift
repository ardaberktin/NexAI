import Foundation

/// Stand in for the authenticated transport. Simulate a lost response after a successful write.
@MainActor
final class PageAccess {
    private(set) var deliveries = 0
    private(set) var attempts: [String] = []
    private var final: [String: String] = [:]

    private func result(_ id: String, _ state: String) -> PageAction {
        PageAction(id: id, serverName: "workspace", toolName: "create_task", argumentsJson: "{}", status: state,
                   receiptJson: state == "executed" ? #"{"status":"ok"}"# : nil)
    }

    func propose(_ action: String, input: String, request: String, for page: PageSummary) async throws -> PageAction {
        attempts.append(request)
        return result(request, final[request] ?? "pending")
    }

    func decide(_ action: PageAction, approve: Bool, for page: PageSummary) async throws -> PageAction {
        final[action.id] = approve ? "executed" : "denied"
        if approve {
            deliveries += 1
            throw URLError(.networkConnectionLost)
        }
        return result(action.id, "denied")
    }
}

@main @MainActor
enum PageApprovalCheck {
    static func waitForReview(_ model: PageApproval) async throws {
        let deadline = ContinuousClock.now.advanced(by: .seconds(3))
        while model.pending == nil {
            guard ContinuousClock.now < deadline else { throw URLError(.timedOut) }
            await Task.yield()
        }
    }

    static func main() async throws {
        let decoder = JSONDecoder()
        let legacy = try decoder.decode(WorkspaceFeatures.self, from: Data(#"{"goals":true}"#.utf8))
        let current = try decoder.decode(WorkspaceFeatures.self, from: Data(#"{"pages":true}"#.utf8))
        let disabled = try decoder.decode(WorkspaceFeatures.self, from: Data(#"{"pages":false}"#.utf8))
        precondition(!legacy.supportsPages && !legacy[.pages] && legacy[.daybook])
        precondition(current.supportsPages && current[.pages] && current[.daybook])
        precondition(disabled.supportsPages && !disabled[.pages])

        let page = PageSummary(id: "1", title: "Tasks", icon: "star", revision: 3, draftRevision: 0,
                               updated: "2026-12-11", version: 2)
        let api = PageAccess()
        let model = PageApproval()
        func request() async throws -> String {
            try await model.request(action: "new", input: "{}", for: page, api: api)
        }
        let denied = Task { try await request() }
        try await waitForReview(model)
        model.answer(false)
        let deniedReply = try await denied.value
        precondition(deniedReply.contains("denied") && api.deliveries == 0)

        let lost = Task { try await request() }
        try await waitForReview(model)
        model.answer(true)
        do {
            _ = try await lost.value
            preconditionFailure("Expected the connection to drop.")
        } catch URLError.networkConnectionLost { }
        let retry = try await request()
        precondition(api.deliveries == 1 && retry.contains("ok"))
        precondition(api.attempts.count == 3 && api.attempts[1] == api.attempts[2])

        let closed = Task { try await request() }
        try await waitForReview(model)
        model.cancel()
        do {
            _ = try await closed.value
            preconditionFailure("Expected a cancelled decision.")
        } catch is CancellationError { }
        precondition(model.pending == nil && api.deliveries == 1)
        print("Page compatibility, approval, lost receipt retry and cancellation passed.")
    }
}
