import SwiftUI

struct ActivityDetailView: View {
    @ObservedObject var model: Controller
    let activity: RecordedActivity
    let day: DaybookContext
    @Environment(\.dismiss) private var dismiss
    @State private var clips: [RecordedActivity]?
    @State private var error: String?
    @State private var source: MemoryItem?
    @State private var question: DaybookContext?
    @State private var video = false
    @State private var correction = ""
    @State private var category = "other"
    @State private var removing = false
    @State private var saving = false

    var body: some View {
        WorkspaceSheet(title: "Activity details") {
            ScrollView {
                LazyVStack(alignment: .leading, spacing: 18) {
                    HStack(alignment: .top, spacing: 12) {
                        WorkspaceIcon(symbol: activity.symbol, tint: activity.tint)
                        VStack(alignment: .leading, spacing: 4) {
                            Text(activity.title).font(.title2.weight(.semibold))
                            Text("\(activity.timeRange) · \(activity.deviceName)").foregroundStyle(.secondary)
                        }
                    }
                    Button("Ask Nex about this activity", systemImage: "waveform.bubble") {
                        question = day.focused(on: activity.id, detail: activity.title)
                    }
                    .buttonStyle(.borderedProminent)
                    if activity.basis == "Camera" {
                        Button("Review video for this time", systemImage: "video") { video = true }
                    }
                    if let error { WorkspaceIssue(message: error) { await load() } }
                    if let clips {
                        if !clips.isEmpty { editControls(clips) }
                        Text("Observations (\(clips.count))").font(.headline)
                        if clips.isEmpty { Text("This activity has been revised.").foregroundStyle(.secondary) }
                        ForEach(clips) { clip in observation(clip) }
                    } else if error == nil {
                        ProgressView("Opening observations…")
                    }
                }
                .padding(20)
                .frame(maxWidth: .infinity, alignment: .leading)
            }
        }
        .task { await load() }
        .sheet(isPresented: $video) {
            CameraLibrary(model: model, from: WorkspaceDate.instant(activity.started), until: WorkspaceDate.instant(activity.ended))
        }
        .sheet(item: $source) { item in
            SourceSheet(item: item, model: model) { Task { await load() } }
        }
        .sheet(item: $question) { selection in
            DaybookAskSheet(model: model, context: selection)
        }
    }

    private func observation(_ clip: RecordedActivity) -> some View {
        VStack(alignment: .leading, spacing: 7) {
            Divider()
            Text("\(clip.timeRange) · \(clip.basis) · \(clip.confidence)")
                .font(.caption.weight(.semibold)).foregroundStyle(.secondary)
            Text(clip.detail).textSelection(.enabled)
            if !clip.sounds.isEmpty {
                Label(clip.sounds.joined(separator: ", "), systemImage: "waveform")
                    .font(.caption).foregroundStyle(.secondary)
            }
            if clip.basis != "Camera", clip.basis != "Screen only" {
                Button("Open recording", systemImage: "waveform.circle") {
                    Task {
                        do { source = try await model.source(clip.id) } catch { self.error = error.localizedDescription }
                    }
                }
                .buttonStyle(.bordered).controlSize(.small)
            }
        }
    }

    private func editControls(_ clips: [RecordedActivity]) -> some View {
        DisclosureGroup("Correct or delete this activity") {
            VStack(alignment: .leading, spacing: 10) {
                Picker("Activity", selection: $category) {
                    Text("Working").tag("work")
                    Text("Studying").tag("study")
                    Text("Eating").tag("eating")
                    Text("Exercising").tag("exercise")
                    Text("Watching TV").tag("tv")
                    Text("Using a phone").tag("phone")
                    Text("Other").tag("other")
                }
                if category == "other" {
                    TextField("Activity name", text: $correction).textFieldStyle(.roundedBorder)
                }
                Text("Changes all observations in this period from this source. Original recordings keep their own retention settings.")
                    .font(.caption).foregroundStyle(.secondary)
                HStack {
                    Button("Save correction") { Task { await change(clips, action: "correct") } }
                        .disabled(category == "other" && correction.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                    Button("Delete", role: .destructive) { removing = true }
                        .confirmationDialog("Delete these observations?", isPresented: $removing) {
                            Button("Delete observations", role: .destructive) {
                                Task { await change(clips, action: "delete") }
                            }
                        }
                }
            }
            .padding(.vertical, 10)
        }
        .disabled(saving)
    }

    private func change(_ clips: [RecordedActivity], action: String) async {
        struct Edit: Encodable {
            let ids: [String]
            let action: String
            let category: String
            let title: String
        }
        saving = true
        defer { saving = false }
        do {
            let body = Edit(ids: clips.map(\.id), action: action, category: category, title: correction)
            let _: [String: Bool] = try await model.connection().send("/v1/workspace/activity-edit", body: body)
            dismiss()
        } catch { self.error = error.localizedDescription }
    }

    private func load() async {
        do {
            clips = try await model.activityObservations(day.focused(on: activity.id))
            error = nil
        } catch {
            if !Task.isCancelled { self.error = error.localizedDescription }
        }
    }
}
