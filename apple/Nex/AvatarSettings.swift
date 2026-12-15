import SwiftUI

struct AvatarSettings: View {
    let model: Controller
    @EnvironmentObject private var picture: NexPicture
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @State private var preview = AvatarActivity.idle
    @State private var creating = false
    @State private var busy = false
    @State private var removing: SavedAvatar?
    @State private var issue: String?

    var body: some View {
        Section {
            Picker("Avatar style", selection: Binding(get: { picture.style }, set: { change(.style($0)) })) {
                Text("Animation").tag(AvatarStyle.animation)
                Text("Image").tag(AvatarStyle.image)
            }
            .pickerStyle(.segmented)
            .labelsHidden()

            if picture.style == .animation {
                NexAvatar(activity: preview, size: 124, character: picture.character)
                    .padding(.vertical, 10)
                    .frame(maxWidth: .infinity)
                AvatarActivityPicker(activity: $preview)
                if picture.character != nil {
                    Button("Use original animation") { change(.character(nil)) }
                }
            } else {
                PictureButton(model: model, size: 84, title: "Change image", showsRecording: false)
                    .padding(.vertical, 10)
                    .frame(maxWidth: .infinity)
            }
            Button("Create avatar", systemImage: "wand.and.stars") { creating = true }
                .sheet(isPresented: $creating) { AvatarCreator(model: model).environmentObject(picture) }
            if busy { ProgressView().controlSize(.small) }
        } header: {
            Text("Appearance")
        } footer: {
            VStack(alignment: .leading, spacing: 6) {
                if picture.revision < 0 {
                    Text("Connect to your Nex workspace to manage avatars.")
                } else {
                    Text("Your image, animation and selected mode sync across devices. Switching modes keeps both avatars.")
                }
                if picture.style == .animation && reduceMotion {
                    Text("Reduce Motion is on. Nex will use still poses.")
                }
            }
        }
        .disabled(busy || picture.revision < 0)
        .alert("Avatar unavailable", isPresented: .constant(issue != nil)) {
            Button("OK") { issue = nil }
        } message: { Text(issue ?? "") }
        .onReceive(picture.$revision) { revision in
            if revision < 0 { creating = false; removing = nil; issue = nil }
        }

        if !picture.history.isEmpty {
            Section("Previous avatars") {
                ForEach(picture.history) { item in
                    row(item)
                }
                if picture.more {
                    Button("Show earlier avatars") { perform { try await picture.earlier(model) } }
                }
            }
            .disabled(busy)
            .confirmationDialog("Delete this avatar from all devices?", isPresented: Binding(
                get: { removing != nil }, set: { if !$0 { removing = nil } }
            ), titleVisibility: .visible, presenting: removing) { item in
                Button("Delete avatar", role: .destructive) { change(.delete(item.id)) }
                Button("Cancel", role: .cancel) {}
            }
        }
    }

    private func row(_ item: SavedAvatar) -> some View {
        HStack(spacing: 12) {
            if let design = item.character {
                NexAvatar(activity: .idle, size: 60, animated: false, character: design)
            } else if let data = item.image {
                Image(studioData: data)?.resizable().frame(width: 60, height: 60).clipShape(Circle())
            }
            VStack(alignment: .leading, spacing: 4) {
                Text(item.character?.form.rawValue.capitalized ?? "Image").font(.headline)
                Text(Date(timeIntervalSince1970: item.saved), style: .date)
                    .font(.caption).foregroundStyle(.secondary)
            }
            Spacer()
            Button("Restore") { change(.restore(item.id)) }
                .buttonStyle(.bordered)
            Button(role: .destructive) { removing = item } label: {
                Label("Delete avatar", systemImage: "trash").labelStyle(.iconOnly)
                    .frame(width: 44, height: 44).contentShape(Rectangle())
            }
            .buttonStyle(.borderless)
        }
        .privacySensitive()
    }

    private func change(_ edit: AvatarEdit) {
        perform { try await picture.change(edit, using: model) }
    }

    private func perform(_ operation: @escaping @MainActor () async throws -> Void) {
        guard !busy else { return }
        busy = true
        Task {
            defer { busy = false }
            do { try await operation() }
            catch { if picture.revision >= 0 { issue = error.localizedDescription } }
        }
    }
}

struct AvatarActivityPicker: View {
    @Binding var activity: AvatarActivity

    var body: some View {
        Picker("Preview", selection: $activity) {
            Text("Idle").tag(AvatarActivity.idle)
            Text("Listening").tag(AvatarActivity.listening)
            Text("Thinking").tag(AvatarActivity.thinking)
            Text("Speaking").tag(AvatarActivity.speaking)
        }
        .pickerStyle(.menu)
    }
}
