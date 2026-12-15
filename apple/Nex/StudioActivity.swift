import Foundation

struct StudioActivity: Decodable {
    static let path = "/v1/workspace/studio/activity"

    let cursor: String
    let unchanged: Bool?
    let id: String?
    let kind: String?
    let total: Int?
    let checked: Int?
    let opened: Int?
    let host: String?
    let frame: Data?
    let controlled: Bool?
    let mine: Bool?
    let finished: Bool?
    let interactive: Bool?
    let phase: String?
    let inputError: String?

    var occupied: Bool { controlled == true && mine != true }
    var renewsControl: Bool { interactive == true && mine == true && finished != true }

    func command(_ action: BrowserAction) -> BrowserCommand? {
        guard kind == "browser", let id, frame != nil, finished != true, !occupied else { return nil }
        var command = BrowserCommand(id: id, action: action.name)
        switch action {
        case .tap(let point):
            guard (0...1).contains(point.x), (0...1).contains(point.y) else { return nil }
            command.x = point.x
            command.y = point.y
        case .scroll(let delta):
            command.delta = min(2, max(-2, delta))
        case .type(let text):
            guard renewsControl, BrowserCommand.validText(text) else { return nil }
            command.text = text
        case .enter, .renew:
            guard renewsControl else { return nil }
        case .stop:
            guard interactive == true else { return nil }
        case .back, .resume:
            guard mine == true else { return nil }
        case .take:
            guard mine != true else { return nil }
        }
        return command
    }
}

enum BrowserAction {
    case take, renew, resume, back, enter, stop
    case tap(CGPoint), scroll(Double), type(String)

    var name: String {
        switch self {
        case .take: "take"
        case .renew: "renew"
        case .resume: "resume"
        case .back: "back"
        case .enter: "enter"
        case .stop: "stop"
        case .tap: "tap"
        case .scroll: "scroll"
        case .type: "type"
        }
    }
}

struct BrowserCommand: Encodable, Equatable {
    let id: String
    let action: String
    var x: Double?
    var y: Double?
    var delta: Double?
    var text: String?

    static func validText(_ text: String) -> Bool {
        text.unicodeScalars.count <= 200 &&
            !text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty &&
            text.rangeOfCharacter(from: .controlCharacters.union(.newlines)) == nil
    }
}
