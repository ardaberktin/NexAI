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
    @State private var generatingSince: Date?
    @State private var ready = false
    @State private var closing = false
    @State private var discarding = false
    @State private var reference = false
    @State private var review = false
    @State private var conflict = false
    @State private var failedChange: PageChange?

    private var hasChanges: Bool {
        draft != original || prompt != (detail?.pendingPrompt ?? "")
    }

    private var showRetry: Bool {
        pane == .ask && failedChange?.operation == .ask && issue != nil && !conflict
    }

    private var canKeep: Bool {
        !conflict && draft.validationIssue == nil && prompt.utf8.count <= PageChange.promptLimit
    }

    var body: some View {
        NavigationStack {
            VStack(spacing: 12) {
                if ready {
                    PageEditorControls(document: $draft) { reference = true }
                    Divider()
                    #if os(macOS)
                    HSplitView {
                        editing.frame(minWidth: 370, idealWidth: 460).padding(.trailing, 18)
                        preview.frame(minWidth: 370, idealWidth: 580).padding(.leading, 18)
                    }
                    #else
                    editing
                    #endif
                } else if issue == nil {
                    ProgressView("Opening draft…")
                }
                if !showRetry, let warning = issue ?? draft.validationIssue ?? diagnostic {
                    ScrollView {
                        Text(verbatim: warning).font(.callout).foregroundStyle(.red).textSelection(.enabled)
                            .frame(maxWidth: .infinity, alignment: .leading)
                    }
                    .frame(maxHeight: 68)
                }
                if busy && ready && generatingSince == nil { ProgressView() }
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
        .frame(minWidth: 940, idealWidth: 1140, minHeight: 600, idealHeight: 760)
        .controlSize(.large)
        #endif
        .interactiveDismissDisabled(busy || hasChanges)
        .privacySensitive()
        .task {
            guard !ready else { return }
            if let page = target.detail { apply(page) }
            else if target.creating { ready = true }
            else { await load() }
        }
        .confirmationDialog("Keep your changes?", isPresented: $closing, titleVisibility: .visible) {
            Button("Keep draft") { submit(.draft) }.disabled(!canKeep)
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
                if hasChanges { closing = true }
                else { dismiss() }
            }.disabled(busy)
        }
        ToolbarItem(placement: .primaryAction) {
            Menu("Draft options", systemImage: "ellipsis.circle") {
                Button("Keep draft", systemImage: "doc.badge.clock") { submit(.draft) }
                    .disabled(!canKeep)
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
                PageDraftConversation(turns: detail?.conversation ?? [], prompt: $prompt,
                                      generatingSince: generatingSince, failure: showRetry ? issue : nil) {
                    submit(.ask)
                }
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
            Text("Temporary state · Actions disabled").font(.body).foregroundStyle(.secondary)
            if draft.html.isEmpty && draft.javascript.isEmpty {
                WorkspaceEmpty(title: "Your Page preview", symbol: "rectangle.grid.2x2",
                               detail: "Ask Nex to create a draft or write code to preview it here.", detailFont: .title3)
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
        prompt = page.pendingPrompt ?? ""
        diagnostic = nil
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
                                 pendingPrompt: prompt,
                                 diagnostic: action == .ask ? diagnostic : nil, retrying: failedChange)
        let api = PageAccess(model)
        busy = true
        if action == .ask { generatingSince = .now }
        issue = nil
        Task {
            defer {
                busy = false
                generatingSince = nil
            }
            do {
                let result = try await api.change(target.id, command)
                complete(action, result)
            } catch {
                failedChange = command
                if case NexError.api(409, _) = error { conflict = true }
                issue = action == .ask && !conflict ? PageDraftConversation.recovery(for: error) : error.localizedDescription
            }
        }
    }

    private func complete(_ action: PageChange.Operation, _ page: PageDetail) {
        if action == .save {
            dismiss()
            pages.saved(target.id)
            return
        }
        pages.invalidate()
        if action == .ask {
            apply(page)
        } else if !prompt.isEmpty && page.pendingPrompt == nil {
            let description = prompt
            apply(page)
            prompt = description
            issue = "Only the Page files were kept. Update Excalibur to save the description or copy it before closing."
        } else {
            dismiss()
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
