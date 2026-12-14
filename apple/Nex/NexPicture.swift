import ImageIO
import PhotosUI
import SwiftUI
import UniformTypeIdentifiers

struct StudioImage: Decodable {
    let image: Data?
}

extension Image {
    init?(studioData data: Data) {
        guard let source = CGImageSourceCreateWithData(data as CFData, nil),
              let image = CGImageSourceCreateImageAtIndex(source, 0, nil) else { return nil }
        self.init(decorative: image, scale: 1)
    }
}

@MainActor
final class NexPicture: ObservableObject {
    @Published private(set) var image: Image?
    private var revision = UUID()
    private let path = "/v1/workspace/studio/picture"

    func clear() {
        revision = UUID()
        image = nil
    }

    func load(_ model: Controller) async {
        let start = revision
        guard let response: StudioImage = try? await model.connection().get(path),
              start == revision, !Task.isCancelled, model.privacy.unlocked else { return }
        image = response.image.flatMap(Image.init(studioData:))
    }

    func save(_ data: Data?, using model: Controller) async throws {
        let generation = model.privacy.generation
        guard model.privacy.unlocked else { throw CancellationError() }
        let response: StudioImage
        if let data {
            response = try await model.connection().send(path, method: "PUT", body: ["image": data])
        } else {
            response = try await model.connection().send(path, method: "PUT", body: ["reset": true])
        }
        guard model.privacy.generation == generation, model.privacy.unlocked else { throw CancellationError() }
        revision = UUID()
        image = response.image.flatMap(Image.init(studioData:))
    }

    nonisolated static func thumbnail(_ data: Data) async throws -> Data {
        let options: [CFString: Any] = [kCGImageSourceCreateThumbnailFromImageAlways: true,
                                        kCGImageSourceThumbnailMaxPixelSize: 768,
                                        kCGImageSourceCreateThumbnailWithTransform: true]
        let buffer = NSMutableData()
        guard let source = CGImageSourceCreateWithData(data as CFData, nil),
              let thumbnail = CGImageSourceCreateThumbnailAtIndex(source, 0, options as CFDictionary),
              let destination = CGImageDestinationCreateWithData(buffer, UTType.jpeg.identifier as CFString, 1, nil)
        else { throw CocoaError(.fileReadCorruptFile) }
        CGImageDestinationAddImage(destination, thumbnail, nil)
        guard CGImageDestinationFinalize(destination) else { throw CocoaError(.fileWriteUnknown) }
        return buffer as Data
    }
}

struct NexPortrait: View {
    @EnvironmentObject private var picture: NexPicture
    let size: CGFloat

    var body: some View {
        Group {
            if let image = picture.image {
                image.resizable().scaledToFill()
            } else {
                NexMark(size: size)
            }
        }
        .frame(width: size, height: size)
        .clipShape(Circle())
        .overlay(Circle().stroke(.primary.opacity(0.08)))
        .accessibilityHidden(true)
    }
}

struct PictureButton: View {
    @EnvironmentObject private var picture: NexPicture
    @ObservedObject var model: Controller
    let size: CGFloat
    var stacked = false
    var title = "Nex"
    @State private var picker: PhotosPickerItem?
    @State private var files = false
    @State private var photos = false
    @State private var error: String?
    @State private var busy = false

    var body: some View {
        Menu {
            Button("Choose from Photos", systemImage: "photo") { photos = true }
            Button("Choose from Files", systemImage: "folder") { files = true }
            if picture.image != nil {
                Button("Reset picture", systemImage: "arrow.counterclockwise", role: .destructive) {
                    update { nil }
                }
            }
        } label: {
            #if os(iOS)
            if stacked {
                VStack(spacing: -5) {
                    portrait.zIndex(1)
                    Text(verbatim: title).lineLimit(1)
                        .font(.system(.subheadline, design: .rounded, weight: .semibold))
                        .padding(.horizontal, 15)
                        .padding(.top, 9)
                        .padding(.bottom, 6)
                        .chatGlass()
                }
            } else {
                inlineLabel
            }
            #else
            inlineLabel
            #endif
        }
        .menuIndicator(.hidden)
        .buttonStyle(.plain)
        .fixedSize(horizontal: false, vertical: true)
        .accessibilityLabel("Change Nex’s picture")
        .accessibilityValue(Text(verbatim: title))
        .disabled(busy || !model.privacy.connected)
        .photosPicker(isPresented: $photos, selection: $picker, matching: .images)
        .onChange(of: picker) {
            guard let picker else { return }
            self.picker = nil
            update {
                guard let data = try await picker.loadTransferable(type: Data.self) else {
                    throw CocoaError(.fileReadCorruptFile)
                }
                return try await NexPicture.thumbnail(data)
            }
        }
        .fileImporter(isPresented: $files, allowedContentTypes: [.image]) { result in
            update {
                let url = try result.get()
                let access = url.startAccessingSecurityScopedResource()
                defer { if access { url.stopAccessingSecurityScopedResource() } }
                return try await NexPicture.thumbnail(Data(contentsOf: url, options: .mappedIfSafe))
            }
        }
        .alert("Picture couldn’t be saved", isPresented: .constant(error != nil)) {
            Button("OK") { error = nil }
        } message: { Text(error ?? "") }
    }

    private var portrait: some View {
        NexPortrait(size: size).overlay { if busy { ProgressView().controlSize(.small) } }
    }

    private var inlineLabel: some View {
        HStack(spacing: 8) {
            portrait
            Text(verbatim: title).lineLimit(1).font(.system(.headline, design: .rounded, weight: .bold))
            Image(systemName: "chevron.down").font(.caption2.bold()).foregroundStyle(.secondary)
        }
    }

    private func update(_ load: @escaping @MainActor () async throws -> Data?) {
        let generation = model.privacy.generation
        busy = true
        Task {
            defer { busy = false }
            do {
                let data = try await load()
                guard generation == model.privacy.generation else { return }
                try await picture.save(data, using: model)
            } catch { self.error = error.localizedDescription }
        }
    }
}
