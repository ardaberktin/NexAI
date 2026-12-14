import SwiftUI
import UniformTypeIdentifiers

struct ChatImageCard: View {
    let model: Controller
    let request: String
    @EnvironmentObject private var picture: NexPicture
    @State private var visible = false
    @State private var data: Data?
    @State private var error: String?
    @State private var exporting = false
    @State private var enlarged = false
    @State private var saved = false
    @State private var saving = false

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            if let data, let image = Image(studioData: data) {
                Button { enlarged = true } label: {
                    image.resizable().scaledToFit().clipShape(RoundedRectangle(cornerRadius: 18))
                }
                .buttonStyle(.plain)
                .accessibilityLabel("View generated image")
                .sheet(isPresented: $enlarged) {
                    WorkspaceSheet(title: "Generated image") {
                        image.resizable().scaledToFit().padding().privacySensitive()
                    }
                }
                HStack(spacing: 14) {
                    Button(saved ? "Picture updated" : "Use as Nex’s picture",
                           systemImage: saved ? "checkmark.circle.fill" : "person.crop.circle") {
                        Task { await setPicture(data) }
                    }
                    .disabled(saving)
                    Button("Save image", systemImage: "square.and.arrow.down") { exporting = true }
                        .labelStyle(.iconOnly)
                        .frame(minWidth: 36, minHeight: 36)
                }
                .font(.subheadline.weight(.medium))
                .buttonStyle(.borderless)
                .fileExporter(isPresented: $exporting, document: RenderedPNG(data: data),
                              contentType: .png, defaultFilename: "Nex") { result in
                    if case .failure(let issue) = result { error = issue.localizedDescription }
                }
            } else if error == nil {
                Color.clear.aspectRatio(1, contentMode: .fit)
                    .overlay { ProgressView("Opening image…") }
            }
            if let error {
                WorkspaceIssue(message: error, retry: { await load() })
            }
        }
        .frame(maxWidth: 360, alignment: .leading)
        .privacySensitive()
        .onGeometryChange(for: Bool.self) { geometry in
            guard let bounds = geometry.bounds(of: .scrollView) else { return true }
            return geometry.frame(in: .local).intersects(bounds)
        } action: { visible = $0 }
        .task(id: visible) {
            if visible && data == nil { await load() }
        }
    }

    private func load() async {
        error = nil
        let opening = model.privacy.generation
        do {
            let item: StudioImage = try await model.connection().get("/v1/workspace/studio/image",
                                                                     query: [.init(name: "id", value: request)])
            guard opening == model.privacy.generation, !Task.isCancelled, model.privacy.unlocked else { return }
            guard let bytes = item.image, Image(studioData: bytes) != nil else { throw CocoaError(.fileReadCorruptFile) }
            data = bytes
        } catch { if !Task.isCancelled { self.error = error.localizedDescription } }
    }

    private func setPicture(_ bytes: Data) async {
        saving = true
        defer { saving = false }
        do {
            try await picture.save(bytes, using: model)
            error = nil
            saved = true
        } catch { self.error = error.localizedDescription }
    }
}

private struct RenderedPNG: FileDocument {
    static let readableContentTypes: [UTType] = [.png]
    let data: Data

    init(data: Data) { self.data = data }
    init(configuration: ReadConfiguration) throws {
        guard let contents = configuration.file.regularFileContents else { throw CocoaError(.fileReadCorruptFile) }
        data = contents
    }

    func fileWrapper(configuration: WriteConfiguration) throws -> FileWrapper {
        FileWrapper(regularFileWithContents: data)
    }
}

struct ImageLibrary: View {
    let model: Controller
    @ObservedObject var privacy: AppPrivacy

    var body: some View {
        let requests = privacy.items.filter { $0.hasImage == true }
        if privacy.unlocked && privacy.connected {
            if requests.isEmpty {
                WorkspaceEmpty(title: "Images from Chat", symbol: "photo.on.rectangle.angled",
                               detail: "Describe an image to Nex in Chat. Save a copy before the private message expires.")
            } else {
                ScrollView {
                    VStack(alignment: .leading, spacing: 16) {
                        Text("Images are kept with your private messages for up to seven days. Save a copy to keep one longer.")
                            .font(.subheadline).foregroundStyle(.secondary)
                        LazyVGrid(columns: [GridItem(.adaptive(minimum: 260), spacing: 22)], spacing: 22) {
                            ForEach(requests) { request in
                                VStack(alignment: .leading, spacing: 8) {
                                    ChatImageCard(model: model, request: request.id)
                                    Text(verbatim: request.question).font(.caption).lineLimit(2)
                                        .foregroundStyle(.secondary)
                                }
                            }
                        }
                    }
                    .padding(WorkspaceStyle.inset)
                }
                .privacySensitive()
            }
        } else {
            WorkspaceEmpty(title: "Private images", symbol: "lock", detail: "Unlock your workspace to see images.")
        }
    }
}
