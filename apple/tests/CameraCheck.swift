import AVFoundation
import CryptoKit
import Foundation

@main
enum CameraCheck {
    static func main() async throws {
        var sampling = CameraSampling()
        let still = [UInt8](repeating: 80, count: 192)
        let motion = [UInt8](repeating: 120, count: 192)
        precondition(sampling.sample(still, seconds: 0))
        precondition(!sampling.sample(still, seconds: 30))
        precondition(sampling.sample(still, seconds: 45))
        precondition(!sampling.sample(motion, seconds: 46))
        precondition(sampling.sample(motion, seconds: 53))
        precondition(!sampling.sample(motion, seconds: 54))
        precondition(sampling.sample(motion, seconds: 55, handMotion: true))
        try verifyHandMotion()

        let source = CameraSource(id: String(repeating: "a", count: 64), name: "Synthetic camera", deviceID: "local")
        let session = CameraSession(source: source, mode: .record, id: nexID())
        try await verifyPreview(session)
        let segment = try await movie(session)
        precondition(segment.duration > 0 && segment.duration <= 2)
        precondition(segment.video.dropFirst(4).prefix(4) == Data("ftyp".utf8))
        precondition(segment.video.range(of: Data("mdat".utf8)) != nil)
        let body = try JSONSerialization.jsonObject(with: JSONEncoder().encode(segment)) as? [String: Any]
        precondition(body?["source"] as? String == source.id && body?["session"] as? String == session.id)
        precondition(body?["video"] as? String == segment.video.base64EncodedString())
        try verifyStore(segment)
        let movie = try CameraMovie(data: segment.video)
        guard let asset = movie.player.currentItem?.asset else { throw URLError(.cannotDecodeContentData) }
        let tracks = try await asset.loadTracks(withMediaType: .video)
        let audio = try await asset.loadTracks(withMediaType: .audio)
        let duration = try await asset.load(.duration).seconds
        movie.stop()
        precondition(tracks.count == 1 && audio.isEmpty)
        precondition(duration > 0.5 && duration <= 2)
        print("Camera motion, silent MP4, wire format, private spool, retry, tamper detection and quota passed.")
    }

    static func verifyHandMotion() throws {
        func example(_ path: [CGFloat]) -> CameraHandTrack {
            var track = CameraHandTrack()
            for (index, x) in path.enumerated() {
                track.append(.init(time: Double(index) * 0.2, wrist: CGPoint(x: 0.4, y: 0.3),
                                   fingertips: CGPoint(x: x, y: 0.6), above: 4))
            }
            return track
        }
        var track = example([0.3, 0.42, 0.54, 0.4, 0.31, 0.43, 0.54])
        guard let reading = track.motion(at: 1.3) else { preconditionFailure("Missed hand motion") }
        let wire = try JSONSerialization.jsonObject(with: JSONEncoder().encode(reading)) as? [String: Int]
        precondition(wire == ["samples": 7, "duration_ms": 1200, "fingers_above_wrist": 4,
                              "horizontal_span_percent": 24, "vertical_span_percent": 0,
                              "horizontal_reversals": 2, "vertical_reversals": 0])
        precondition(track.motion(at: 1.8) == nil)
        track.append(.init(time: 1.9, wrist: .zero, fingertips: .zero, above: 0))
        precondition(track.motion(at: 1.9) == nil)
        precondition(example([0.3, 0.31, 0.3, 0.32]).motion(at: 0.7) == nil)
        precondition(example([0.3, 0.35, 0.4, 0.5]).motion(at: 0.7)?.horizontalReversals == 0)
    }

    @MainActor
    static func verifyPreview(_ first: CameraSession) async throws {
        let previews = CameraPreviews()
        let remote = CameraSource(id: "server", name: "Server", deviceID: nil)
        let second = CameraSource(id: "other", name: "Other", deviceID: "local2")
        let observe = CameraSession(source: second, mode: .observe, id: nexID())
        previews.setBlocked(false, by: .workspace)
        precondition(previews.start(CameraSession(source: remote, mode: .record, id: nexID())) == nil)
        let monitor = previews.start(observe)
        precondition(monitor != nil && previews[second] === monitor && previews.portrait == nil)

        guard let feed = previews.start(first) else { preconditionFailure("Missing recording feed") }
        previews.stop(observe)
        let next = CameraSession(source: second, mode: .record, id: nexID())
        let other = previews.start(next)
        precondition(previews.portrait === feed && previews[second] === other)

        let header = try await verifyDelivery(previews, feed: feed)
        feed.offer(try pixels(5))
        previews.stop(first)
        await drainDisplay()
        precondition(header.contents == nil && previews.portrait === other)
        let restarted = CameraSession(source: first.source, mode: .record, id: nexID())
        let replacement = previews.start(restarted)
        previews.stop(first)
        previews.stop(next)
        precondition(replacement !== feed && previews.portrait === replacement)
        previews.stop(restarted)
        precondition(previews.portrait == nil)
        print("Local preview selection, frame delivery, lock, stop and restart passed.")
    }

