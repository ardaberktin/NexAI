import SwiftUI

struct CameraControls: View {
    @ObservedObject var model: Controller
    @ObservedObject var cameras: CameraCoordinator
    @State private var library = false
    @State private var choosing = false

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack {
                Label("Cameras", systemImage: cameras.active ? "video.fill" : "video")
                    .font(.headline)
                Spacer()
                if cameras.active {
                    Button("Stop all", role: .destructive, action: cameras.stopAll).buttonStyle(.bordered)
                }
            }
            Text("Observe only sends occasional frames to your Nex server and saves activity descriptions. Record video also saves silent, encrypted clips. Audio has separate controls.")
                .font(.subheadline).foregroundStyle(.secondary)
            if cameras.privatePause {
                Label("Cameras paused for private voice", systemImage: "lock.fill").font(.subheadline)
            } else if !model.workspaceFeatureEnabled(.activities) {
                Text("Enable Activities in Workspace settings before starting a camera.").font(.subheadline)
            } else if choosing || cameras.active {
                if cameras.inventory?.presenceEnabled == true {
                    Text("Your server also checks for your enrolled face about once per second. Remove the face profile in Private Conversations to stop matching.")
                        .font(.caption).foregroundStyle(.secondary)
                }
                ForEach(cameras.local + cameras.remote) { source in
                    Divider()
                    CameraRow(cameras: cameras, previews: cameras.previews, source: source)
                }
                #if os(macOS)
                Toggle("Keep cameras on while locked", isOn: $cameras.continueLocked)
                Text("Applies to cameras started here during this sign-in. Otherwise locking Nex or the Mac stops them.")
                    .font(.caption).foregroundStyle(.secondary)
                #else
                Text("Cameras started here stop when Nex enters the background.")
                    .font(.caption).foregroundStyle(.secondary)
                #endif
                if cameras.local.isEmpty && cameras.remote.isEmpty && cameras.inventory != nil {
                    Text("No cameras available. Connect a camera and refresh.").font(.subheadline)
                }
            }
            CameraQueueStatus(uploads: cameras.uploads)
            if let problem = cameras.problem { WorkspaceIssue(message: problem) }
            HStack {
                if model.workspaceFeatureEnabled(.activities) {
                    Button(choosing || cameras.active ? "Refresh" : "Choose cameras",
                           systemImage: choosing || cameras.active ? "arrow.clockwise" : "video.badge.plus") {
                        choosing = true
                        Task { await cameras.discover() }
                    }
                }
                Button("Video history", systemImage: "film") { library = true }
            }.buttonStyle(.bordered)
        }
        .padding(16)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(.thinMaterial, in: RoundedRectangle(cornerRadius: 14))
        .sheet(isPresented: $library) { CameraLibrary(model: model) }
        .task(id: choosing || cameras.active) {
            guard choosing || cameras.active else { return }
            if cameras.active { choosing = true; await cameras.discover() }
            while !Task.isCancelled {
                do { try await Task.sleep(for: .seconds(cameras.remote.isEmpty ? 30 : 4)) } catch { return }
                await cameras.refresh()
            }
        }
    }
}

private struct CameraQueueStatus: View {
    @ObservedObject var uploads: CameraUploads

    var body: some View {
        if uploads.pending > 0 {
            Text("Encrypted clips waiting to upload: \(uploads.pending)").font(.caption).foregroundStyle(.secondary)
        }
        if uploads.rejected > 0 {
            Text("Clips that could not be uploaded: \(uploads.rejected). They remain encrypted here until the video retention limit.")
                .font(.caption).foregroundStyle(.secondary)
        }
        if let error = uploads.error { WorkspaceIssue(message: error) }
    }
}

private struct CameraRow: View {
    @ObservedObject var cameras: CameraCoordinator
    @ObservedObject var previews: CameraPreviews
    let source: CameraSource
    @State private var saveVideo = false

