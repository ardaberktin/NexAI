import Combine
import Foundation

@MainActor
final class CameraUploads: ObservableObject {
    @Published private(set) var pending = 0
    @Published private(set) var rejected = 0
    @Published private(set) var error: String?
    private var worker: Task<Void, Never>?
    private var maintenance: Task<Void, Never>?
    private var queue: CameraQueue?
    private weak var api: NexAPI?
    private var key: String?
    private var requested = false
    var retention = 24 {
        didSet { if let key { UserDefaults.standard.set(retention, forKey: key) } }
    }

    func bind(_ connection: NexAPI?, spool: Spool, scope: String?) {
        worker?.cancel()
        worker = nil
        maintenance?.cancel()
        maintenance = nil
        pending = 0
        rejected = 0
        error = nil
        requested = false
        if let queue { Task { await queue.close() } }
        queue = nil
        api = connection
        key = scope.map { "nex.camera.retention." + $0 }
        retention = key.flatMap { UserDefaults.standard.object(forKey: $0) } as? Int ?? 24
        guard let scope, connection != nil else { return }
        queue = CameraQueue(spool: spool, scope: scope)
        sync()
    }

    func prepare() async throws {
        guard let queue else { throw CancellationError() }
        try await queue.prepare()
    }

    func enqueue(_ segment: CameraSegment) async -> String? {
        guard let queue else { return nil }
        do {
            try await queue.enqueue(segment)
            if self.queue === queue { sync() }
            return nil
        } catch {
            guard self.queue === queue else { return nil }
            self.error = error.localizedDescription
            return error.localizedDescription
        }
    }

    private func scheduleExpiry() {
        guard rejected > 0, maintenance == nil else { return }
        maintenance = Task { [weak self] in
            do { try await Task.sleep(for: .seconds(60)) } catch { return }
            self?.maintenance = nil
            self?.sync()
        }
    }

    private func sync() {
        guard let queue, let api else { return }
        requested = true
        guard worker == nil else { return }
        worker = Task {
            defer { if self.queue === queue { self.worker = nil } }
            repeat {
                requested = false
                do {
                    let counts = try await queue.pending(retention: retention)
                    guard !Task.isCancelled else { return }
                    pending = counts.ready
                    rejected = counts.rejected
                    scheduleExpiry()
                    if pending > 0 {
                        try await queue.uploadNext(to: api, retention: retention)
                        guard !Task.isCancelled else { return }
                        requested = true
                    }
                    error = nil
                } catch {
                    guard !Task.isCancelled else { return }
                    self.error = "Private video is queued. Retrying the upload."
                    do { try await Task.sleep(for: .seconds(20)) } catch { return }
                    requested = true
                }
            } while requested && !Task.isCancelled
        }
    }
}
