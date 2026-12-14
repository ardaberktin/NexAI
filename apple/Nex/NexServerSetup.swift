import Foundation

/// Resolve a trusted server address before asking for credentials. Only the pinned
/// endpoint can offer an owner claim, and the server rechecks authorization on POST.
struct NexServerSetup {
    let server: NexServerLink
    let displayName: String
    let storage: String?

    private struct Discovery: Decodable { let serverLink: String }
    private struct Status: Decodable {
        let canCreateOwner: Bool
        let storage: String?
    }

    typealias Lookup = (URL, String?) async throws -> Data

    static func resolve(_ input: String, fetch: Lookup = request) async throws -> Self {
        let value = input.trimmingCharacters(in: .whitespacesAndNewlines)
        let decoder = JSONDecoder()
        decoder.keyDecodingStrategy = .convertFromSnakeCase
        let link: NexServerLink
        let displayName: String
        if let direct = try? NexServerLink(value) {
            link = direct
            displayName = direct.address.host ?? direct.address.absoluteString
        } else {
            guard let endpoint = discoveryURL(value), let host = endpoint.host else {
                throw NexError.connection("Paste your Nex link or enter your server’s full .ts.net name.")
            }
            let details = try await fetch(endpoint, nil)
            let result = try decoder.decode(Discovery.self, from: details)
            link = try NexServerLink(result.serverLink)
            guard link.setup == nil else { throw NexError.connection("Unexpected one-time setup link.") }
            displayName = host
        }

        let status: Status?
        do {
            let data = try await fetch(link.address.appending(path: "v2/auth/setup-status"), link.pin)
            status = try decoder.decode(Status.self, from: data)
        } catch NexError.api(let code, _) where [401, 403, 404, 405].contains(code) {
            // Older Nex versions may treat this endpoint as a signed-in route.
            status = nil
        }
        if link.setup == nil, status?.canCreateOwner == false, status?.storage == "unmanaged" {
            throw NexError.connection("This server needs encrypted storage before owner setup. Check the server’s storage settings.")
        }
        let server = status?.canCreateOwner == true ? link.forOwnerCreation() : link
        return Self(server: server, displayName: displayName, storage: status?.storage)
    }

    static func discoveryURL(_ value: String) -> URL? {
        let source = value.contains("://") ? value : "https://" + value
        guard var parts = URLComponents(string: source), parts.scheme == "https",
              parts.port == nil || parts.port == 8765, parts.user == nil, parts.password == nil,
              parts.fragment == nil, parts.query == nil, ["", "/", "/setup", "/setup/"].contains(parts.percentEncodedPath),
              let host = parts.host?.lowercased(), host.hasSuffix(".ts.net"), host.utf8.count <= 253,
              !source.contains("%"), !source.contains("\\") else { return nil }
        let labels = host.split(separator: ".", omittingEmptySubsequences: false)
        guard labels.count == 4, labels.allSatisfy({ label in
            (1...63).contains(label.utf8.count) && label.first != "-" && label.last != "-" &&
            label.utf8.allSatisfy { (97...122).contains($0) || (48...57).contains($0) || $0 == 45 }
        }) else { return nil }
        parts.port = 8765
        parts.path = "/setup/status"
        return parts.url
    }

    static func request(_ url: URL, pin: String?) async throws -> Data {
        let session: URLSession
        if let pin {
            session = try NexAPI.pinnedSession(base: url, pin: pin)
        } else {
            let config = URLSessionConfiguration.ephemeral
            config.httpShouldSetCookies = false
            config.urlCredentialStorage = nil
            config.connectionProxyDictionary = [:]
            config.urlCache = nil
            session = URLSession(configuration: config, delegate: DiscoveryDelegate(), delegateQueue: nil)
        }
        defer { session.invalidateAndCancel() }
        let lookup = URLRequest(url: url, cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: 8)
        let (bytes, response) = try await NexAPI.stream(lookup, using: session)
        var data = Data()
        for try await byte in bytes {
            guard data.count < 4096 else { throw URLError(.dataLengthExceedsMaximum) }
            data.append(byte)
        }
        try NexAPI.validate(response, data: data)
        return data
    }
}

/// A setup hostname must pass system TLS verification. No redirects or credential requests.
private final class DiscoveryDelegate: NSObject, URLSessionTaskDelegate {
    func urlSession(
        _ session: URLSession, task: URLSessionTask, willPerformHTTPRedirection response: HTTPURLResponse,
        newRequest request: URLRequest, completionHandler: @escaping @Sendable (URLRequest?) -> Void
    ) {
        completionHandler(nil)
    }

    func urlSession(
        _ session: URLSession, task: URLSessionTask, didReceive challenge: URLAuthenticationChallenge,
        completionHandler: @escaping @Sendable (URLSession.AuthChallengeDisposition, URLCredential?) -> Void
    ) {
        let trust = challenge.protectionSpace.authenticationMethod == NSURLAuthenticationMethodServerTrust
        completionHandler(trust ? .performDefaultHandling : .cancelAuthenticationChallenge, nil)
    }
}
