import SwiftUI
import UniformTypeIdentifiers

struct GeneratedImage: Identifiable {
    let id: String
    let png: Data
    let image: CGImage
}

struct ChatImageViewer: View {
    let model: Controller
    let asset: GeneratedImage
    @Environment(\.dismiss) private var dismiss
    @State private var placement = ImagePlacement()
    @State private var editing = false
    @State private var exporting = false
    @State private var error: String?

    var body: some View {
        Group {
            if editing {
                PictureEditor(model: model, image: asset.image, cancel: { editing = false }, saved: { dismiss() })
            } else {
                viewer
            }
        }
        .imagePresentationStyle()
    }

    private var viewer: some View {
        VStack(spacing: 0) {
            HStack {
                Button { dismiss() } label: {
                    Label("Close", systemImage: "xmark").imageToolbarIcon()
                }
                .keyboardShortcut(.cancelAction)
                Spacer()
                Menu {
                    Button("Download", systemImage: "arrow.down.to.line") { exporting = true }
                    Button("Use as Nex’s picture", systemImage: "person.crop.circle") { editing = true }
                } label: {
                    Label("Image options", systemImage: "ellipsis").imageToolbarIcon()
                }
                .menuIndicator(.hidden)
                #if os(macOS)
                .menuStyle(.button)
                .fixedSize()
                #endif
                .accessibilityLabel("Image options")
            }
            .buttonStyle(.plain)
            .padding(.horizontal, 14)
            .padding(.vertical, 8)
            ImageStage(image: asset.image, mode: .fit, placement: $placement)
        }
        .fileExporter(isPresented: $exporting, document: RenderedPNG(data: asset.png),
                      contentType: .png, defaultFilename: "Nex") { result in
            if case .failure(let issue) = result { error = issue.localizedDescription }
        }
        .alert("Image couldn’t be saved", isPresented: .constant(error != nil)) {
            Button("OK") { error = nil }
        } message: { Text(error ?? "") }
    }
}

extension View {
    @ViewBuilder func imageSheet<Item: Identifiable, Content: View>(
        item: Binding<Item?>, @ViewBuilder content: @escaping (Item) -> Content
    ) -> some View {
        #if os(iOS)
        fullScreenCover(item: item, content: content)
        #else
        sheet(item: item, content: content)
        #endif
    }

    func imagePresentationStyle() -> some View {
        self
            #if os(macOS)
            .frame(minWidth: 420, idealWidth: 720, minHeight: 380, idealHeight: 660)
            #endif
            .background(Color.black.ignoresSafeArea())
            .preferredColorScheme(.dark)
            .foregroundStyle(.white)
            .controlSize(.regular)
            .privacySensitive()
    }

    fileprivate func imageToolbarIcon() -> some View {
        labelStyle(.iconOnly)
            .font(.system(size: 18, weight: .semibold))
            .frame(width: 44, height: 44)
            .background(.thinMaterial, in: Circle())
            .contentShape(Circle())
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
