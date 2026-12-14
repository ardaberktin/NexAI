import AVKit
import SwiftUI

private struct VideoRecord: Decodable, Identifiable {
    let id: String
    let name: String
    let observed: String
    let duration: Double
}

struct CameraLibrary: View {
    let model: Controller
    var from: Date?
    var until: Date?
    @Environment(\.scenePhase) private var phase
    @State private var clips = [VideoRecord]()
    @State private var selected: VideoRecord?
    @State private var removal: VideoRecord?
    @State private var loading = false
    @State private var error: String?
    @State private var movie: CameraMovie?
    @State private var more = false

    var body: some View {
        WorkspaceSheet(title: "Private video") {
            VStack(spacing: 8) {
                if let error { WorkspaceIssue(message: error) }
                if let movie {
                    VideoPlayer(player: movie.player).aspectRatio(16 / 9, contentMode: .fit)
                        .frame(maxHeight: 270)
                } else if selected != nil { ProgressView("Opening video…") }
                if loading && clips.isEmpty {
                    ProgressView("Loading clips…")
                } else if clips.isEmpty {
                    ContentUnavailableView("No video in this period", systemImage: "film")
                } else {
                    List {
                        ForEach(clips) { clip in row(clip) }
                        if more {
                            Button("Earlier clips") { Task { await load(earlier: true) } }.disabled(loading)
                        }
                    }
                }
            }
            .privacySensitive()
            .task { await load() }
            .task(id: selected?.id) { if let selected { await play(selected) } }
            .onChange(of: phase) { _, next in if next != .active { clear() } }
            .onReceive(model.privacy.$connected) { if !$0 { clear(); clips = [] } }
            .onDisappear { clear() }
            .confirmationDialog("Delete this video permanently?", isPresented: Binding(
                get: { removal != nil }, set: { if !$0 { removal = nil } }
            ), presenting: removal) { clip in
                Button("Delete video", role: .destructive) { Task { await delete(clip) } }
            }
        }
    }

    private func row(_ clip: VideoRecord) -> some View {
        HStack {
            Button {
                clear()
                selected = clip
            } label: {
                Label {
                    VStack(alignment: .leading) {
                        Text(clip.name)
                        Text("\(NexDate.display(clip.observed)) · \(Int(clip.duration.rounded())) s")
                            .font(.caption).foregroundStyle(.secondary)
                    }
                } icon: {
                    Image(systemName: selected?.id == clip.id ? "play.circle.fill" : "play.circle")
                }
            }
            Spacer()
            Button("Delete", systemImage: "trash", role: .destructive) { removal = clip }.labelStyle(.iconOnly)
        }.buttonStyle(.borderless)
    }

    private func clear() {
        selected = nil
        movie?.stop()
        movie = nil
    }

    private func load(earlier: Bool = false) async {
        let generation = model.privacy.generation
        loading = true
        defer { loading = false }
        var query = [URLQueryItem]()
        if let from { query.append(URLQueryItem(name: "from", value: NexDate.wire(from))) }
        let cursor = clips.last.flatMap { WorkspaceDate.instant($0.observed) }
        if let end = earlier ? cursor : until {
            query.append(URLQueryItem(name: "until", value: NexDate.wire(end)))
        }
        do {
            let reply: ListResponse<VideoRecord> = try await model.connection().get("/v1/vision/segments", query: query)
            guard model.privacy.generation == generation, model.privacy.connected, !Task.isCancelled else { return }
            let known = Set(clips.map(\.id))
            let new = reply.items.filter { !known.contains($0.id) && UUID(uuidString: $0.id) != nil }
            clips += new
            more = reply.items.count == 200 && !new.isEmpty
            error = nil
        } catch { if !Task.isCancelled { self.error = error.localizedDescription } }
    }

    private func play(_ clip: VideoRecord) async {
        let generation = model.privacy.generation
        do {
            let data = try await model.connection().bytes("/v1/vision/segments/" + clip.id, timeout: 40)
            guard model.privacy.generation == generation, selected?.id == clip.id,
                  model.privacy.connected, phase == .active, !Task.isCancelled else { return }
            let movie = try CameraMovie(data: data)
            self.movie = movie
            error = nil
            movie.player.play()
        } catch {
            guard !Task.isCancelled else { return }
            clear()
            self.error = error.localizedDescription
        }
    }

    private func delete(_ clip: VideoRecord) async {
        if selected?.id == clip.id { clear() }
        do {
            let result: CameraResponse = try await model.connection().send("/v1/vision/segments/" + clip.id,
                                                                            body: [String: String]())
            try result.validate()
            clips.removeAll { $0.id == clip.id }
        } catch { self.error = error.localizedDescription }
    }
}
