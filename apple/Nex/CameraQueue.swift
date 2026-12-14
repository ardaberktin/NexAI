import CryptoKit
import Foundation
import Security

/// Each workspace has its own Keychain key. A closed segment, including all
/// identifiers and timing, is authenticated and encrypted before touching disk.
enum CameraKey {
    private static func query(_ scope: String) -> [String: Any] {
        [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: "com.ardaberktin.nex.camera-queue",
            kSecAttrAccount as String: scope
        ]
    }

    static func get(_ scope: String, create: Bool) throws -> SymmetricKey {
        var lookup = query(scope)
        lookup[kSecReturnData as String] = true
        var result: CFTypeRef?
        let status = SecItemCopyMatching(lookup as CFDictionary, &result)
        if status == errSecSuccess, let data = result as? Data, data.count == 32 {
            return SymmetricKey(data: data)
        }
        guard status == errSecItemNotFound, create else {
            throw NexError.capture("The private camera queue key is unavailable.")
        }
        var entry = query(scope)
        let key = SymmetricKey(size: .bits256)
        entry[kSecValueData as String] = key.withUnsafeBytes { Data($0) }
        #if os(iOS)
        entry[kSecAttrAccessible as String] = kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly
        #endif
        guard SecItemAdd(entry as CFDictionary, nil) == errSecSuccess else {
            throw NexError.capture("Couldn’t save the camera queue key in Keychain.")
        }
        return key
    }

    static func remove(_ scope: String) throws {
        let result = SecItemDelete(query(scope) as CFDictionary)
        guard result == errSecSuccess || result == errSecItemNotFound else {
            throw NexError.capture("Couldn’t remove the private camera queue key.")
        }
    }
}

struct CameraStore {
    let directory: URL
    let key: SymmetricKey
    var limit = 512 * 1_024 * 1_024

    var files: [URL] {
        get throws {
            let urls = try FileManager.default.contentsOfDirectory(at: directory,
                                      includingPropertiesForKeys: [.fileSizeKey, .creationDateKey])
            return urls.filter { $0.pathExtension == "sealed" }.sorted {
                let first = try? $0.resourceValues(forKeys: [.creationDateKey]).creationDate
                let second = try? $1.resourceValues(forKeys: [.creationDateKey]).creationDate
                return first ?? .distantPast < second ?? .distantPast
            }
        }
    }

    private var rejected: [URL] {
        get throws {
            try FileManager.default.contentsOfDirectory(at: directory, includingPropertiesForKeys: [.contentModificationDateKey, .fileSizeKey])
                .filter { $0.pathExtension == "rejected" }
        }
    }

    // Keep the authenticated ciphertext and original capture date. Rejections
    // after a device credential change must never block the next session.
    func reject(_ url: URL, captured: Date? = nil) throws {
        if let captured {
            try FileManager.default.setAttributes([.modificationDate: captured], ofItemAtPath: url.path)
        }
        try FileManager.default.moveItem(at: url, to: url.deletingPathExtension().appendingPathExtension("rejected"))
    }

    func pruneRejected(retention: Int, now: Date = .now) throws -> Int {
        let cutoff = now.addingTimeInterval(-Double(retention) * 3_600)
        var remaining = 0
        for url in try rejected {
            let modified = try url.resourceValues(forKeys: [.contentModificationDateKey]).contentModificationDate
            if let modified, modified <= cutoff {
                try FileManager.default.removeItem(at: url)
            } else { remaining += 1 }
        }
        return remaining
    }

    func save(_ segment: CameraSegment) throws {
        guard UUID(uuidString: segment.id) != nil, !segment.video.isEmpty,
              segment.video.count <= 12 * 1_024 * 1_024 else {
            throw NexError.capture("Invalid video segment size or identifier.")
        }
        let data = try PropertyListEncoder().encode(segment)
        let url = directory.appending(path: segment.id + ".sealed")
        let box = try AES.GCM.seal(data, using: key, authenticating: Data(url.lastPathComponent.utf8))
        guard let encrypted = box.combined else { throw NexError.capture("Video encryption failed.") }
        let used = try (files + rejected).reduce(0) {
            try $0 + ($1.resourceValues(forKeys: [.fileSizeKey]).fileSize ?? 0)
        }
        let free = try FileManager.default.attributesOfFileSystem(forPath: directory.path)[.systemFreeSize] as? NSNumber
        guard used + encrypted.count <= limit, (free?.int64Value ?? 0) > 512 * 1_024 * 1_024 else {
            throw NexError.capture("Camera stopped. Free disk space or let queued video finish uploading.")
        }
        #if os(iOS)
        try encrypted.write(to: url, options: [.atomic, .completeFileProtection])
        #else
        try encrypted.write(to: url, options: .atomic)
        #endif
        try FileManager.default.setAttributes([.posixPermissions: 0o600], ofItemAtPath: url.path)
    }

    func open(_ url: URL) throws -> CameraSegment {
        let box = try AES.GCM.SealedBox(combined: Data(contentsOf: url))
        let original = url.deletingPathExtension().appendingPathExtension("sealed")
        let data = try AES.GCM.open(box, using: key, authenticating: Data(original.lastPathComponent.utf8))
        return try PropertyListDecoder().decode(CameraSegment.self, from: data)
    }
}

actor CameraQueue {
    private let directory: URL
    private let scope: String
    private var store: CameraStore?
    private var closed = false

    init(spool: Spool, scope: String) {
        directory = spool.directory.appending(path: "camera", directoryHint: .isDirectory)
        self.scope = scope
    }

    func close() {
        closed = true
        store = nil
    }

    func prepare() throws {
        guard !closed else { throw CancellationError() }
        guard store == nil else { return }
        let folder = try Spool(directory: directory)
        let empty = try folder.fm.contentsOfDirectory(atPath: directory.path).isEmpty
        let key = try CameraKey.get(scope, create: empty)
        store = CameraStore(directory: directory, key: key)
    }

    func enqueue(_ segment: CameraSegment) throws {
        guard !closed, let store else { throw CancellationError() }
        try store.save(segment)
    }

    func pending(retention: Int) throws -> (ready: Int, rejected: Int) {
        guard !closed, FileManager.default.fileExists(atPath: directory.path) else { return (0, 0) }
        try prepare()
        guard let store else { return (0, 0) }
        return try (store.files.count, store.pruneRejected(retention: retention))
    }

    func uploadNext(to api: NexAPI, retention: Int) async throws {
        guard !closed, let store, let url = try store.files.first else { return }
        let segment: CameraSegment
        do { segment = try store.open(url) }
        catch is CryptoKitError { return try store.reject(url) }
        catch is DecodingError { return try store.reject(url) }
        let start = try Date.ISO8601FormatStyle(includingFractionalSeconds: true).parse(segment.observed)
        if Date.now.timeIntervalSince(start) < Double(retention) * 3_600 {
            try Task.checkCancellation()
            do {
                let result: CameraResponse = try await api.send("/v1/vision/segments", method: "PUT",
                                                                body: segment, timeout: 60)
                try result.validate()
            } catch NexError.api(let status, _) where [403, 409, 413, 415, 422].contains(status) {
                guard !closed else { return }
                return try store.reject(url, captured: start)
            }
        }
        guard !closed else { return }
        try FileManager.default.removeItem(at: url)
    }
}
