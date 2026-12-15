import PhotosUI
import SwiftUI

struct PictureButton: View {
    @EnvironmentObject private var picture: NexPicture
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    let model: Controller
    let size: CGFloat
    var stacked = false
    var title = "Nex"
    var creatingImage = false
    var showsRecording = true
    @State private var picker: PhotosPickerItem?
    @State private var files = false
    @State private var photos = false
    @State private var error: String?
    @State private var busy = false
    @State private var connected = false
    @State private var source: PictureSource?
    @State private var creatingAvatar = false

    private var caption: String { creatingImage ? "Creating an image" : title }

    static func chatHeader(model: Controller, title: String, creatingImage: Bool) -> Self {
        Self(model: model, size: 64, stacked: true, title: title, creatingImage: creatingImage)
    }

    var body: some View {
        PictureMenu(actions: actions) { menuLabel }
        .buttonStyle(.plain)
        .fixedSize(horizontal: false, vertical: true)
        .accessibilityLabel("Change Nex’s picture")
        .accessibilityValue(Text(verbatim: caption))
        .disabled(busy || !connected)
        // Rebuilding an open menu on every controller update interrupts taps on iOS.
        .onReceive(model.privacy.$connected.removeDuplicates()) { connected = $0 }
        .sheet(isPresented: $creatingAvatar) {
            AvatarCreator(model: model).environmentObject(picture)
        }
        .photosPicker(isPresented: $photos, selection: $picker, matching: .images)
        .onChange(of: picker) {
            guard let picker else { return }
            self.picker = nil
            prepare {
                guard let data = try await picker.loadTransferable(type: Data.self) else {
                    throw CocoaError(.fileReadCorruptFile)
                }
                return data
            }
        }
        .fileImporter(isPresented: $files, allowedContentTypes: [.image]) { result in
            guard case .success(let url) = result else {
                if case .failure(let issue) = result { error = issue.localizedDescription }
                return
            }
            prepare {
                let access = url.startAccessingSecurityScopedResource()
                defer { if access { url.stopAccessingSecurityScopedResource() } }
                return try Data(contentsOf: url, options: .mappedIfSafe)
            }
        }
        .imageSheet(item: $source) { item in
            PictureEditor(model: model, image: item.image, cancel: { source = nil }, saved: { source = nil })
                .imagePresentationStyle()
        }
        .alert("Picture unavailable", isPresented: .constant(error != nil)) {
            Button("OK") { error = nil }
        } message: { Text(error ?? "") }
    }

    private var actions: [PictureAction] {
        var items = [PictureAction]()
        if picture.style == .image {
            items.append(styleAction("Show animation", .animation))
        } else {
            items.append(PictureAction(title: "Create avatar", symbol: "wand.and.stars", disabled: picture.revision < 0) {
                creatingAvatar = true
            })
        }
        items.append(PictureAction(title: "Choose from Photos", symbol: "photo") { photos = true })
        items.append(PictureAction(title: "Choose from Files", symbol: "folder") { files = true })
        if picture.style == .animation {
            items.append(styleAction("Show image", .image))
        } else if picture.image != nil {
            items.append(PictureAction(title: "Reset picture", symbol: "arrow.counterclockwise", role: .destructive) {
                update { try await picture.save(nil, using: model) }
            })
        }
        return items
    }

    private func styleAction(_ title: LocalizedStringKey, _ style: AvatarStyle) -> PictureAction {
        PictureAction(title: title, symbol: "person.crop.circle", disabled: picture.revision < 0) {
            update { try await picture.change(.style(style), using: model) }
        }
    }

    @ViewBuilder private var menuLabel: some View {
        if stacked {
            VStack(spacing: 4) {
                portrait
                    .scaleEffect(creatingImage ? 0.86 : 1)
                    .animation(reduceMotion ? nil : .smooth(duration: 0.36), value: creatingImage)
                label
                    .font(.system(.subheadline, design: .rounded, weight: .semibold))
                    .padding(.horizontal, 15)
                    .padding(.bottom, 6)
            }
            .chatGlass(radius: creatingImage ? 26 : size / 2, interactive: false)
        } else {
            inlineLabel
        }
    }

    private var portrait: some View {
        Group {
            if showsRecording {
                RecordingPortrait(previews: model.cameras.previews, size: size)
            } else {
                NexPortrait(size: size, animated: true)
            }
        }
        .overlay { if creatingImage { GenerationRing() } }
        .overlay { if busy { ProgressView().controlSize(.small) } }
        .allowsHitTesting(false)
    }

    private var label: some View {
        Text(verbatim: caption)
            .lineLimit(stacked && creatingImage ? 2 : 1)
            .multilineTextAlignment(.center)
            .minimumScaleFactor(0.78)
            .contentTransition(.identity)
    }

    private var inlineLabel: some View {
        HStack(spacing: 8) {
            portrait
            label.font(.system(.headline, design: .rounded, weight: .bold))
            Image(systemName: "chevron.down").font(.caption2.bold()).foregroundStyle(.secondary)
        }
    }

    private func prepare(_ load: @escaping @MainActor () async throws -> Data) {
        let generation = model.privacy.generation
        update {
            let selected = try await PictureSource.load(load())
            guard generation == model.privacy.generation, model.privacy.connected else { return }
            source = selected
        }
    }

    private func update(_ action: @escaping @MainActor () async throws -> Void) {
        busy = true
        Task {
            defer { busy = false }
            do { try await action() }
            catch { self.error = error.localizedDescription }
        }
    }
}

private struct RecordingPortrait: View {
    @ObservedObject var previews: CameraPreviews
    let size: CGFloat

    var body: some View {
        if let feed = previews.portrait {
            LiveCameraPreview(feed: feed, fill: true)
                .frame(width: size, height: size)
                .clipShape(Circle())
                .overlay(Circle().stroke(.primary.opacity(0.08)))
        } else {
            NexPortrait(size: size, animated: true)
        }
    }
}