    @MainActor
    static func verifyDelivery(_ previews: CameraPreviews, feed: CameraPreviewFeed) async throws -> CALayer {
        func width(_ layer: CALayer) -> Int? { layer.contents.map { ($0 as! CGImage).width } }
        let header = CALayer(), row = CALayer()
        feed.attach(header)
        feed.attach(row)
        // A burst delivered before the next UI turn must only show the latest frame.
        feed.offer(try pixels(0))
        feed.offer(try pixels(1, width: 352))
        await drainDisplay()
        precondition(width(header) == 352 && width(row) == 352)
        feed.detach(row)
        feed.offer(try pixels(2))
        await drainDisplay()
        precondition(width(header) == 320 && row.contents == nil)

        feed.offer(try pixels(3))
        previews.setBlocked(true, by: .screenLock)
        previews.setBlocked(true, by: .sleep)
        previews.setBlocked(false, by: .sleep)
        precondition(previews.portrait == nil && previews[feed.session.source] == nil && header.contents == nil)
        previews.setBlocked(true, by: .workspace)
        previews.setBlocked(false, by: .screenLock)
        feed.offer(try pixels(4))
        previews.setBlocked(false, by: .workspace)
        await drainDisplay()
        precondition(previews.portrait === feed && header.contents == nil)

        return header
    }

    static func drainDisplay() async {
        await withCheckedContinuation { continuation in
            DispatchQueue.main.async { continuation.resume() }
        }
    }

    static func verifyStore(_ segment: CameraSegment) throws {
        let directory = FileManager.default.temporaryDirectory.appending(path: nexID())
        let spool = try Spool(directory: directory)
        defer { try? spool.fm.removeItem(at: directory) }
        let directoryAttributes = try spool.fm.attributesOfItem(atPath: directory.path)
        precondition(directoryAttributes[.posixPermissions] as? Int == 0o700)
        let audio = spool.pcm(nexID())
        try spool.write(Data([0, 1, 2]), to: audio)
        let attributes = try spool.fm.attributesOfItem(atPath: audio.path)
        precondition(attributes[.posixPermissions] as? Int == 0o600)

        let key = SymmetricKey(size: .bits256)
        var store = CameraStore(directory: directory, key: key)
        try store.save(segment)
        let files = try store.files
        precondition(files.count == 1)
        let restored = try CameraStore(directory: directory, key: key).open(files[0])
        precondition(restored.id == segment.id && restored.video == segment.video)
        var data = try Data(contentsOf: files[0])
        precondition(data.range(of: segment.video) == nil && data.range(of: Data(segment.name.utf8)) == nil)
        let captured = Date.now.addingTimeInterval(-1800)
        try store.reject(files[0], captured: captured)
        let waiting = try store.files
        let retained = try store.pruneRejected(retention: 1)
        precondition(waiting.isEmpty && retained == 1)
        let held = files[0].deletingPathExtension().appendingPathExtension("rejected")
        let heldClip = try store.open(held)
        precondition(heldClip.id == segment.id)
        try store.save(segment)
        data[0] ^= 1
        try data.write(to: files[0])
        precondition((try? store.open(files[0])) == nil)
        let expired = try store.pruneRejected(retention: 1, now: captured.addingTimeInterval(3601))
        precondition(expired == 0 && !spool.fm.fileExists(atPath: held.path))
        store.limit = 1
        do { try store.save(segment); preconditionFailure("Quota was ignored") } catch NexError.capture { }
    }

    static func movie(_ session: CameraSession) async throws -> CameraSegment {
        let writer = try CameraVideo(first: sample(0), at: .now)
        let deadline = ContinuousClock.now.advanced(by: .seconds(15))
        for index in 0..<15 {
            // This is a fixed-duration fixture. Keep its timestamps and retry
            // rejected frames without blocking the production capture queue.
            let frame = try sample(Int64(index))
            while try !writer.append(frame) {
                guard ContinuousClock.now < deadline else { throw NexError.capture("Video encoder stalled.") }
                try await Task.sleep(for: .milliseconds(20))
            }
        }
        return try await withCheckedThrowingContinuation { continuation in
            writer.finish { data, duration in
                guard let data else {
                    continuation.resume(throwing: NexError.capture("Synthetic movie failed."))
                    return
                }
                continuation.resume(returning: CameraSegment(session, started: writer.started, duration: duration, video: data))
            }
        }
    }

    static func pixels(_ index: Int64, width: Int = 320) throws -> CVPixelBuffer {
        var buffer: CVPixelBuffer?
        let attributes = [kCVPixelBufferIOSurfacePropertiesKey as String: [:]] as CFDictionary
        let status = CVPixelBufferCreate(nil, width, 240, kCVPixelFormatType_32BGRA, attributes, &buffer)
        guard status == kCVReturnSuccess, let buffer else { throw NexError.capture("Synthetic buffer failed.") }
        CVPixelBufferLockBaseAddress(buffer, [])
        if let address = CVPixelBufferGetBaseAddress(buffer) {
            memset(address, Int32(index * 10), CVPixelBufferGetBytesPerRow(buffer) * 240)
        }
        CVPixelBufferUnlockBaseAddress(buffer, [])
        return buffer
    }

    static func sample(_ index: Int64) throws -> CMSampleBuffer {
        let buffer = try pixels(index)
        let format = try CMVideoFormatDescription(imageBuffer: buffer)
        let timing = CMSampleTimingInfo(duration: CMTime(value: 1, timescale: 15),
            presentationTimeStamp: CMTime(value: 30_000 + index, timescale: 15), decodeTimeStamp: .invalid)
        return try CMSampleBuffer(imageBuffer: buffer, formatDescription: format, sampleTiming: timing)
    }
}
