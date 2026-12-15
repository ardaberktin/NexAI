import SwiftUI

struct RecordingPlayback: View {
    @ObservedObject var model: Controller
    let id: String
    @State private var error: String?

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            if model.recordingID == id {
                if model.playing {
                    TimelineView(.periodic(from: .now, by: 0.25)) { _ in
                        if let progress = model.recordingProgress { player(progress) }
                    }
                } else {
                    ViewThatFits(in: .horizontal) {
                        HStack(spacing: 12) { loading }.fixedSize()
                        VStack(alignment: .leading, spacing: 8) { loading }
                    }
                }
            } else {
                Button("Play recording", systemImage: "play") {
                    error = nil
                    Task {
                        do { try await model.play(id) }
                        catch { self.error = error.localizedDescription }
                    }
                }
                .disabled(model.playing && model.recordingID == nil)
            }
            if let error { Text(error).foregroundStyle(.red) }
        }
        #if os(iOS)
        .buttonStyle(.bordered)
        .controlSize(.large)
        #endif
        .onDisappear {
            if model.recordingID == id { model.stopPlayback() }
        }
    }

    @ViewBuilder private var loading: some View {
        HStack {
            ProgressView().controlSize(.small)
            Text("Loading recording…")
        }
        Button("Cancel", action: model.stopPlayback)
    }

    private func player(_ progress: RecordingProgress) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack {
                Text(progress.playing ? "Playing" : "Paused").font(.headline)
                Spacer()
                Text(progress.time).monospacedDigit()
            }
            ProgressView(value: min(progress.elapsed, progress.duration), total: progress.duration)
                .accessibilityLabel("Recording playback")
            ViewThatFits(in: .horizontal) {
                HStack(spacing: 12) { controls(progress.playing) }.fixedSize()
                VStack(alignment: .leading, spacing: 8) { controls(progress.playing) }
            }
        }
        .frame(maxWidth: 480)
    }

    @ViewBuilder private func controls(_ playing: Bool) -> some View {
        Button(playing ? "Pause" : "Resume", systemImage: playing ? "pause" : "play") {
            do {
                try model.toggleRecordingPause()
                error = nil
            } catch { self.error = error.localizedDescription }
        }
        Button("Stop", systemImage: "stop") {
            error = nil
            model.stopPlayback()
        }
    }
}
