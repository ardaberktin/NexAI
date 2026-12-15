import SwiftUI

struct PageEditorControls: View {
    @Binding var document: PageDocument
    let showReference: () -> Void

    private let icons = [
        "rectangle.grid.2x2", "star", "heart", "book", "bookmark", "envelope", "calendar", "clock",
        "pencil.and.list.clipboard", "checkmark.circle", "chart.bar", "chart.pie", "newspaper", "globe",
        "camera", "music.note", "folder", "leaf", "sun.max", "house", "figure.walk", "lightbulb"
    ]

    var body: some View {
        HStack(spacing: 12) {
            Menu {
                Picker("Page icon", selection: $document.icon) {
                    ForEach(choices, id: \.self) { symbol in
                        Label(symbol, systemImage: symbol).tag(symbol)
                    }
                }.pickerStyle(.inline)
            } label: {
                Image(systemName: document.icon).frame(width: 26, height: 30)
            }
            .accessibilityLabel("Choose Page icon")
            .menuStyle(.borderlessButton)
            .fixedSize()
            TextField("Page title", text: $document.title)
                .font(.title2.weight(.semibold))
                .textFieldStyle(.plain)
            Menu {
                Picker("Scheduled refresh", selection: $document.frequencyMinutes) {
                    Text("On open and on demand").tag(0)
                    Text("Every 15 minutes").tag(15)
                    Text("Hourly").tag(60)
                    Text("Daily").tag(1440)
                    Text("Weekly").tag(10080)
                }
                Button("Page API and tools", systemImage: "book", action: showReference)
            } label: {
                Image(systemName: document.frequencyMinutes > 0 ? "clock.arrow.circlepath" : "slider.horizontal.3")
                    .frame(width: 26, height: 30)
            }
            .accessibilityLabel("Refresh schedule and Page reference")
            .menuStyle(.borderlessButton)
            .fixedSize()
        }
    }

    private var choices: [String] {
        icons.contains(document.icon) ? icons : [document.icon] + icons
    }
}

struct PageSaveReview: View {
    @Environment(\.dismiss) private var dismiss
    let document: PageDocument
    let save: () -> Void

    var body: some View {
        NavigationStack {
            Form {
                if document.readsData {
                    Section("Data sources") {
                        Text("Nex reads these sources on open and on demand. This can contact connected services.")
                        if document.frequencyMinutes > 0 {
                            Text("Also refresh every \(document.frequencyMinutes) minutes in \(document.timeZone).")
                        }
                        declaration(document.bindingsJson)
                    }
                }
                if document.requestsActions {
                    Section("Actions") {
                        Text("Nex asks for approval before each action.")
                        declaration(document.actionsJson)
                    }
                }
            }
            .formStyle(.grouped)
            .navigationTitle("Review Page access")
            #if os(iOS)
            .navigationBarTitleDisplayMode(.inline)
            #endif
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("Back") { dismiss() } }
                ToolbarItem(placement: .confirmationAction) {
                    Button("Save Page") {
                        dismiss()
                        save()
                    }
                }
            }
        }
        #if os(macOS)
        .frame(width: 500, height: 440)
        #endif
    }

    private func declaration(_ value: String) -> some View {
        Text(verbatim: value).font(.callout.monospaced()).textSelection(.enabled)
            .fixedSize(horizontal: false, vertical: true)
    }
}

struct PageReference: View {
    let api: PageAccess
    @State private var catalog: PageCatalog?
    @State private var issue: String?

    var body: some View {
        WorkspaceSheet(title: "Page API and tools") {
            Form {
                Section("JavaScript") {
                    Text("Use the HTML tab for body content. Put styles and scripts in their own tabs. The viewer blocks network access.")
                    Text("Read nex.data[id].items, .total, .complete and .sources. Subscribe with nex.onData((data, state) => { … }).")
                    Text("Read nex.state and call await nex.saveState(value) with JSON. Use await nex.requestAction(id, input) from a button click.")
                }
                Section("Sources") {
                    Text(verbatim: #"[{"id":"today","source":"daybook","date":"today","limit":50,"offset":0}]"#)
                        .font(.caption.monospaced())
                    if let catalog { entries(catalog.sources) }
                }
                Section("Actions") {
                    Text(verbatim: #"[{"id":"create","tool":"create_task"}]"#).font(.caption.monospaced())
                    if let catalog { entries(catalog.actions) }
                }
                if let issue { WorkspaceIssue(message: issue) }
                else if catalog == nil { ProgressView() }
            }
            .formStyle(.grouped)
            .textSelection(.enabled)
        }
        .task {
            do { catalog = try await api.catalog() }
            catch { issue = error.localizedDescription }
        }
    }

    private func entries(_ items: [PageCatalog.Entry]) -> some View {
        ForEach(items, id: \.name) { item in
            DisclosureGroup(item.name) {
                Text(verbatim: item.description)
                if let schema = item.schemaJson {
                    Text(verbatim: schema).font(.caption.monospaced())
                }
            }
        }
    }
}
