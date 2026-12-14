import ImageIO
import SwiftUI

struct ChatImageCard: View {
    let model: Controller
    let request: String
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @State private var visible = false
    @State private var asset: GeneratedImage?
    @State private var selected: GeneratedImage?
    @State private var error: String?

    var body: some View {
        Group {
            if let asset {
                Button { selected = asset } label: {
                    Image(decorative: asset.image, scale: 1)
                        .resizable().scaledToFit()
                        .clipShape(RoundedRectangle(cornerRadius: 20))
                }
                .buttonStyle(.plain)
                .accessibilityLabel("View generated image")
                .transition(reduceMotion ? .opacity : .opacity.combined(with: .scale(scale: 0.98)))
            } else if let error {
                WorkspaceIssue(message: error, retry: { await load() })
            } else {
                ImageGenerationView().accessibilityLabel("Opening image")
            }
        }
        .frame(maxWidth: 360, alignment: .leading)
        .privacySensitive()
        .imageSheet(item: $selected) { ChatImageViewer(model: model, asset: $0) }
        .onGeometryChange(for: Bool.self) { geometry in
            guard let bounds = geometry.bounds(of: .scrollView) else { return true }
            return geometry.frame(in: .local).intersects(bounds)
        } action: { visible = $0 }
        .task(id: visible) {
            if visible && asset == nil { await load() }
        }
    }

    private func load() async {
        error = nil
        let opening = model.privacy.generation
        do {
            let item: StudioImage = try await model.connection().get("/v1/workspace/studio/image",
                                                                     query: [.init(name: "id", value: request)])
            guard opening == model.privacy.generation, !Task.isCancelled, model.privacy.unlocked else { return }
            guard let bytes = item.image, let source = CGImageSourceCreateWithData(bytes as CFData, nil),
                  let image = CGImageSourceCreateImageAtIndex(source, 0, nil) else { throw CocoaError(.fileReadCorruptFile) }
            withAnimation(reduceMotion ? nil : .smooth(duration: 0.32)) {
                asset = GeneratedImage(id: request, png: bytes, image: image)
            }
        } catch { if !Task.isCancelled { self.error = error.localizedDescription } }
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
                               detail: "Describe an image to Nex in Chat. Download a copy to keep it.")
            } else {
                ScrollView {
                    VStack(alignment: .leading, spacing: 16) {
                        Text("Images are available for up to seven days. Download a copy to keep it longer.")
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
