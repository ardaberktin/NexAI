import SwiftUI

struct AvatarCharacter: Codable, Equatable {
    enum Form: String, Codable, CaseIterable { case cat, fox, bear, rabbit, dog, owl, dragon, robot, alien, penguin }
    enum Badge: String, Codable, CaseIterable { case star, moon, heart, leaf, bolt, crown, flower, none }
    enum Detail: String, Codable, CaseIterable { case glasses, whiskers, stripes, freckles, headphones, none }
    enum Outfit: String, Codable, CaseIterable { case scarf, bow, cape, jacket }
    enum Finish: String, Codable, CaseIterable { case soft, comic, glow }

    let form: Form
    let badge: Badge
    let detail: Detail
    let outfit: Outfit
    let coat: String
    let accent: String
    var finish: Finish
}

/// Derive the line art and shading colors from the two model-selected colors.
struct AvatarPalette {
    var coat = Color(red: 0.08, green: 0.38, blue: 0.37)
    var shine = Color(red: 0.51, green: 0.94, blue: 0.80)
    var trim = Color(red: 1, green: 0.73, blue: 0.24)
    var accent = Color(red: 0.9, green: 0.27, blue: 0.17)
    var shadow = AvatarDrawing.ink

    init(_ character: AvatarCharacter?) {
        guard let character else { return }
        coat = Self.color(character.coat)
        shine = Self.color(character.coat, tint: 0.65)
        shadow = Self.color(character.coat, tint: -0.52)
        accent = Self.color(character.accent)
        trim = Self.color(character.accent, tint: 0.52)
    }

    private static func color(_ hex: String, tint: Double = 0) -> Color {
        let rgb = Int(hex.dropFirst(), radix: 16) ?? 0
        func channel(_ shift: Int) -> Double {
            let value = Double((rgb >> shift) & 255) / 255
            return value * (1 - abs(tint)) + max(0, tint)
        }
        return Color(red: channel(16), green: channel(8), blue: channel(0))
    }
}
