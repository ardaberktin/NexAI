import Combine
import Foundation

/// Enrollment may borrow an existing local observation, but never starts a
/// recording lease, sends activity frames or stops a camera started by the user.
@MainActor
final class FaceEnrollmentCamera: ObservableObject {
    @Published private(set) var feed: CameraPreviewFeed?
    @Published private(set) var issue: String?
    @Published private(set) var ready = false

    private let previews: CameraPreviews
    private let capture: FacePreviewCapture
    private var owned: CameraSession?
    private var sample: CameraFrame?
    private var timeout: Task<Void, Never>?

    init(previews: CameraPreviews, capture: FacePreviewCapture) {
        self.previews = previews
        self.capture = capture
    }

    func select(_ source: CameraSource, observing: CameraSession?) {
        stop()
        guard !source.server else { return }
        if let observing {
            guard observing.mode == .observe, observing.source.deviceID == source.deviceID,
                  let existing = previews[observing.source], existing.session.id == observing.id else {
                issue = "This camera is busy. Choose another camera or try again."
                return
            }
            feed = existing
        } else {
            let session = CameraSession(source: source, mode: .observe, id: UUID().uuidString)
            guard let preview = previews.start(session) else { return }
            owned = session
            feed = preview
            capture.startPreview(session, feed: preview) { [weak self] event in
                Task { @MainActor in self?.receive(event, from: session) }
            }
        }
        watchForFrames()
    }

    private func watchForFrames() {
        timeout?.cancel()
        timeout = Task { [weak self] in
            do { try await Task.sleep(for: .seconds(10)) } catch { return }
            self?.fail("No camera image arrived. Check the camera or choose another one.")
        }
    }

    func receive(_ event: CameraStream.Event, from session: CameraSession) {
        guard feed?.session.id == session.id else { return }
        switch event {
        case .failure(let message):
            fail(message)
        case .frame(let frame):
            guard previews[session.source] === feed else { return }
            watchForFrames()
            sample = frame
            if !ready { ready = true }
        }
    }

    func jpeg(now: Date = .now) throws -> Data {
        guard let feed, previews[feed.session.source] === feed, let sample,
              (0..<2).contains(now.timeIntervalSince(sample.observed)) else {
            throw NexError.capture("Wait for a fresh camera image and try again.")
        }
        return sample.jpeg
    }

    func interrupt() {
        if feed != nil { fail("The camera stopped. Try again to restart the preview.") }
    }

    func stop() {
        timeout?.cancel()
        timeout = nil
        if let owned {
            previews.stop(owned)
            capture.stop(owned.id)
        }
        owned = nil
        feed = nil
        sample = nil
        ready = false
        issue = nil
    }

    private func fail(_ message: String) {
        stop()
        issue = message
    }
}

protocol FacePreviewCapture {
    func startPreview(_ session: CameraSession, feed: CameraPreviewFeed, event: @escaping CameraStream.Notify)
    func stop(_ id: String)
}

extension CameraCapture: FacePreviewCapture {
    func startPreview(_ session: CameraSession, feed: CameraPreviewFeed, event: @escaping CameraStream.Notify) {
        start(session, preview: feed, event: event)
    }
}
