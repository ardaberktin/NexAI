import SwiftUI

@main
@MainActor
enum AvatarCheck {
    static func main() async throws {
        checkActivity()
        checkMotion()
        try await checkPictures()
    }

    private static func checkActivity() {
        func state(_ live: LiveConversation.State? = nil, speaking: Bool = false,
                   listening: Bool = false, working: Bool = false) -> AvatarActivity {
            .current(live: live, speaking: speaking, listening: listening, working: working)
        }
        precondition(state() == .idle && state(.unrecognized) == .idle)
        precondition(state(.connecting) == .idle && state(.listening) == .listening)
        precondition(state(listening: true) == .listening)
        precondition(state(.thinking, listening: true) == .thinking)
        precondition(state(working: true) == .thinking)
        precondition(state(.speaking, working: true) == .speaking)
        precondition(state(speaking: true, working: true) == .speaking)
    }

    private static func checkMotion() {
        precondition(AvatarActivity.shouldAnimate(enabled: true, reduceMotion: false, active: true))
        precondition(!AvatarActivity.shouldAnimate(enabled: false, reduceMotion: false, active: true))
        precondition(!AvatarActivity.shouldAnimate(enabled: true, reduceMotion: true, active: true))
        precondition(!AvatarActivity.shouldAnimate(enabled: true, reduceMotion: false, active: false))
        for activity in AvatarActivity.allCases {
            let still = AvatarPose(activity)
            precondition(still.eyeHeight == 1 && still.wave == 0)
            let frames = (0..<216).map { AvatarPose(activity, time: Double($0) / 24) }
            precondition(frames.contains { $0.eyeHeight < 0.2 })
            precondition(frames.contains { $0.lift > 0.8 })
            precondition(frames.contains { $0.wave > 0 } == (activity == .idle))
            precondition(frames.contains { $0.mouth > 0 } == (activity == .speaking))
        }
    }

    private static func checkPictures() async throws {
        let suite = UUID().uuidString
        let defaults = UserDefaults(suiteName: suite)!
        defer { defaults.removePersistentDomain(forName: suite) }
        let model = Controller()
        let picture = NexPicture(privacy: model.privacy, defaults: defaults)
        picture.bind(to: "first")
        precondition(picture.style == .image)
        picture.style = .animation
        let restored = NexPicture(privacy: model.privacy, defaults: defaults)
        restored.bind(to: "first")
        precondition(restored.style == .animation)
        restored.bind(to: "second")
        precondition(restored.style == .image)
        precondition(model.requests == 0)

        let png = NSBitmapImageRep(cgImage: ImageRenderer(content: Color.green.frame(width: 8, height: 8)).cgImage!)
            .representation(using: .png, properties: [:])!
        model.reject = true
        do {
            try await picture.save(png, using: model)
            preconditionFailure("Expected a failed upload")
        } catch is CancellationError {}
        precondition(picture.style == .animation)
        model.reject = false
        try await picture.save(png, using: model)
        precondition(picture.style == .image && picture.image != nil)
        picture.style = .animation
        picture.style = .image
        precondition(picture.image != nil && model.requests == 2)
        model.privacy.connected = false
        precondition(picture.image == nil)
    }
}

// Match the existing picture transport without opening a real workspace.
enum LiveConversation { enum State { case connecting, listening, thinking, speaking, unrecognized } }
struct NexMark: View {
    let size: CGFloat
    var body: some View { EmptyView() }
}

@MainActor
final class AppPrivacy {
    @Published var connected = true
    var unlocked: Bool { connected }
    let generation = UUID()
}

@MainActor
final class Controller {
    let privacy = AppPrivacy()
    var requests = 0
    var reject = false

    func connection() -> Controller { self }

    func get(_ path: String) async throws -> StudioImage {
        requests += 1
        return StudioImage(image: nil)
    }

    func send<T>(_ path: String, method: String, body: [String: T]) async throws -> StudioImage {
        requests += 1
        precondition(path == "/v1/workspace/studio/picture" && method == "PUT")
        if reject { throw CancellationError() }
        return StudioImage(image: body["image"] as? Data)
    }
}
