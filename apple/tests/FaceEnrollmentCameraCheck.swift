import Foundation

/// Keep each callback so we can simulate a frame arriving after cancellation.
private final class FakeCapture: FacePreviewCapture {
    struct Stream {
        let session: CameraSession
        let feed: CameraPreviewFeed
        let notify: CameraStream.Notify

        @MainActor
        func send(_ event: CameraStream.Event) async {
            notify(event)
            await withCheckedContinuation { continuation in
                DispatchQueue.main.async { continuation.resume() }
            }
        }
    }

    private(set) var streams = [Stream]()
    private(set) var stopped = [String]()

    func startPreview(_ session: CameraSession, feed: CameraPreviewFeed, event: @escaping CameraStream.Notify) {
        precondition(session.mode == .observe && !session.source.server)
        streams.append(Stream(session: session, feed: feed, notify: event))
    }

    func stop(_ id: String) { stopped.append(id) }
}

@main
@MainActor
struct FaceEnrollmentCameraCheck {
    private let front = CameraSource(id: "front", name: "Front", deviceID: "local-1")
    private let back = CameraSource(id: "back", name: "Back", deviceID: "local-2")
    private let frame = CameraFrame(observed: Date(timeIntervalSince1970: 120), jpeg: Data([1]), send: false)
    private let previews = CameraPreviews()
    private let capture = FakeCapture()
    private let camera: FaceEnrollmentCamera

    private init() {
        camera = FaceEnrollmentCamera(previews: previews, capture: capture)
        previews.setBlocked(false, by: .workspace)
    }

    static func main() async {
        FaceEnrollmentCameraCheck().borrowObservation()
        FaceEnrollmentCameraCheck().rejectIncompatibleSources()
        await FaceEnrollmentCameraCheck().switchAndCancel()
        await FaceEnrollmentCameraCheck().blockAndFail()
        print("Face enrollment preview ownership, frame freshness, visibility and recovery passed.")
    }

    private func borrowObservation() {
        let session = CameraSession(source: front, mode: .observe, id: "observing")
        guard let feed = previews.start(session) else { preconditionFailure("Missing observation preview") }
        camera.select(front, observing: session)
        precondition(camera.feed === feed && !camera.ready && camera.issue == nil)
        camera.receive(.frame(frame), from: session)
        precondition(camera.ready && (try? camera.jpeg(now: frame.observed)) == frame.jpeg)
        precondition((try? camera.jpeg(now: frame.observed.addingTimeInterval(-1))) == nil)
        precondition((try? camera.jpeg(now: frame.observed.addingTimeInterval(2))) == nil)
        camera.stop()
        precondition(previews[front] === feed && camera.feed == nil && !camera.ready)

        camera.select(front, observing: session)
        camera.interrupt()
        precondition(camera.issue != nil && camera.feed == nil && previews[front] === feed)
        camera.select(front, observing: session)
        camera.receive(.failure("Disconnected"), from: session)
        precondition(camera.issue == "Disconnected" && previews[front] === feed)
        precondition(capture.streams.isEmpty && capture.stopped.isEmpty)
    }

    private func rejectIncompatibleSources() {
        camera.select(CameraSource(id: "remote", name: "Server", deviceID: nil), observing: nil)
        precondition(camera.feed == nil)
        let recording = CameraSession(source: front, mode: .record, id: "recording")
        let observing = CameraSession(source: back, mode: .observe, id: "observing")
        let recordingFeed = previews.start(recording)
        let otherFeed = previews.start(observing)
        let stale = CameraSession(source: back, mode: .observe, id: "previous")
        for (source, session) in [(front, recording), (front, observing), (back, stale)] {
            camera.select(source, observing: session)
            precondition(camera.feed == nil && camera.issue != nil)
        }
        precondition(previews[front] === recordingFeed && previews[back] === otherFeed)
        precondition(capture.streams.isEmpty && capture.stopped.isEmpty)
    }

    private func switchAndCancel() async {
        camera.select(front, observing: nil)
        let first = capture.streams[0]
        precondition(camera.feed === first.feed && previews[front] === first.feed)
        await first.send(.frame(frame))
        precondition(camera.ready)

        camera.select(back, observing: nil)
        let second = capture.streams[1]
        precondition(previews[front] == nil && capture.stopped == [first.session.id])
        await first.send(.frame(frame))
        await first.send(.failure("Late failure"))
        precondition(camera.feed === second.feed && camera.issue == nil && !camera.ready)
        precondition((try? camera.jpeg(now: frame.observed)) == nil)
        await second.send(.frame(frame))
        precondition((try? camera.jpeg(now: frame.observed)) == frame.jpeg)

        camera.stop()
        camera.stop()
        await second.send(.frame(frame))
        precondition(capture.stopped == [first.session.id, second.session.id])
        precondition(camera.feed == nil && previews[back] == nil && !camera.ready)
        precondition((try? camera.jpeg(now: frame.observed)) == nil)
    }

    private func blockAndFail() async {
        camera.select(front, observing: nil)
        let stream = capture.streams[0]
        previews.setBlocked(true, by: .workspace)
        await stream.send(.frame(frame))
        previews.setBlocked(false, by: .workspace)
        precondition(!camera.ready && (try? camera.jpeg(now: frame.observed)) == nil)
        await stream.send(.frame(frame))
        precondition(camera.ready)
        previews.setBlocked(true, by: .screenLock)
        precondition((try? camera.jpeg(now: frame.observed)) == nil)
        previews.setBlocked(false, by: .screenLock)

        await stream.send(.failure("Interrupted"))
        precondition(camera.issue == "Interrupted" && !camera.ready && camera.feed == nil)
        precondition(capture.stopped == [stream.session.id] && previews[front] == nil)
        camera.select(front, observing: nil)
        await stream.send(.frame(frame))
        await stream.send(.failure("Late failure"))
        precondition(camera.issue == nil && camera.feed != nil && !camera.ready)
        await capture.streams[1].send(.frame(frame))
        precondition(camera.ready)
        camera.stop()
    }
}
