import SwiftUI

struct MemoryImport: View {
    let model: Controller
    @ObservedObject var privacy: AppPrivacy
    @Environment(\.dismiss) private var dismiss
    @State private var source = ""
    @State private var changes: [MemoryChange] = []
    @State private var reviewedRevision: String?
    @State private var selected = Set<MemoryChange>()
    @State private var copied = false
    @State private var error: String?
    @State private var progress: String?
    @State private var task: Task<Void, Never>?

    var body: some View {
        NavigationStack {
            Form {
                if changes.isEmpty {
                    exportSection
                    pasteSection
                } else {
                    reviewSection
                }
                if let progress { ProgressView(progress) }
                if let error { Text(error).foregroundStyle(.secondary) }
            }
            .formStyle(.grouped)
            .navigationTitle(changes.isEmpty ? "Import memories" : "Review memories")
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } }
                ToolbarItem(placement: .confirmationAction) {
                    Button(changes.isEmpty ? "Review" : "Save (\(selected.count))") {
                        task = Task { await process() }
                    }
                    .disabled(progress != nil || (changes.isEmpty ?
                        source.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty : selected.isEmpty))
                }
            }
        }
        .onChange(of: privacy.generation) { dismiss() }
        .onDisappear { task?.cancel() }
        #if os(macOS)
        .frame(minWidth: 510, idealWidth: 590, minHeight: 480)
        #endif
    }

    private var exportSection: some View {
        Section("1. Ask your previous assistant") {
            Text("Copy this prompt, paste it into your other AI, then bring its response back here.")
            DisclosureGroup("Preview prompt") { Text(MemoryTransfer.prompt).font(.callout).textSelection(.enabled) }
            Button(copied ? "Prompt copied" : "Copy prompt", systemImage: copied ? "checkmark" : "doc.on.doc") {
                copyChatText(MemoryTransfer.prompt, privately: false)
                copied = true
            }
        }
    }

    private var pasteSection: some View {
        Section {
            TextEditor(text: $source)
                .font(.body).frame(minHeight: 150).disabled(progress != nil)
                .privacySensitive()
                .accessibilityLabel("Response from your previous assistant")
        } header: {
            Text("2. Paste the response")
        } footer: {
            Text("Remove sensitive details first. Nex will compare the response with About you. You’ll review the changes before saving.")
        }
    }

    private var reviewSection: some View {
        Section {
            Button("Edit pasted text") { resetReview() }
            ForEach(changes, id: \.self) { change in
                Toggle(isOn: selection(for: change)) {
                    VStack(alignment: .leading, spacing: 4) {
                        if let previous = change.previous {
                            Text("Replace").font(.caption.bold())
                            Text(verbatim: previous).foregroundStyle(.secondary)
                            Text("With").font(.caption.bold())
                        }
                        Text(verbatim: change.text)
                    }
                    .fixedSize(horizontal: false, vertical: true)
                    .privacySensitive()
                }
            }
        } header: {
            Text("Choose what Nex should remember")
        } footer: {
            Text("New memories are selected. Turn on a replacement to update an existing note. Unselected notes stay as they are.")
        }
        .disabled(progress != nil)
    }

    private func selection(for change: MemoryChange) -> Binding<Bool> {
        Binding(get: { selected.contains(change) }, set: { enabled in
            if enabled {
                if let previous = change.previous {
                    selected = selected.filter { $0.previous != previous }
                }
                selected.insert(change)
            } else {
                selected.remove(change)
            }
        })
    }

    private func resetReview() {
        changes = []
        selected = []
        reviewedRevision = nil
        error = nil
    }

    private func process() async {
        error = nil
        defer { progress = nil }
        do {
            if changes.isEmpty { try await extract() }
            else { try await save() }
        } catch {
            if case NexError.api(409, _) = error { resetReview() }
            if !Task.isCancelled { self.error = error.localizedDescription }
        }
    }

    private func save() async throws {
        progress = "Saving memories…"
        let file = try await model.personalContext().memory
        let kept = changes.filter(selected.contains)
        guard file.revision == reviewedRevision,
              let draft = MemoryTransfer.applying(kept, to: file.markdown) else {
            resetReview()
            error = "About you changed. Review the pasted text again."
            return
        }
        guard draft.utf8.count <= 16_000 else {
            error = "About you has a 16 KB limit. Select fewer items or make room in the file."
            return
        }
        try Task.checkCancellation()
        _ = try await model.saveContext(file, markdown: draft)
        dismiss()
    }

    private func extract() async throws {
        guard source.utf8.count <= 96_000 else {
            error = "Split the response into sections of 96 KB or less."
            return
        }
        progress = "Checking About you…"
        let file = try await model.personalContext().memory
        let connection = try model.connection()
        let sections = MemoryTransfer.chunks(source)
        var candidates = [MemoryChange]()
        for (index, text) in sections.enumerated() {
            progress = "Reading part \(index + 1) of \(sections.count)…"
            try Task.checkCancellation()
            let result: MemorySuggestions = try await connection.send(
                "/v1/workspace/studio/memory", body: ["text": text, "revision": file.revision], timeout: 210)
            candidates.append(contentsOf: result.changes)
        }
        try Task.checkCancellation()
        reviewedRevision = file.revision
        changes = MemoryTransfer.review(candidates, in: file.markdown)
        selected = Set(changes.filter { $0.previous == nil })
        if changes.isEmpty { error = "No new memories found. Check your text and try again." }
    }
}
