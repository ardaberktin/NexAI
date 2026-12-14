import Foundation

enum MemoryTransfer {
    static func chunks(_ source: String) -> [String] {
        var remaining = source[...]
        var parts = [String]()
        while !remaining.isEmpty {
            let prefix = remaining.unicodeScalars.prefix(2200)
            let limit = prefix.endIndex
            let split = limit == remaining.endIndex ? limit :
                (prefix.lastIndex(of: "\n").map { remaining.unicodeScalars.index(after: $0) } ?? limit)
            let chunk = remaining[..<split].trimmingCharacters(in: .whitespacesAndNewlines)
            if !chunk.isEmpty { parts.append(chunk) }
            remaining = remaining[split...]
        }
        return parts
    }

    static func newFacts(_ facts: [String], in text: String) -> [String] {
        var existing = Set(text.components(separatedBy: .newlines).map {
            String($0.drop(while: { $0 == "-" || $0 == " " })).lowercased()
        })
        return facts.filter { !$0.isEmpty && existing.insert($0.lowercased()).inserted }
    }

    static func merging(_ facts: [String], into text: String) -> String {
        let additions = newFacts(facts, in: text)
        guard !additions.isEmpty else { return text }
        let heading = "## Imported memories"
        let rows = additions.map { "- " + $0 }.joined(separator: "\n") + "\n"
        if let section = text.range(of: "\n" + heading + "\n") {
            return String(text[..<section.upperBound]) + rows + text[section.upperBound...]
        }
        return text + (text.hasSuffix("\n") ? "\n" : "\n\n") + heading + "\n" + rows
    }
}
