import LanguageDetector

/// Select an installed Nex voice for older messages whose archive has no reply language.
@MainActor
public enum SpokenLanguage {
    private static let detector = try? LanguageDetector(languages: ["en", "tr"])

    public static func forReadAloud(_ text: String, replyLanguage: String?, preference: String) -> String {
        if let replyLanguage, ["en", "tr"].contains(replyLanguage) { return replyLanguage }
        if ["en", "tr"].contains(preference) { return preference }
        guard let scores = try? detector?.evaluate(text: String(text.prefix(1_000))),
              scores.count == 2, scores[0].1.isFinite, scores[0].1 > scores[1].1 else { return "en" }
        return scores[0].0
    }
}
