import SwiftUI

struct PageEditor: View {
    @Environment(\.dismiss) private var dismiss
    let model: Controller
    @ObservedObject var pages: WorkspacePages
    let target: PageEditorTarget

    private enum Pane { case ask, code, preview }
    @State private var pane = Pane.ask
    @State private var file = PageSourceFile.html
    @State private var detail: PageDetail?
    @State private var draft = PageDocument(timeZone: NexDate.timeZone)
    @State private var original = PageDocument(timeZone: NexDate.timeZone)
    @State private var prompt = ""
    @State private var diagnostic: String?
    @State private var issue: String?
    @State private var busy = false
    @State private var ready = false
    @State private var closing = false
    @State private var discarding = false
    @State private var reference = false
    @State private var review = false
    @State private var conflict = false
    @State private var failedChange: PageChange?

    var body: some View {
        NavigationStack {
            VStack(spacing: 12) {
                if ready {
                    PageEditorControls(document: $draft) { reference = true }
                    Divider()
                    #if os(macOS)
                    HSplitView {
                        editing.frame(minWidth: 300, idealWidth: 370).padding(.trailing, 12)
                        preview.frame(minWidth: 290, idealWidth: 480).padding(.leading, 12)
                    }
                    #else
                    editing
                    #endif
                } else if issue == nil {
                    ProgressView("Opening draft…")
                }
                if let warning = issue ?? draft.validationIssue ?? diagnostic {
                    ScrollView {
                        Text(verbatim: warning).font(.callout).foregroundStyle(.red).textSelection(.enabled)
                            .frame(maxWidth: .infinity, alignment: .leading)
                    }
                    .frame(maxHeight: 68)
                }
                if busy && pane != .ask { ProgressView() }
                if conflict { Button("Discard local edits and reload") { Task { await load() } } }
            }
            .padding(16)
            .disabled(busy)
            .navigationTitle(detail?.summary.draftOnly == false ? "Edit Page" : "New Page")
            #if os(iOS)
            .navigationBarTitleDisplayMode(.inline)
            #endif
            .toolbar { toolbar }
        }
        #if os(macOS)
        .frame(minWidth: 660, idealWidth: 940, minHeight: 460, idealHeight: 650)
        #endif
        .interactiveDismissDisabled(busy || draft != original || !prompt.isEmpty)
        .privacySensitive()
        .task {
            guard !ready else { return }
            if let page = target.detail { apply(page) }
            else if target.creating { ready = true }
            else { await load() }
        }
        .confirmationDialog("Keep your changes?", isPresented: $closing, titleVisibility: .visible) {
            Button("Keep draft") { submit(.draft) }.disabled(draft.validationIssue != nil || conflict)
            Button("Discard local changes", role: .destructive) { dismiss() }
        }
        .confirmationDialog("Delete the draft?", isPresented: $discarding, titleVisibility: .visible) {
            Button("Delete draft", role: .destructive) { Task { await removeDraft() } }
        }
        .sheet(isPresented: $reference) { PageReference(api: PageAccess(model)) }
        .sheet(isPresented: $review) { PageSaveReview(document: draft) { submit(.save) } }
    }

    @ToolbarContentBuilder private var toolbar: some ToolbarContent {
        ToolbarItem(placement: .cancellationAction) {
            Button("Close") {
                if draft == original && prompt.isEmpty { dismiss() }
                else { closing = true }
            }.disabled(busy)
        }
        ToolbarItem(placement: .primaryAction) {
            Menu("Draft options", systemImage: "ellipsis.circle") {
                Button("Keep draft", systemImage: "doc.badge.clock") { submit(.draft) }
                    .disabled(draft.validationIssue != nil || conflict)
                Button("Page API and tools", systemImage: "book") { reference = true }
                if detail?.summary.hasDraft == true {
                    Button("Delete draft", systemImage: "trash", role: .destructive) { discarding = true }
                }
            }.disabled(busy || !ready)
        }
        ToolbarItem(placement: .confirmationAction) {
            Button("Save") {
                if draft.readsData || draft.requestsActions { review = true }
                else { submit(.save) }
            }
            .disabled(!ready || busy || !draft.canSave || conflict)
        }
    }

