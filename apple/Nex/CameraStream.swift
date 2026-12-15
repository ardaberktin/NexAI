import AVFoundation
import CoreImage
import Foundation

final class CameraStream: NSObject, AVCaptureVideoDataOutputSampleBufferDelegate {
    enum Event {
        case frame(CameraFrame)
        case failure(String)
    }
    typealias Notify = @Sendable (Event) -> Void
    typealias Save = @MainActor @Sendable (CameraSegment) async -> Void

    let input: AVCaptureDeviceInput
    let output = AVCaptureVideoDataOutput()
    let session: AVCaptureSession

    private let recording: CameraSession
    private let previewFeed: CameraPreviewFeed?
    private let hands: CameraHandTracker?
    private let event: Notify
    private let finalizing: DispatchGroup
    private let save: Save?
    private var observations = [NSObjectProtocol]()
    private let context = CIContext(options: [.cacheIntermediates: false])
    private var sampling = CameraSampling()
    private var lastSample = -Double.infinity
    private var lastMotion = -Double.infinity
    private var writer: CameraVideo?
    private var closed = false

    init(session: AVCaptureSession, recording: CameraSession, device: AVCaptureDevice,
         previewFeed: CameraPreviewFeed?, trackMotion: Bool, finalizing: DispatchGroup,
         save: Save?, event: @escaping Notify) throws {
        guard recording.mode != .record || save != nil else { throw NexError.capture("Missing camera queue.") }
        self.session = session
        self.previewFeed = previewFeed
        hands = trackMotion ? CameraHandTracker() : nil
        self.finalizing = finalizing
        self.save = save
        self.recording = recording
        self.event = event
        input = try AVCaptureDeviceInput(device: device)
        super.init()
        output.alwaysDiscardsLateVideoFrames = true
        output.videoSettings = [kCVPixelBufferPixelFormatTypeKey as String: kCVPixelFormatType_32BGRA]
        observe(AVCaptureSession.runtimeErrorNotification, object: session)
        observe(AVCaptureSession.wasInterruptedNotification, object: session)
        observe(AVCaptureDevice.wasDisconnectedNotification, object: device)
    }

    deinit { observations.forEach { NotificationCenter.default.removeObserver($0) } }

    private func observe(_ name: Notification.Name, object: AnyObject) {
        let callback = event
        observations.append(NotificationCenter.default.addObserver(forName: name, object: object, queue: nil) { _ in
            callback(.failure("Camera access was interrupted. Select the camera again to resume."))
        })
    }

    func finish() {
        closed = true
        output.setSampleBufferDelegate(nil, queue: nil)
        closeSegment()
    }

    func captureOutput(_ output: AVCaptureOutput, didOutput sampleBuffer: CMSampleBuffer,
                       from connection: AVCaptureConnection) {
        guard !closed, let image = sampleBuffer.imageBuffer else { return }
        previewFeed?.offer(image)
        let now = Date.now
        let seconds = sampleBuffer.presentationTimeStamp.seconds
        hands?.offer(image, seconds: seconds)
        do {
            // Let the first short movement through between regular camera ticks.
            // Further motion reports still share the one-second sampling limit.
            let motion = seconds - lastMotion >= 1 ? hands?.motion(at: seconds) : nil
            if motion != nil || seconds - lastSample >= 1 {
                lastSample = seconds
                if motion != nil { lastMotion = seconds }
                let send = sampling.sample(Self.luminance(image), seconds: seconds, handMotion: motion != nil)
                let jpeg = try observationJPEG(image)
                event(.frame(CameraFrame(observed: now, jpeg: jpeg, send: send, motion: motion)))
            }
            if recording.mode == .record {
                if let writer, seconds - writer.startTime.seconds >= 15 { closeSegment() }
                if writer == nil { writer = try CameraVideo(first: sampleBuffer, at: now) }
                try writer?.append(sampleBuffer)
            }
        } catch {
            closed = true
            event(.failure(error.localizedDescription))
        }
    }

    private func observationJPEG(_ image: CVPixelBuffer) throws -> Data {
        let input = CIImage(cvPixelBuffer: image)
        let scale = min(1, 512 / max(input.extent.width, input.extent.height))
        let reduced = input.transformed(by: CGAffineTransform(scaleX: scale, y: scale))
        guard let data = context.jpegRepresentation(of: reduced, colorSpace: CGColorSpaceCreateDeviceRGB(),
            options: [CIImageRepresentationOption(rawValue: kCGImageDestinationLossyCompressionQuality as String): 0.72])
        else { throw NexError.capture("The camera preview is unavailable.") }
        return data
    }

    private static func luminance(_ image: CVPixelBuffer) -> [UInt8] {
        guard CVPixelBufferLockBaseAddress(image, .readOnly) == kCVReturnSuccess else { return [] }
        defer { CVPixelBufferUnlockBaseAddress(image, .readOnly) }
        guard let base = CVPixelBufferGetBaseAddress(image)?.assumingMemoryBound(to: UInt8.self) else { return [] }
        let row = CVPixelBufferGetBytesPerRow(image)
        let width = CVPixelBufferGetWidth(image), height = CVPixelBufferGetHeight(image)
        var result = [UInt8]()
        result.reserveCapacity(192)
        for y in 0..<12 {
            for x in 0..<16 {
                let offset = ((2 * y + 1) * height / 24) * row + ((2 * x + 1) * width / 32) * 4
                result.append(UInt8((Int(base[offset]) + 2 * Int(base[offset + 1]) + Int(base[offset + 2])) / 4))
            }
        }
        return result
    }

    private func closeSegment() {
        guard let writer, let save else { return }
        self.writer = nil
        finalizing.enter()
        writer.finish { [event, recording, finalizing, started = writer.started] data, duration in
            Task {
                defer { finalizing.leave() }
                guard let data, duration.isFinite, duration > 0 else {
                    event(.failure("A video segment couldn’t be finalized."))
                    return
                }
                await save(CameraSegment(recording, started: started, duration: duration, video: data))
            }
        }
    }
}
