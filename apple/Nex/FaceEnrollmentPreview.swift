import SwiftUI

struct FaceEnrollmentPreview: View {
    let model: Controller
    @ObservedObject var privacy: AppPrivacy
    @ObservedObject var cameras: CameraCoordinator
    @ObservedObject var camera: FaceEnrollmentCamera
    let replacing: Bool
    let saved: (FaceProfile) -> Void

    @Environment(\.dismiss) private var dismiss
    @Environment(\.scenePhase) private var scene
    @State private var sources = [CameraSource]()
    @State private var selection = ""
    @State private var issue: String?
    @State private var saving = false
    @State private var operation: Task<Void, Never>?
    @State private var attempt = 0

    var body: some View {
        Group {
            #if os(macOS)
            content.frame(width: 480)
            #else
            ScrollView { content }.scrollBounceBehavior(.basedOnSize)
            #endif
        }
        .interactiveDismissDisabled(saving)
        .task(id: attempt) { await prepare() }
        .onChange(of: allowed) { _, value in if !value { close() } }
        .onChange(of: scene) { _, value in if value == .background { close() } }
        .onDisappear(perform: stop)
    }

    private var content: some View {
        VStack(spacing: 16) {
            Text(replacing ? "Replace face profile" : "Enroll your face").font(.title2.bold())
            if sources.count > 1 {
                Picker("Camera", selection: Binding(get: { selection }, set: select)) {
                    ForEach(sources) { Text($0.name).tag($0.id) }
                }
                .pickerStyle(.menu)
                .disabled(saving)
            }
            preview
            Text("Center your face in the preview with no one else in view. Saving uses one image for all your devices.")
                .font(.callout).foregroundStyle(.secondary).multilineTextAlignment(.center)
            if let message = issue ?? camera.issue { WorkspaceIssue(message: message) }
            HStack {
                Button("Cancel") { dismiss() }
                    .keyboardShortcut(.cancelAction)
                    .disabled(saving)
                Spacer()
                if !saving && camera.feed == nil && (issue != nil || camera.issue != nil) {
                    Button("Try again") { attempt += 1 }
                } else {
                    Button(saving ? "Saving…" : "Save face profile", action: save)
                        .buttonStyle(.borderedProminent)
                        .disabled(saving || !camera.ready || !allowed)
                }
            }
        }
        .padding(24)
    }

    private var allowed: Bool {
        privacy.connected && privacy.unlocked && !cameras.recording && !cameras.privatePause
    }

    private var preview: some View {
        ZStack {
            Color.black
            if scene == .active, let feed = camera.feed {
                LiveCameraPreview(feed: feed)
            } else if camera.issue != nil || issue != nil {
                Image(systemName: "video.slash").font(.largeTitle).foregroundStyle(.white)
            }
            if !camera.ready && camera.issue == nil && issue == nil {
                ProgressView().tint(.white)
            }
        }
        .frame(minHeight: 120, idealHeight: 300, maxHeight: 340)
        .clipShape(RoundedRectangle(cornerRadius: 14))
    }

    private func prepare() async {
        guard allowed else { close(); return }
        issue = nil
        do {
            let available = try await cameras.enrollmentSources()
            sources = available
            if let selected = available.first(where: { $0.id == selection }) ?? available.first {
                startPreview(selected)
            }
        } catch {
            if !Task.isCancelled { issue = error.localizedDescription }
        }
    }

    private func select(_ id: String) {
        guard allowed, !saving, let source = sources.first(where: { $0.id == id }) else { return }
        startPreview(source)
    }

    private func startPreview(_ source: CameraSource) {
        issue = nil
        selection = source.id
        camera.select(source, observing: cameras.sessions[source.id])
    }

    private func save() {
        guard allowed, !saving else { return }
        do {
            let jpeg = try camera.jpeg()
            // Release a temporary front camera before requesting Face ID.
            camera.stop()
            saving = true
            issue = nil
            operation = Task {
                defer { saving = false }
                do {
                    await cameras.drainCapture()
                    try Task.checkCancellation()
                    guard allowed else { throw CancellationError() }
                    let profile = try await FaceProfile.update(model, jpeg: jpeg)
                    try Task.checkCancellation()
                    saved(profile)
                    dismiss()
                } catch {
                    if !Task.isCancelled { issue = error.localizedDescription }
                }
            }
        } catch { issue = error.localizedDescription }
    }

    private func stop() {
        operation?.cancel()
        camera.stop()
    }

    private func close() {
        stop()
        dismiss()
    }
}
