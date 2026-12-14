import SwiftUI

@MainActor
final class PageApproval: ObservableObject {
    @Published var pending: PageAction?
    @Published private(set) var working = false
    private var response: CheckedContinuation<Bool, Never>?
    private var generation = UUID()
    private var retry: (action: String, input: String, id: String)?

    func cancel() {
        generation = UUID()
        retry = nil
        answer(false)
    }

    func answer(_ authorized: Bool) {
        pending = nil
        let current = response
        response = nil
        current?.resume(returning: authorized)
    }

    func request(action: String, input: String, for page: PageSummary, api: PageAccess) async throws -> String {
        guard !working else { throw NexError.connection("Review the current action first.") }
        let opening = generation
        working = true
        defer { working = false }
        // If a response was lost, ask for the prior receipt before offering another approval.
        let request = retry?.action == action && retry?.input == input ? retry?.id ?? nexID() : nexID()
        retry = (action, input, request)
        var result = try await api.propose(action, input: input, request: request, for: page)
        if result.status == "pending" {
            guard opening == generation else { throw CancellationError() }
            let allow = await withTaskCancellationHandler {
                await withCheckedContinuation { continuation in
                    response = continuation
                    pending = result
                }
            } onCancel: {
                Task { @MainActor [weak self] in
                    if self?.generation == opening { self?.answer(false) }
                }
            }
            try Task.checkCancellation()
            result = try await api.decide(result, approve: allow && opening == generation, for: page)
        }
        guard opening == generation else { throw CancellationError() }
        if result.status != "approved_once" { retry = nil }
        if let receipt = result.receiptJson { return receipt }
        return String(decoding: try PageWire.encode(["status": result.status]), as: UTF8.self)
    }
}

struct PageActionReview: View {
    let action: PageAction
    let page: PageSummary
    let respond: (Bool) -> Void

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 16) {
                    Label("Review this request before allowing it to run.", systemImage: "lock.shield")
                        .font(.headline)
                    field("Page", "\(page.title) · Revision \(page.revision)")
                    field("Destination", action.serverName)
                    field("Operation", action.toolName)
                    field("Arguments", action.argumentsJson)
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(20)
            }
            .navigationTitle("Page action")
            #if os(iOS)
            .navigationBarTitleDisplayMode(.inline)
            #endif
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("Deny", role: .destructive) { respond(false) }
                }
                ToolbarItem(placement: .confirmationAction) {
                    Button("Allow once") { respond(true) }
                }
            }
        }
        #if os(macOS)
        .frame(width: 520, height: 400)
        #endif
        .interactiveDismissDisabled()
    }

    private func field(_ label: LocalizedStringKey, _ value: String) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(label).font(.caption.weight(.semibold)).foregroundStyle(.secondary)
            Text(verbatim: value).font(.system(.body, design: .monospaced))
                .fixedSize(horizontal: false, vertical: true).textSelection(.enabled)
        }
    }
}
