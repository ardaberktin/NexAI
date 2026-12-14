import SwiftUI

@main
@MainActor
enum AvatarCheck {
    static func main() async throws {
        checkActivity()
        checkMotion()
        checkFirstLaunch()
        checkLegacyPictures()
        try await checkPictures()
        try await checkStyleSwitch()
        try await checkCharacters()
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

    private static func checkFirstLaunch() {
        let suite = UUID().uuidString
        let defaults = UserDefaults(suiteName: suite)!
        defer { defaults.removePersistentDomain(forName: suite) }
        let model = Controller()
        let picture = NexPicture(privacy: model.privacy, defaults: defaults)
        let key = AvatarStyle.key(for: "first")
        let empty = AvatarSnapshot(revision: 0, style: nil, image: nil, character: nil, history: [], more: false)
        precondition(picture.style == .animation && picture.character == nil)
        picture.bind(to: "first")
        precondition(picture.style == .animation && picture.revision == -1)
        picture.apply(empty)
        precondition(picture.style == .animation && picture.character == nil && picture.history.isEmpty)
        precondition(defaults.object(forKey: key) == nil)

        // An old automatic cache entry and a synchronized Image choice can both lack a JPEG.
        defaults.set("image", forKey: key)
        picture.bind(to: "first")
        picture.apply(empty)
        precondition(picture.style == .animation && defaults.object(forKey: key) == nil)
        picture.apply(AvatarSnapshot(revision: 1, style: .image, image: nil, character: nil, history: [], more: false))
        precondition(picture.style == .image)
        let restored = NexPicture(privacy: model.privacy, defaults: defaults)
        restored.bind(to: "first")
        precondition(restored.style == .image)
        restored.bind(to: "second")
        precondition(restored.style == .animation)
        restored.bind(to: nil)
        precondition(restored.style == .animation && defaults.string(forKey: key) == "image")
        precondition(model.requests == 0)
    }

    private static func sampleImage() -> Data {
        NSBitmapImageRep(cgImage: ImageRenderer(content: Color.green.frame(width: 8, height: 8)).cgImage!)
            .representation(using: .png, properties: [:])!
    }

    private static func checkLegacyPictures() {
        let suite = UUID().uuidString
        let defaults = UserDefaults(suiteName: suite)!
        defer { defaults.removePersistentDomain(forName: suite) }
        let model = Controller()
        let picture = NexPicture(privacy: model.privacy, defaults: defaults)
        let legacy = AvatarSnapshot(revision: 0, style: nil, image: sampleImage(), character: nil, history: [], more: false)
        picture.bind(to: "legacy")
        picture.apply(legacy)
        precondition(picture.style == .image && picture.image != nil)
        defaults.set("animation", forKey: AvatarStyle.key(for: "legacy"))
        picture.bind(to: "legacy")
        picture.apply(legacy)
        precondition(picture.style == .animation && picture.image != nil)
    }

    private static func checkPictures() async throws {
        let model = Controller()
        let picture = NexPicture(privacy: model.privacy)
        let png = sampleImage()
        picture.apply(AvatarSnapshot(revision: 0, style: nil, image: nil, character: nil, history: [], more: false))
        model.reject = true
        do {
            try await picture.save(png, using: model)
            preconditionFailure("Expected a failed upload")
        } catch is CancellationError {}
        precondition(picture.style == .animation)
        model.reject = false
        model.reply = ["image": png.base64EncodedString(), "style": "image", "revision": 2]
        try await picture.save(png, using: model)
        precondition(picture.style == .image && picture.image != nil)
        model.reply = ["style": "animation", "revision": 1]
        await picture.load(model)
        precondition(picture.image != nil && model.requests == 3 && picture.style == .image)
        model.reply = ["style": "image", "revision": 3,
                       "history": [["id": "old", "image": png.base64EncodedString(), "saved": 100]]]
        await picture.load(model)
        precondition(picture.history.count == 1)
        try await picture.change(.restore("old"), using: model)
        precondition(model.sent["restore"] as? String == "old" && model.sent["revision"] as? Int == 3)
        try await picture.change(.delete("old"), using: model)
        precondition(model.sent["delete"] as? String == "old")
        model.privacy.connected = false
        precondition(picture.image == nil && picture.history.isEmpty && picture.revision == -1)
    }

    private static func checkStyleSwitch() async throws {
        let model = Controller()
        let picture = NexPicture(privacy: model.privacy)
        let image = sampleImage()
        picture.apply(AvatarSnapshot(revision: 1, style: .image, image: image, character: nil, history: [], more: false))
        for style in [AvatarStyle.animation, .image] {
            let previous = picture.revision
            model.reply = ["style": style.rawValue, "revision": previous + 1, "image": image.base64EncodedString()]
            try await picture.change(.style(style), using: model)
            precondition(Set(model.sent.keys) == ["style", "revision"])
            precondition(model.sent["style"] as? String == style.rawValue && model.sent["revision"] as? Int == previous)
            precondition(picture.style == style && picture.image != nil && picture.history.isEmpty)
        }
    }

    private static func checkCharacters() async throws {
        let model = Controller()
        let picture = NexPicture(privacy: model.privacy)
        picture.apply(AvatarSnapshot(revision: 0, style: nil, image: nil, character: nil, history: [], more: false))
        let character = ["form": "rabbit", "badge": "moon", "detail": "glasses", "outfit": "cape",
                         "coat": "#C8A2C8", "accent": "#FFD700", "finish": "soft"]
        model.reply = ["character": character]
        let draft = try await picture.preview("A lilac rabbit", mode: .animation, using: model)
        precondition(model.sent["character_prompt"] as? String == "A lilac rabbit")
        precondition(draft.character?.form == .rabbit && picture.character == nil)
        var edited = draft.character!
        edited.finish = .glow
        let glowing = character.merging(["finish": "glow"]) { _, new in new }
        model.reply = ["character": glowing, "style": "animation", "revision": 4]
        try await picture.change(.character(edited), using: model)
        precondition(picture.style == .animation && picture.character == edited)
        precondition((model.sent["character"] as? [String: String])?["finish"] == "glow")
        model.reply = ["character": glowing, "style": "image", "revision": 5]
        try await picture.change(.style(.image), using: model)
        precondition(model.sent["style"] as? String == "image" && picture.style == .image)
        model.reply = ["previews": [["style": "original", "image": "AQID"]]]
        let portraits = try await picture.preview("An otter", mode: .image, using: model)
        precondition(model.sent["prompt"] as? String == "An otter" && portraits.previews?.count == 1)
        precondition(picture.character == edited)
        model.reply = ["style": "animation", "revision": 6]
        try await picture.change(.character(nil), using: model)
        precondition(model.sent["character"] is NSNull)
        precondition(picture.style == .animation && picture.character == nil)
        picture.apply(AvatarSnapshot(revision: 7, style: .animation, image: nil, character: edited, history: [], more: false))
        precondition(picture.character == edited)
        model.disconnect = true
        do {
            _ = try await picture.preview("A red fox", mode: .animation, using: model)
            preconditionFailure("A draft returned after disconnect")
        } catch is CancellationError {}
        precondition(picture.character == nil && picture.revision == -1)
    }
}

// Match the existing picture transport without opening a real workspace.
enum LiveConversation { enum State { case connecting, listening, thinking, speaking, unrecognized } }
enum NexError: Error { case connection(String) }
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

    var sent: [String: Any] = [:]
    var reply: [String: Any] = [:]
    var disconnect = false

    func get<T: Decodable>(_ path: String, query: [URLQueryItem] = []) async throws -> T {
        requests += 1
        return try response()
    }

    func send<T: Decodable, Body: Encodable>(_ path: String, method: String, body: Body,
                                           timeout: Double = 12) async throws -> T {
        requests += 1
        precondition(path == "/v1/workspace/studio/picture" && method == "PUT")
        if reject { throw CancellationError() }
        if disconnect { privacy.connected = false }
        sent = try JSONSerialization.jsonObject(with: JSONEncoder().encode(body)) as! [String: Any]
        return try response()
    }

    private func response<T: Decodable>() throws -> T {
        let data = reply.merging(["history": [], "more": false] as [String: Any]) { original, _ in original }
        return try JSONDecoder().decode(T.self, from: JSONSerialization.data(withJSONObject: data))
    }
}
