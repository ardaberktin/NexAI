import Foundation

struct SavedAvatar: Decodable, Identifiable {
    let id: String
    let image: Data?
    let character: AvatarCharacter?
    let saved: TimeInterval
}

struct AvatarSnapshot: Decodable {
    let revision: Int
    let style: AvatarStyle?
    let image: Data?
    let character: AvatarCharacter?
    let history: [SavedAvatar]
    let more: Bool
}

struct AvatarPreviews: Decodable {
    let character: AvatarCharacter?
    let previews: [Portrait]?

    struct Portrait: Decodable, Identifiable {
        let style: String
        let image: Data
        var id: String { style }
    }
}

enum AvatarEdit {
    case image(Data?), character(AvatarCharacter?), style(AvatarStyle), restore(String), delete(String)

    struct Request: Encodable {
        let revision: Int
        let edit: AvatarEdit

        enum Keys: CodingKey { case revision, image, reset, character, style, restore, delete }

        func encode(to encoder: Encoder) throws {
            var values = encoder.container(keyedBy: Keys.self)
            try values.encode(revision, forKey: .revision)
            switch edit {
            case .image(let image?):
                try values.encode(image, forKey: .image)
            case .image(nil):
                try values.encode(true, forKey: .reset)
            case .character(let design):
                try values.encode(design, forKey: .character)
            case .style(let style):
                try values.encode(style, forKey: .style)
            case .restore(let id):
                try values.encode(id, forKey: .restore)
            case .delete(let id):
                try values.encode(id, forKey: .delete)
            }
        }
    }
}
