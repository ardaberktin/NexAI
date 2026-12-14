import SwiftUI

struct AvatarCreator: View {
    let model: Controller
    @EnvironmentObject private var picture: NexPicture
    @Environment(\.dismiss) private var dismiss
    @State private var mode = AvatarStyle.animation
    @State private var prompt = ""
    @State private var draft: AvatarPreviews?
    @State private var request: UUID?
    @State private var saving = false
    @State private var issue: String?
    @FocusState private var editing: Bool

    private var description: String { prompt.trimmingCharacters(in: .whitespacesAndNewlines) }
    private var valid: Bool { (1...500).contains(description.unicodeScalars.count) }

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(spacing: 20) {
                    if let draft {
                        AvatarChoices(draft: draft, approve: approve)
                        Button("Edit prompt") { self.draft = nil; issue = nil }
                    } else if request != nil {
                        ProgressView("Creating previews on Excalibur…")
                            .padding(.vertical, 64)
                        Text(description).foregroundStyle(.secondary)
                        Button("Edit prompt") { request = nil }
                    } else {
                        editor
                    }
                    if saving { ProgressView("Saving avatar…") }
                    if let issue {
                        Text(issue).foregroundStyle(.red).font(.callout)
                    }
                }
                .multilineTextAlignment(.center)
                .padding(20)
                .frame(maxWidth: 510)
                .frame(maxWidth: .infinity)
                .disabled(saving)
            }
            .navigationTitle(draft == nil ? "Create avatar" : "Preview avatar")
            #if os(iOS)
            .navigationBarTitleDisplayMode(.inline)
            .scrollDismissesKeyboard(.interactively)
            #endif
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("Cancel") { dismiss() }.disabled(saving)
                }
            }
        }
        #if os(macOS)
        .frame(width: 480, height: 560)
        #endif
        .interactiveDismissDisabled(saving)
        .privacySensitive()
        .task(id: request) {
            if let request { await generate(request) }
        }
        .onReceive(picture.$revision) { if $0 < 0 { dismiss() } }
    }

    private var editor: some View {
        VStack(spacing: 16) {
            Picker("Avatar type", selection: $mode) {
                Text("Animation").tag(AvatarStyle.animation)
                Text("Image").tag(AvatarStyle.image)
            }
            .labelsHidden().pickerStyle(.segmented)
            Text(mode == .animation
                 ? "Describe a companion. Nex will choose from ten characters and customize the colors, outfit and accessories."
                 : "Describe a portrait. Nex will create an image and show it in four styles.")
                .foregroundStyle(.secondary)
            TextField("A lilac rabbit with round glasses and a gold cape", text: $prompt, axis: .vertical)
                .focused($editing)
                .lineLimit(3...6)
                .multilineTextAlignment(.leading)
                .textFieldStyle(.plain)
                .padding(14)
                .background(.quaternary, in: RoundedRectangle(cornerRadius: 16))
                .accessibilityLabel("Avatar description")
            if description.unicodeScalars.count > 500 {
                Text("Use up to 500 characters.").foregroundStyle(.red)
            }
            Button {
                editing = false
                issue = nil
                request = UUID()
            } label: {
                Label("Create previews", systemImage: "wand.and.stars")
            }
            .avatarAction()
            .disabled(!valid)
            Text("Generated locally on Excalibur. Only the avatar you choose is saved and synced.")
                .font(.footnote).foregroundStyle(.secondary)
        }
    }

    private func generate(_ id: UUID) async {
        defer { if request == id { request = nil } }
        do {
            let result = try await picture.preview(description, mode: mode, using: model)
            guard request == id, !Task.isCancelled else { return }
            guard result.character != nil || result.previews?.contains(where: { $0.style == "original" }) == true else {
                throw CocoaError(.fileReadCorruptFile)
            }
            draft = result
        } catch {
            if request == id, !Task.isCancelled { issue = error.localizedDescription }
        }
    }

    private func approve(_ edit: AvatarEdit) {
        guard !saving else { return }
        saving = true
        issue = nil
        Task {
            defer { saving = false }
            do {
                try await picture.change(edit, using: model)
                dismiss()
            } catch { issue = error.localizedDescription }
        }
    }
}

struct AvatarChoices: View {
    let draft: AvatarPreviews
    let approve: (AvatarEdit) -> Void
    @State private var finish = AvatarCharacter.Finish.soft
    @State private var style = "original"
    @State private var activity = AvatarActivity.idle

    var body: some View {
        VStack(spacing: 20) {
            if let design = draft.character {
                let selected = styled(design, finish)
                NexAvatar(activity: activity, size: 196, character: selected)
                HStack(spacing: 14) {
                    ForEach(AvatarCharacter.Finish.allCases, id: \.self) { option in
                        choice(option.rawValue, selected: finish == option, select: { finish = option }) {
                            NexAvatar(activity: .idle, size: 52, animated: false, character: styled(design, option))
                        }
                    }
                }
                AvatarActivityPicker(activity: $activity)
                use(.character(selected))
            } else if let previews = draft.previews, let selected = previews.first(where: { $0.style == style }) {
                portrait(selected, size: 196)
                HStack(spacing: 10) {
                    ForEach(previews) { item in
                        choice(item.style, selected: style == item.style, select: { style = item.style }) {
                            portrait(item, size: 52)
                        }
                    }
                }
                use(.image(selected.image))
            }
        }
    }

    private func styled(_ character: AvatarCharacter, _ finish: AvatarCharacter.Finish) -> AvatarCharacter {
        var result = character
        result.finish = finish
        return result
    }

    private func portrait(_ item: AvatarPreviews.Portrait, size: CGFloat) -> some View {
        Image(studioData: item.image)?.resizable().scaledToFill()
            .frame(width: size, height: size).clipShape(Circle())
    }

    private func choice<Art: View>(_ name: String, selected: Bool, select: @escaping () -> Void,
                                  @ViewBuilder art: () -> Art) -> some View {
        Button(action: select) {
            VStack(spacing: 8) {
                art().overlay(Circle().inset(by: -3).stroke(selected ? Color.mint : .clear, lineWidth: 2))
                Text(name.capitalized).font(.caption.weight(selected ? .bold : .regular))
            }
        }
        .buttonStyle(.plain)
        .accessibilityAddTraits(selected ? .isSelected : [])
    }

    private func use(_ edit: AvatarEdit) -> some View {
        Button("Use avatar") { approve(edit) }
            .avatarAction()
    }
}

private extension View {
    func avatarAction() -> some View {
        buttonStyle(.borderedProminent)
            .buttonBorderShape(.capsule)
            .controlSize(.large)
            .foregroundStyle(.black)
            .tint(.mint)
    }
}