    private var remote: CameraInventory.Remote? { cameras.inventory?.items.first { $0.source == source.id } }
    private var mode: CameraMode { cameras.sessions[source.id]?.mode ?? remote?.mode ?? .off }
    private var pending: Bool { cameras.starting[source.id] != nil }

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack {
                Label(source.name, systemImage: source.server ? "server.rack" : "web.camera")
                    .font(.subheadline.bold())
                Spacer()
                if mode != .off || pending {
                    Button(pending ? "Cancel" : "Stop", role: .destructive) {
                        cameras.stop(source, remoteOverride: source.server && !pending)
                        saveVideo = false
                    }.buttonStyle(.bordered)
                }
            }
            if mode != .off {
                Label(mode == .record ? "Recording video" : "Observing",
                      systemImage: mode == .record ? "record.circle.fill" : "eye.fill")
                    .font(.caption.weight(.medium))
                    .foregroundStyle(mode == .record ? Color.red : .accentColor)
                if let feed = previews[source] {
                    LiveCameraPreview(feed: feed)
                        .frame(maxWidth: .infinity)
                        .frame(height: 206)
                        .clipShape(RoundedRectangle(cornerRadius: 10))
                } else if source.server, let data = remote?.preview {
                    ServerCameraPreview(jpeg: data)
                }
            } else if pending {
                ProgressView("Starting camera…").controlSize(.small)
            } else {
                HStack {
                    Toggle("Record video", isOn: $saveVideo).toggleStyle(.switch)
                    Spacer()
                    Button(saveVideo ? "Record" : "Observe only") {
                        cameras.start(source, mode: saveVideo ? .record : .observe)
                    }.buttonStyle(.borderedProminent).disabled(cameras.inventory == nil)
                }
            }
        }
        .onChange(of: mode) { _, mode in if mode == .off { saveVideo = false } }
    }
}

private struct ServerCameraPreview: View {
    let jpeg: Data

    private var image: Image? {
        #if os(macOS)
        NSImage(data: jpeg).map { Image(nsImage: $0) }
        #else
        UIImage(data: jpeg).map { Image(uiImage: $0) }
        #endif
    }

    var body: some View {
        image?.resizable().scaledToFit().frame(maxWidth: .infinity, maxHeight: 206)
            .background(.black, in: RoundedRectangle(cornerRadius: 10))
            .clipShape(RoundedRectangle(cornerRadius: 10))
            .privacySensitive().accessibilityLabel("Current camera preview")
    }
}

struct CameraStorageSettings: View {
    let model: Controller
    @ObservedObject var cameras: CameraCoordinator
    @State private var hours = 24
    @State private var quota = 2048
    @State private var error: String?
    @State private var saving = false

    var body: some View {
        Section {
            CameraControls(model: model, cameras: cameras)
            if let storage = cameras.inventory {
                LabeledContent("Vision service", value: storage.status)
                if let latency = cameras.latency {
                    LabeledContent("Last analysis", value: "\(Int(latency.rounded())) ms")
                }
                if let cpu = storage.cpuPercent, let memory = storage.memoryMb {
                    LabeledContent("Archive and inference", value: "\(Int(cpu.rounded()))% CPU · \(Int(memory.rounded())) MB RAM")
                }
                LabeledContent("Video storage", value: "\(Int(storage.usedMb)) of \(storage.quotaMb) MB")
                HStack {
                    Text("Keep video for")
                    Spacer()
                    TextField("Hours", value: $hours, format: .number).frame(width: 80)
                    Text("hours")
                }
                HStack {
                    Text("Video limit")
                    Spacer()
                    TextField("Megabytes", value: $quota, format: .number).frame(width: 80)
                    Text("MB")
                }
                Button("Save video limits") { Task { await save() } }
                    .disabled(saving || !(1...720).contains(hours) || !(64...32768).contains(quota)
                              || (hours == storage.videoHours && quota == storage.quotaMb))
            }
            if let error { WorkspaceIssue(message: error) }
        } header: {
            Text("Camera and private video")
        } footer: {
            Text("Choose 1–720 hours and 64–32,768 MB. Reducing either limit deletes older video. This device also limits its encrypted upload queue to 512 MB.")
        }
        .task {
            await cameras.refresh()
            if let storage = cameras.inventory { hours = storage.videoHours; quota = storage.quotaMb }
        }
    }

    private func save() async {
        saving = true
        defer { saving = false }
        do {
            try await model.connection().saveCameraStorage(hours: hours, megabytes: quota)
            error = nil
            await cameras.refresh()
        } catch { self.error = error.localizedDescription }
    }
}
