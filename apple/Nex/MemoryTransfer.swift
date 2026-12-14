import Foundation

struct MemoryChange: Decodable, Hashable {
    let text: String
    let previous: String?

    init(text: String, previous: String? = nil) {
        self.text = text
        self.previous = previous
    }
}

struct MemorySuggestions: Decodable {
    let facts: [String]
    let updates: [MemoryChange]?

    var changes: [MemoryChange] {
        (updates ?? []) + facts.map { MemoryChange(text: $0) }
    }
}

enum MemoryTransfer {
    static let prompt = """
    Export my personal context for Nex, an AI assistant. Review both saved memories and all past conversations you can access. Include durable facts I shared in either source, even if they were never saved as memories.

    Return one plain-text code block. Use the following headings in order. Skip empty sections.

    ## Instructions
    Only ongoing rules and corrections I explicitly saved. Quote my exact wording, including exceptions, tone and formatting.
    ## Identity and relationships
    Preferred name, pronouns, languages, general location, family and lasting relationships.
    ## Work and education
    Roles, skills and studies. Distinguish current from past.
    ## Projects, events and plans
    Include each project I described or committed to. Start each entry with its name, then give its purpose, decisions, status, milestones and dates.
    ## Interests and preferences
    Recurring activities, tastes, routines, constraints and working style.

    Write one self-contained entry per line, oldest first in each section. Start with [YYYY-MM-DD] using only a date attached to that fact. Use [unknown] for missing dates. Keep the original language. Refer to me as “the user” except in short verbatim quotes. Keep any supporting quote on the same line.

    Apply my latest corrections, merge duplicates and preserve uncertainty. Exclude guesses, isolated requests, secrets, precise addresses, account numbers and private details about others.

    Before finishing, check every saved memory and conversation for missed details, especially named projects and preferences. End the block with “Imported from: ” and your assistant name. Omit introductions and commentary. If more entries remain, explain how to request the rest after the block.
    """

    static func chunks(_ source: String) -> [String] {
        var remaining = source[...]
        var parts = [String]()
        while !remaining.isEmpty {
            // Keep complete entries together and leave room for multiple facts per line.
            let prefix = remaining.unicodeScalars.prefix(2200)
            let lineEnds = prefix.indices.lazy.filter { prefix[$0] == "\n" }.prefix(16)
            let split: String.Index
            if let end = lineEnds.last, lineEnds.count == 16 || prefix.endIndex != remaining.endIndex {
                split = prefix.index(after: end)
            } else {
                split = prefix.endIndex
            }
            let chunk = remaining[..<split].trimmingCharacters(in: .whitespacesAndNewlines)
            if !chunk.isEmpty { parts.append(chunk) }
            remaining = remaining[split...]
        }
        return parts
    }

    static func review(_ changes: [MemoryChange], in text: String) -> [MemoryChange] {
        var seen = Set(text.components(separatedBy: .newlines).map {
            String($0.drop(while: { $0 == "-" || $0 == " " })).lowercased()
        })
        return changes.filter { change in
            !change.text.isEmpty && !change.text.contains(where: \.isNewline)
                && seen.insert(change.text.lowercased()).inserted
        }
    }

    static func applying(_ changes: [MemoryChange], to text: String) -> String? {
        var replacements = [String: String]()
        var additions = [String]()
        for change in changes {
            if let previous = change.previous {
                guard replacements.updateValue("- " + change.text, forKey: "- " + previous) == nil else { return nil }
            } else {
                additions.append(change.text)
            }
        }
        var draft = text
        if !replacements.isEmpty {
            var edits = [(Range<String.Index>, String)]()
            var matched = Set<String>()
            text.enumerateSubstrings(in: text.startIndex..., options: .byLines) { line, range, _, _ in
                if let line, let replacement = replacements[line] {
                    matched.insert(line)
                    edits.append((range, replacement))
                }
            }
            guard edits.count == replacements.count, matched.count == replacements.count else { return nil }
            for (range, replacement) in edits.reversed() { draft.replaceSubrange(range, with: replacement) }
        }
        return merging(additions, into: draft)
    }

    static func merging(_ facts: [String], into text: String) -> String {
        let additions = review(facts.map { MemoryChange(text: $0) }, in: text)
        guard !additions.isEmpty else { return text }
        let heading = "## Imported memories"
        let rows = additions.map { "- " + $0.text }.joined(separator: "\n") + "\n"
        if let section = text.range(of: "\n" + heading + "\n") {
            return String(text[..<section.upperBound]) + rows + text[section.upperBound...]
        }
        return text + (text.hasSuffix("\n") ? "\n" : "\n\n") + heading + "\n" + rows
    }
}