    private var editing: some View {
        VStack(spacing: 12) {
            Picker("Editor", selection: $pane) {
                Text("Ask Nex").tag(Pane.ask)
                Text("Code").tag(Pane.code)
                #if os(iOS)
                Text("Preview").tag(Pane.preview)
                #endif
            }
            .labelsHidden().pickerStyle(.segmented)
            switch pane {
            case .ask:
                PageDraftConversation(turns: detail?.conversation ?? [], prompt: $prompt, busy: busy) { submit(.ask) }
            case .code:
                Picker("File", selection: $file) {
                    ForEach(PageSourceFile.allCases) { Text($0.rawValue).tag($0) }
                }.pickerStyle(.segmented).labelsHidden()
                PageCodeEditor(text: $draft[dynamicMember: file.key])
                    .id(file).accessibilityLabel(file.rawValue)
                    .clipShape(RoundedRectangle(cornerRadius: 8))
                    .overlay(RoundedRectangle(cornerRadius: 8).stroke(.quaternary))
            case .preview:
                preview
            }
        }
    }

    private var preview: some View {
        VStack(alignment: .leading, spacing: 10) {
            Label("Live preview", systemImage: "eye").font(.headline)
            Text("Temporary state · Actions disabled").font(.footnote).foregroundStyle(.secondary)
            if draft.html.isEmpty && draft.javascript.isEmpty {
                WorkspaceEmpty(title: "Your Page preview", symbol: "rectangle.grid.2x2",
                               detail: "Ask Nex to create a draft or write code to preview it here.")
                    .frame(maxHeight: .infinity)
            } else {
                PageRuntimeView(html: draft.html, css: draft.css, javascript: draft.javascript,
                                dataJSON: detail?.dataJson ?? "{}", stateJSON: detail?.stateJson ?? "{}",
                                preview: true, saveState: { _ in throw CancellationError() },
                                requestAction: { _, _ in throw CancellationError() }, diagnostic: { diagnostic = $0 })
                    .clipShape(RoundedRectangle(cornerRadius: 12))
            }
        }
    }

    private func apply(_ page: PageDetail) {
        detail = page
        draft = page.draft ?? page.document
        original = draft
        failedChange = nil
        conflict = false
        issue = nil
        ready = true
    }

    private func load() async {
        busy = true
        defer { busy = false }
        do {
            if let page = try await PageAccess(model).detail(target.id) { apply(page) }
        } catch { issue = error.localizedDescription }
    }

    private func submit(_ action: PageChange.Operation) {
        guard ready, !busy else { return }
        var document = draft
        if document.title.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty { document.title = "Untitled" }
        let question = action == .ask ? prompt.trimmingCharacters(in: .whitespacesAndNewlines) : nil
        let command = PageChange(action, summary: detail?.summary, document: document, question: question,
                                 diagnostic: action == .ask ? diagnostic : nil, retrying: failedChange)
        let api = PageAccess(model)
        busy = true
        issue = nil
        Task {
            defer { busy = false }
            do {
                let result = try await api.change(target.id, command)
                if action == .ask {
                    apply(result)
                    prompt = ""
                    pages.invalidate()
                } else if action == .save {
                    dismiss()
                    pages.saved(target.id)
                } else {
                    dismiss()
                    pages.invalidate()
                }
            } catch {
                failedChange = command
                if case NexError.api(409, _) = error { conflict = true }
                issue = error.localizedDescription
            }
        }
    }

    private func removeDraft() async {
        guard let detail, !busy else { return }
        busy = true
        defer { busy = false }
        let command = PageChange(.discard, summary: detail.summary, retrying: failedChange)
        do {
            try await PageAccess(model).remove(target.id, command: command)
            dismiss()
            pages.invalidate()
        } catch {
            failedChange = command
            if case NexError.api(409, _) = error { conflict = true }
            issue = error.localizedDescription
        }
    }
}
