import SwiftUI

enum WebLookup {
    /// Only offer external navigation for the public source URLs returned by the archive.
    static func website(_ value: String) -> URL? {
        guard let url = URL(string: value, encodingInvalidCharacters: false),
              url.scheme?.lowercased() == "https", url.user() == nil, url.password() == nil,
              url.port == nil || url.port == 443, let host = url.host()?.lowercased(),
              host.wholeMatch(of: #/(?:[a-z0-9-]+\.)+[a-z][a-z0-9-]*/#) != nil else { return nil }
        let local = [".local", ".localhost", ".internal", ".lan", ".home", ".ts.net", ".onion", ".arpa", ".test"]
        return local.contains(where: host.hasSuffix) ? nil : url
    }

    /// Keep the original one-based citation labels while showing referenced pages first.
    static func sourceIndices(in text: String, count: Int) -> [Int] {
        let indices = 0..<count
        var seen: Set<Int> = []
        let cited = text.matches(of: #/\[([0-9]{1,3})\]/#).compactMap { match -> Int? in
            guard let number = Int(match.1), indices.contains(number - 1),
                  seen.insert(number - 1).inserted else { return nil }
            return number - 1
        }
        return cited + indices.filter { !seen.contains($0) }
    }
}

struct WebPageContent: View {
    let item: MemoryItem
    let loading: Bool
    let read: (Int?) -> Void

    var body: some View {
        if let title = item.webTitle {
            Text(title).font(.headline)
        }
        if let url = item.webUrl {
            Text(url)
                .font(.caption)
                .foregroundStyle(.secondary)
                .textSelection(.enabled)
            if let destination = WebLookup.website(url) {
                Link(destination: destination) {
                    Label("Open website", systemImage: "arrow.up.right.square")
                }
            }
        }
        Text(item.text).textSelection(.enabled)
        Button(loading ? "Reading…" : "Read current page", systemImage: "arrow.clockwise") { read(nil) }
            .disabled(loading)
        if let links = item.webLinks, !links.isEmpty {
            Divider()
            Text("Links on this page").font(.headline)
            ForEach(Array(links.enumerated()), id: \.offset) { index, link in
                Button(link.title, systemImage: "arrow.right") { read(index) }
                    .disabled(loading)
            }
        }
    }
}
