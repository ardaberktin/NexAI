import Foundation

/// The local hardware identifier survives renames and reconnects. Keep the last
/// name alongside it so a disconnected preference is still recognizable.
struct MicrophoneInput: Identifiable, Codable, Equatable {
    let id: String
    let name: String

    private static let key = "preferredMicrophone"

    static func load(from defaults: UserDefaults = .standard) -> Self? {
        guard let data = defaults.data(forKey: key) else { return nil }
        return try? JSONDecoder().decode(Self.self, from: data)
    }

    static func save(_ input: Self?, to defaults: UserDefaults = .standard) {
        if let input {
            defaults.set(try? JSONEncoder().encode(input), forKey: key)
        } else {
            defaults.removeObject(forKey: key)
        }
    }
}

struct MicrophoneChoices {
    let inputs: [MicrophoneInput]
    let preferred: MicrophoneInput?
    let active: MicrophoneInput?

    var availablePreference: MicrophoneInput? {
        inputs.first { $0.id == preferred?.id }
    }

    var unavailable: Bool { preferred != nil && availablePreference == nil }

    var usingAnotherInput: Bool {
        preferred != nil && active != nil && preferred?.id != active?.id
    }

    func label(for input: MicrophoneInput) -> String {
        let matches = inputs.filter { $0.name == input.name }
        guard matches.count > 1, let index = matches.firstIndex(of: input) else { return input.name }
        return "\(input.name) (\(index + 1))"
    }
}
