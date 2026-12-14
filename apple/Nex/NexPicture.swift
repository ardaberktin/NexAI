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
    @Published var style: AvatarStyle = .image {
        didSet {
            if let preferenceKey { defaults.set(style.rawValue, forKey: preferenceKey) }
        }
    }
    private let defaults: UserDefaults
    private var preferenceKey: String?
    private var connection: AnyCancellable?
    private var revision = UUID()
    private let path = "/v1/workspace/studio/picture"

    init(privacy: AppPrivacy, defaults: UserDefaults = .standard) {
        self.defaults = defaults
        connection = privacy.$connected.filter { !$0 }.sink { [weak self] _ in self?.clear() }
    }

    func bind(to scope: String?) {
        clear()
        preferenceKey = scope.map(AvatarStyle.key(for:))
        style = preferenceKey.flatMap(defaults.string(forKey:)).flatMap(AvatarStyle.init(rawValue:)) ?? .image
    }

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
        if data != nil, image != nil { style = .image }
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
                NexAvatar(activity: animated ? activity : .idle, size: size, animated: animated)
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
