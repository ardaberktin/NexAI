import SwiftUI

struct PictureEditor: View {
    let model: Controller
    let image: CGImage
    let cancel: () -> Void
    let saved: () -> Void
    @EnvironmentObject private var picture: NexPicture
    @State private var placement = ImagePlacement()
    @State private var saving = false
    @State private var error: String?

    var body: some View {
        editor
            .disabled(saving)
            .interactiveDismissDisabled(saving)
            .alert("Picture couldn’t be saved", isPresented: .constant(error != nil)) {
                Button("OK") { error = nil }
            } message: { Text(error ?? "") }
    }

    @ViewBuilder private var editor: some View {
        #if os(iOS)
        NavigationStack {
            crop
                .background(Color.black)
                .navigationTitle("Nex’s picture")
                .navigationBarTitleDisplayMode(.inline)
                .toolbar {
                    ToolbarItem(placement: .cancellationAction) { cancelButton }
                    ToolbarItem(placement: .confirmationAction) { saveButton }
                }
        }
        #else
        VStack(spacing: 0) {
            HStack {
                cancelButton.buttonStyle(.plain)
                Spacer()
                Text("Nex’s picture").font(.headline)
                Spacer()
                saveButton
                    .buttonStyle(.borderedProminent)
                    .buttonBorderShape(.capsule)
                    .foregroundStyle(.black)
                    .tint(.mint)
            }
            .frame(minHeight: 44)
            .padding(.horizontal, 18)
            .padding(.vertical, 8)
            crop
        }
        #endif
    }

    private var cancelButton: some View {
        Button("Cancel", action: cancel)
            .keyboardShortcut(.cancelAction)
    }

    private var saveButton: some View {
        Button { Task { await save() } } label: {
            if saving {
                ProgressView().controlSize(.small).accessibilityLabel("Saving picture")
            } else {
                Text("Save").fontWeight(.semibold)
            }
        }
        .keyboardShortcut(.defaultAction)
    }

    private var crop: some View {
        VStack(spacing: 0) {
            ImageStage(image: image, mode: .portrait, placement: $placement)
            Text("Drag to position and zoom to fit the circle.")
                .font(.subheadline).foregroundStyle(.secondary)
                .multilineTextAlignment(.center)
                .padding(.horizontal)
                .padding(.bottom, 16)
        }
    }

    private func save() async {
        guard !saving else { return }
        saving = true
        defer { saving = false }
        let generation = model.privacy.generation
        do {
            let data = try await PictureSource.encode(image, placement: placement)
            guard generation == model.privacy.generation, model.privacy.connected else { return }
            try await picture.save(data, using: model)
            saved()
        } catch { self.error = error.localizedDescription }
    }
}
