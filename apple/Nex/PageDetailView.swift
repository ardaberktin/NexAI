import SwiftUI

struct PageDetailView: View {
    @Environment(\.scenePhase) private var scene
    @EnvironmentObject private var pages: WorkspacePages
    let model: Controller
    let opening: PageOpening
    private var id: String { opening.id }

    @StateObject private var approval = PageApproval()
    @State private var detail: PageDetail?
    @State private var issue: String?
    @State private var diagnostic: String?
    @State private var busy = false
    @State private var storing = false
    @State private var deleting = false
    @State private var restoring = false
    @State private var retry = 0
    @State private var failedChange: PageChange?

    var body: some View {
        VStack(spacing: 0) {
            if let detail { header(detail) }
            if let issue {
                WorkspaceIssue(message: issue) { retry += 1 }.padding(10)
            }
            if let diagnostic {
                Text(verbatim: diagnostic).font(.caption.monospaced()).foregroundStyle(.red)
                    .lineLimit(3).padding(8)
            }
            if let detail {
                if pages.editor == nil { viewer(detail) } else { Spacer() }
            } else if issue == nil {
                ProgressView("Opening Page…").frame(maxHeight: .infinity)
            } else {
                Button("Back") { pages.close() }
                Spacer()
            }
        }
        .task(id: retry) { await observe() }
        .onChange(of: detail?.summary.revision) { approval.cancel() }
        .onDisappear { approval.cancel() }
        .sheet(item: $approval.pending) { operation in
            if let page = detail?.summary {
                PageActionReview(action: operation, page: page, respond: approval.answer)
            }
        }
    }

    @ViewBuilder private func header(_ page: PageDetail) -> some View {
        HStack(spacing: 12) {
            WorkspaceIcon(symbol: page.summary.icon)
            VStack(alignment: .leading, spacing: 2) {
                Text(verbatim: page.summary.title).font(.headline).lineLimit(1)
                if let refreshed = page.refreshed {
                    Text("Updated \(NexDate.display(refreshed))").font(.caption).foregroundStyle(.secondary)
                }
            }
            Spacer(minLength: 0)
            if busy || page.refreshing || approval.working { ProgressView().controlSize(.small) }
            if page.document.readsData {
                Button("Refresh", systemImage: "arrow.clockwise") { perform(.refresh, page) }
                    .disabled(page.refreshing)
            }
            Button(page.summary.hasDraft ? "Review draft" : "Edit Page",
                   systemImage: page.summary.hasDraft ? "pencil.circle.fill" : "pencil") {
                pages.edit(id, detail: page)
            }
            Menu("Page options", systemImage: "ellipsis.circle") {
                Button("Rename or change icon", systemImage: "textformat") { pages.edit(id, detail: page) }
                Button("Duplicate", systemImage: "plus.square.on.square") { perform(.duplicate, page) }
                Button("Restore previous version", systemImage: "clock.arrow.circlepath") { restoring = true }
                    .disabled(!page.canRestore)
                Divider()
                Button("Delete Page", systemImage: "trash", role: .destructive) { deleting = true }
            }
        }
        .labelStyle(.iconOnly)
        .font(.title3)
        .disabled(busy || approval.working || storing)
        .padding(.horizontal, 16)
        .padding(.vertical, 10)
        .confirmationDialog("Delete this Page and all of its data?", isPresented: $deleting, titleVisibility: .visible) {
            Button("Delete Page", role: .destructive) { perform(.delete, page) }
        }
        .confirmationDialog("Load the previous version as a draft?", isPresented: $restoring, titleVisibility: .visible) {
            Button("Restore draft", role: page.summary.hasDraft ? .destructive : nil) { perform(.restore, page) }
        } message: {
            Text("This replaces any existing draft. The current version stays active until you save.")
        }
        if !page.issues.isEmpty {
            WorkspaceIssue(message: page.issues.joined(separator: "\n")).padding(.horizontal)
        }
        Divider()
    }

    private func viewer(_ page: PageDetail) -> some View {
        let document = page.document
        let revision = page.summary.revision
        let api = PageAccess(model)
        return PageRuntimeView(html: document.html, css: document.css, javascript: document.javascript,
                               dataJSON: page.dataJson, stateJSON: page.stateJson, preview: false) { value in
            try await store(value, revision: revision, api: api)
        } requestAction: { name, input in
            guard isActive(revision), scene == .active else { throw CancellationError() }
            do { return try await approval.request(action: name, input: input, for: page.summary, api: api) }
            catch {
                if isActive(revision), !Task.isCancelled { issue = error.localizedDescription }
                throw error
            }
        } diagnostic: { diagnostic = $0 }
        .id(revision)
    }

    private func isActive(_ revision: Int) -> Bool {
        pages.active == opening && pages.editor == nil && detail?.summary.revision == revision
    }

    private func store(_ value: String, revision: Int, api: PageAccess) async throws {
        guard isActive(revision), let prior = detail, !storing else { throw CancellationError() }
        storing = true
        defer { storing = false }
        do {
            let updated = try await api.saveState(value, for: prior)
            guard isActive(revision), updated >= (detail?.stateRevision ?? 0) else { throw CancellationError() }
            detail?.stateRevision = updated
            detail?.stateJson = value
        } catch {
            if isActive(revision), !Task.isCancelled { issue = error.localizedDescription }
            throw error
        }
    }

    private func perform(_ operation: PageChange.Operation, _ page: PageDetail) {
        guard !busy else { return }
        busy = true
        issue = nil
        let api = PageAccess(model)
        let command = PageChange(operation, summary: page.summary, retrying: failedChange)
        Task {
            defer { busy = false }
            do {
                if operation == .delete {
                    try await api.remove(id, command: command)
                    if pages.active == opening { pages.close() }
                    pages.invalidate()
                    return
                }
                let result = try await api.change(id, command)
                failedChange = nil
                guard pages.active == opening else { return }
                switch operation {
                case .duplicate:
                    pages.open(result.summary.id, draft: result.summary.draftOnly)
                    pages.invalidate()
                case .restore:
                    pages.edit(id, detail: result)
                    pages.invalidate()
                default:
                    if result.canReplace(detail) { detail = result }
                }
            } catch {
                failedChange = command
                issue = error.localizedDescription
            }
        }
    }

    private func observe() async {
        let api = PageAccess(model)
        issue = nil
        do {
            if let result = try await api.detail(id), result.canReplace(detail) {
                detail = result
                if !result.refreshing, result.document.readsData { perform(.refresh, result) }
            }
            while !Task.isCancelled {
                try await Task.sleep(for: .seconds(detail?.refreshing == true ? 1 : 5))
                guard scene == .active, !storing, !busy else { continue }
                if let result = try await api.detail(id, version: detail?.summary.version), result.canReplace(detail) {
                    detail = result
                }
            }
        } catch {
            guard !Task.isCancelled else { return }
            if case NexError.api(404, _) = error { detail = nil }
            issue = error.localizedDescription
        }
    }
}
