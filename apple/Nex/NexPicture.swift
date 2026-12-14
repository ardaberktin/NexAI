import Combine
import ImageIO
import SwiftUI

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
    @Published private(set) var character: AvatarCharacter?
    @Published private(set) var history: [SavedAvatar] = []
    @Published private(set) var more = false
    @Published private(set) var revision = -1
    @Published private(set) var style: AvatarStyle = .animation
    private let defaults: UserDefaults
    private var preferenceKey: String?
    private var connection: AnyCancellable?
    private var binding = UUID()
    private let path = "/v1/workspace/studio/picture"

    init(privacy: AppPrivacy, defaults: UserDefaults = .standard) {
        self.defaults = defaults
        connection = privacy.$connected.filter { !$0 }.sink { [weak self] _ in self?.clear() }
    }

    private var cachedStyle: AvatarStyle? {
        preferenceKey.flatMap(defaults.string(forKey:)).flatMap(AvatarStyle.init(rawValue:))
    }

    func bind(to scope: String?) {
        clear()
        preferenceKey = scope.map(AvatarStyle.key(for:))
        style = cachedStyle ?? .animation
    }

    func clear() {
        binding = UUID()
        image = nil
        character = nil
        history = []
        more = false
        revision = -1
    }

    func apply(_ snapshot: AvatarSnapshot) {
        guard snapshot.revision > revision else { return }
        revision = snapshot.revision
        image = snapshot.image.flatMap(Image.init(studioData:))
        character = snapshot.character
        history = snapshot.history
        more = snapshot.more
        applyStyle(snapshot.style)
    }

    private func applyStyle(_ selected: AvatarStyle?) {
        if let selected {
            style = selected
            if let preferenceKey { defaults.set(selected.rawValue, forKey: preferenceKey) }
        } else if image != nil {
            // Portraits saved before style sync still use the device's preference.
            style = cachedStyle ?? .image
        } else {
            // Older builds cached Image just by opening a workspace, even without a picture.
            style = .animation
            if let preferenceKey, cachedStyle == .image { defaults.removeObject(forKey: preferenceKey) }
        }
    }

    func load(_ model: Controller) async {
        let start = binding
        guard let snapshot: AvatarSnapshot = try? await model.connection().get(path),
              start == binding, !Task.isCancelled, model.privacy.unlocked, model.privacy.connected else { return }
        apply(snapshot)
    }

    func earlier(_ model: Controller) async throws {
        guard more, let cursor = history.last?.id else { return }
        let start = binding
        let page: AvatarSnapshot = try await model.connection().get(path, query: [.init(name: "before", value: cursor)])
        guard start == binding, model.privacy.connected, !Task.isCancelled,
              page.revision == revision, history.last?.id == cursor else { return }
        history += page.history
        more = page.more
    }

    func preview(_ prompt: String, mode: AvatarStyle, using model: Controller) async throws -> AvatarPreviews {
        let start = binding
        guard model.privacy.unlocked, model.privacy.connected else { throw CancellationError() }
        let key = mode == .animation ? "character_prompt" : "prompt"
        let result: AvatarPreviews = try await model.connection().send(
            path, method: "PUT", body: [key: prompt], timeout: 185)
        guard start == binding, model.privacy.connected, !Task.isCancelled else { throw CancellationError() }
        return result
    }

    func save(_ data: Data?, using model: Controller) async throws {
        try await change(.image(data), using: model)
    }

    func change(_ edit: AvatarEdit, using model: Controller) async throws {
        let start = binding
        guard model.privacy.unlocked, model.privacy.connected else { throw CancellationError() }
        guard revision >= 0 else { throw NexError.connection("Wait for your avatars to sync, then try again.") }
        let request = AvatarEdit.Request(revision: revision, edit: edit)
        let response: AvatarSnapshot = try await model.connection().send(path, method: "PUT", body: request)
        guard start == binding, model.privacy.connected else { throw CancellationError() }
        apply(response)
    }
}

struct NexPortrait: View {
    @EnvironmentObject private var picture: NexPicture
    @Environment(\.avatarActivity) private var activity
    let size: CGFloat
    var animated = false

    var body: some View {
        Group {
            if picture.style == .animation {
                NexAvatar(activity: animated ? activity : .idle, size: size, animated: animated, character: picture.character)
            } else if let image = picture.image {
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
