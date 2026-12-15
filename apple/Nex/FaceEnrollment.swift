import CryptoKit
import SwiftUI

struct FaceProfile: Decodable {
    static let path = PrivateVoicePath.base + "face"
    let available: Bool
    let enrolled: Bool

    @MainActor
    static func update(_ model: Controller, jpeg: Data?) async throws -> FaceProfile {
        let api = try model.connection()
        let privacy = model.privacy
        let opening = privacy.generation
        let reason = jpeg == nil ? "Delete your face profile on all devices" : "Save your face profile for Nex"
        let profile: FaceProfile = try await privacy.withBiometrics(reason) { context in
            let key = try OwnerKey.load(using: context, slot: api.biometricSlot)
            let subject = jpeg.map { "enroll-" + SHA256.hash(data: $0).map { String(format: "%02x", $0) }.joined() }
            var proof = try await OwnerKey.proof(api, key: key, purpose: "face", subject: subject ?? "delete")
            try Task.checkCancellation()
            guard privacy.activeAPI === api, privacy.generation == opening else { throw CancellationError() }
            proof["action"] = jpeg == nil ? "delete" : "enroll"
            proof["jpeg"] = jpeg?.base64EncodedString()
            return try await api.send(path, body: proof)
        }
        guard privacy.generation == opening else { throw CancellationError() }
        model.cameras.profileChanged(profile)
        return profile
    }
}

struct FaceEnrollment: View {
    let model: Controller
    @ObservedObject var privacy: AppPrivacy
    @ObservedObject var cameras: CameraCoordinator
    @Environment(\.scenePhase) private var scene
    @State private var profile: FaceProfile?
    @State private var previewing = false
    @State private var confirmingDelete = false
    @State private var deleting = false
    @State private var operation: Task<Void, Never>?
    @State private var issue: String?
    @State private var loadError: String?

    var body: some View {
        Section {
            if !privacy.connected {
                Text("Connect your private workspace to manage face recognition.")
            } else if let profile {
                controls(profile)
            } else if loadError == nil {
                ProgressView("Checking face profile…")
            }
            if let message = issue ?? loadError { WorkspaceIssue(message: message) }
        } header: {
            Text("Face recognition")
        } footer: {
            Text("Enroll once for all devices signed in to your Nex account. Enabled cameras check for your face. Your server keeps an encrypted template and discards the enrollment image.")
        }
        .disabled(deleting)
        .sheet(isPresented: $previewing) {
            FaceEnrollmentPreview(model: model, privacy: privacy, cameras: cameras, camera: cameras.enrollment,
                                  replacing: profile?.enrolled == true) { profile = $0 }
        }
        .task(id: canRefresh) {
            guard canRefresh else { return }
            while !Task.isCancelled {
                await refresh()
                do { try await Task.sleep(for: .seconds(12)) } catch { return }
            }
        }
        .onChange(of: privacy.connected) { _, connected in if !connected { reset() } }
        .onDisappear(perform: reset)
    }

    private var canRefresh: Bool {
        privacy.connected && scene == .active && !previewing && !deleting
    }

    @ViewBuilder private func controls(_ profile: FaceProfile) -> some View {
        if profile.enrolled {
            Label("Face profile saved for all signed-in devices", systemImage: "person.crop.circle.badge.checkmark")
        }
        if profile.available {
            if cameras.recording {
                Text("Stop video recording before face enrollment.")
            } else if cameras.privatePause {
                Text("End private voice before face enrollment.")
            }
            Button(profile.enrolled ? "Replace face profile" : "Enroll your face") {
                issue = nil
                previewing = true
            }
            .disabled(cameras.recording || cameras.privatePause || !cameras.starting.isEmpty)
        } else {
            Text("Install the local presence models on Excalibur to use camera checks.")
        }
        if profile.enrolled {
            Button("Delete face profile", role: .destructive) { confirmingDelete = true }
                .confirmationDialog("Delete your face profile from all signed-in devices?",
                                    isPresented: $confirmingDelete, titleVisibility: .visible) {
                    Button("Delete face profile", role: .destructive, action: delete)
                }
        }
    }

    private func refresh() async {
        do {
            let status: FaceProfile = try await model.connection().get(FaceProfile.path)
            guard !Task.isCancelled, canRefresh else { return }
            profile = status
            loadError = nil
        } catch {
            if !Task.isCancelled { loadError = error.localizedDescription }
        }
    }

    private func delete() {
        deleting = true
        issue = nil
        operation = Task {
            defer { deleting = false }
            do { profile = try await FaceProfile.update(model, jpeg: nil) }
            catch { if !Task.isCancelled { issue = error.localizedDescription } }
        }
    }

    private func reset() {
        operation?.cancel()
        previewing = false
        confirmingDelete = false
        profile = nil
        issue = nil
        loadError = nil
    }
}
