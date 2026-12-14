import Foundation

struct PageWebSource: Hashable {
    let html: String
    let css: String
    let javascript: String
    let preview: Bool
}

struct PageWebSnapshot: Equatable {
    let data: String
    let state: String

    var isValid: Bool {
        PageWebBridge.validate(data, bytes: 2 * 1024 * 1024, object: true)
            && PageWebBridge.validate(state, bytes: 256 * 1024, object: false)
    }
}

enum PageWebBridge {
    enum Request: Equatable {
        case boot
        case ready
        case diagnostic(String)
        case save(String)
        case action(String, String)
    }

    static let name = "nexPage"

    static func validate(_ text: String, bytes: Int, object: Bool) -> Bool {
        guard text.utf8.count <= bytes,
              let value = try? JSONSerialization.jsonObject(with: Data(text.utf8), options: .fragmentsAllowed)
        else { return false }
        return !object || value is [String: Any]
    }

    static func request(_ body: Any, preview: Bool) -> Request? {
        guard let fields = body as? [String: String], let kind = fields["kind"] else { return nil }
        switch kind {
        case "boot" where fields.count == 1: return .boot
        case "ready" where fields.count == 1: return .ready
        case "diagnostic":
            guard fields.count == 2, let text = fields["text"], !text.isEmpty, text.utf8.count <= 2048
            else { return nil }
            return .diagnostic(text)
        case "save":
            guard !preview, fields.count == 2, let json = fields["json"],
                  validate(json, bytes: 256 * 1024, object: false) else { return nil }
            return .save(json)
        case "action":
            guard !preview, fields.count == 3, let id = fields["id"], id.utf8.count <= 40,
                  id.wholeMatch(of: #/[a-z][a-z0-9_]{0,39}/#) != nil, let json = fields["json"],
                  validate(json, bytes: 16 * 1024, object: true) else { return nil }
            return .action(id, json)
        default: return nil
        }
    }
}
