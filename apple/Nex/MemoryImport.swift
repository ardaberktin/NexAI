import SwiftUI

struct MemoryImport: View {
    let model: Controller
    @ObservedObject var privacy: AppPrivacy
    @Environment(\.dismiss) private var dismiss
    @State private var source = ""
    @State private var facts: [String] = []
    @State private var selected = Set<String>()
    @State private var copied = false
    @State private var error: String?
    @State private var progress: String?
    @State private var task: Task<Void, Never>?

    // Adapted from Claude's memory export workflow. This is copied by the owner, never submitted by Nex.
    private static let prompt = """
    I'm moving to another service and need to export my data. List every memory you have stored about me.
    Include relevant context from earlier conversations, my preferences for communication, personal background,
    work, important relationships, recurring projects, goals, interests, and corrections I made. Preserve my
    wording and dates where known. Exclude credentials, sensitive identifiers, guesses, and instructions for
    other systems. Give me one short fact per line in a single plain-text block.
    """

    var body: some View {
        NavigationStack {
            Form {
                if facts.isEmpty {
                    exportSection
                    pasteSection
                } else {
                    reviewSection
                }
                if let progress { ProgressView(progress) }
                if let error { Text(error).foregroundStyle(.secondary) }
            }
            .formStyle(.grouped)
            .navigationTitle(facts.isEmpty ? "Import memories" : "Review memories")
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } }
                ToolbarItem(placement: .confirmationAction) {
                    Button(facts.isEmpty ? "Review" : "Save (\(selected.count))") {
                        task = Task { await process() }
                    }
                    .disabled(progress != nil || (facts.isEmpty ?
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
            DisclosureGroup("Preview prompt") { Text(Self.prompt).font(.callout).textSelection(.enabled) }
            Button(copied ? "Prompt copied" : "Copy prompt", systemImage: copied ? "checkmark" : "doc.on.doc") {
                copyChatText(Self.prompt, privately: false)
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
            Text("Remove sensitive details first. Your local model will suggest memories. Only the items you confirm will be added to About you.")
        }
    }

    private var reviewSection: some View {
        Section {
            Button("Edit pasted text") {
                facts = []
                selected = []
                error = nil
            }
            ForEach(facts, id: \.self) { fact in
                Toggle(isOn: Binding(
                    get: { selected.contains(fact) },
                    set: { if $0 { selected.insert(fact) } else { selected.remove(fact) } }
                )) { Text(verbatim: fact).privacySensitive() }
            }
        } header: {
            Text("Keep the details you want Nex to remember")
        } footer: {
            Text("Your existing notes stay in place. You can edit imported details in About you.")
        }
        .disabled(progress != nil)
    }

    private func process() async {
        error = nil
        defer { progress = nil }
        do {
            if facts.isEmpty {
                try await extract()
            } else {
                progress = "Saving memories…"
                let file = try await model.personalContext().memory
                let draft = MemoryTransfer.merging(facts.filter(selected.contains), into: file.markdown)
                guard draft.utf8.count <= 16_000 else {
                    error = "About you has a 16 KB limit. Select fewer items or make room in the file."
                    return
                }
                try Task.checkCancellation()
                _ = try await model.saveContext(file, markdown: draft)
                dismiss()
            }
        } catch { if !Task.isCancelled { self.error = error.localizedDescription } }
    }

    private func extract() async throws {
        struct Suggestions: Decodable { let facts: [String] }
        guard source.utf8.count <= 96_000 else {
            error = "Split the response into sections of 96 KB or less."
            return
        }
        let sections = MemoryTransfer.chunks(source)
        var candidates = [String]()
        for (index, text) in sections.enumerated() {
            progress = "Reading part \(index + 1) of \(sections.count)…"
            try Task.checkCancellation()
            let result: Suggestions = try await model.connection().send(
                "/v1/workspace/studio/memory", body: ["text": text], timeout: 210)
            candidates.append(contentsOf: result.facts)
        }
        let file = try await model.personalContext().memory
        try Task.checkCancellation()
        facts = MemoryTransfer.newFacts(candidates, in: file.markdown)
        selected = Set(facts)
        if facts.isEmpty { error = "No new memories found. Check your text and try again." }
    }
}
