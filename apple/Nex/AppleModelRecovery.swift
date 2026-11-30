import AVFoundation
import Foundation

enum AppleModelRecovery {
    static let preferenceKey = "allowAppleOnDeviceModelRecovery"

    static func isEnabled(in defaults: UserDefaults = .standard) -> Bool {
        defaults.bool(forKey: preferenceKey)
    }

    static func voice(for language: String?) -> AVSpeechSynthesisVoice? {
        let requested = language ?? AVSpeechSynthesisVoice.currentLanguageCode()
        let preferred = ["en": "en-US", "tr": "tr-TR"][requested] ?? requested
        let base = preferred.split(separator: "-").first
        let voices = AVSpeechSynthesisVoice.speechVoices().filter {
            $0.identifier.hasPrefix("com.apple.") && $0.language.split(separator: "-").first == base
        }
        return voices.sorted {
            if $0.quality != $1.quality { return $0.quality.rawValue > $1.quality.rawValue }
            if ($0.language == preferred) != ($1.language == preferred) { return $0.language == preferred }
            return $0.identifier < $1.identifier
        }.first
    }
}
