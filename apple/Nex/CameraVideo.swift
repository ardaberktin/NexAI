import AVFoundation
import UniformTypeIdentifiers

/// One independent, silent fragmented MP4. AVAssetWriter emits into memory,
/// so a crash cannot leave a plaintext recording in the temporary directory.
final class CameraVideo: NSObject, AVAssetWriterDelegate, @unchecked Sendable {
    let started: Date
    let startTime: CMTime
    private let writer = AVAssetWriter(contentType: .mpeg4Movie)
    private var offer: ((CMSampleBuffer) throws -> Bool)?
    private var end: (() -> Void)?
    private let lock = NSLock()
    private var bytes = Data()
    private var duration = 0.0

    init(first sample: CMSampleBuffer, at date: Date) throws {
        guard let buffer = sample.imageBuffer else { throw NexError.capture("Missing camera image.") }
        started = date
        startTime = sample.presentationTimeStamp
        let width = CVPixelBufferGetWidth(buffer), height = CVPixelBufferGetHeight(buffer)
        let scale = min(1, 960 / Double(max(width, height)))
        let settings: [String: Any] = [
            AVVideoCodecKey: AVVideoCodecType.h264,
            AVVideoWidthKey: Int(Double(width) * scale) & ~1,
            AVVideoHeightKey: Int(Double(height) * scale) & ~1,
            AVVideoCompressionPropertiesKey: [
                AVVideoAverageBitRateKey: 800_000,
                AVVideoMaxKeyFrameIntervalKey: 30,
                AVVideoAllowFrameReorderingKey: false
            ]
        ]
        let input = AVAssetWriterInput(mediaType: .video, outputSettings: settings)
        super.init()
        writer.delegate = self
        writer.outputFileTypeProfile = .mpeg4AppleHLS
        writer.preferredOutputSegmentInterval = CMTime(value: 15, timescale: 1)
        writer.initialSegmentStartTime = startTime
        guard writer.canAdd(input) else { throw NexError.capture("Video encoding is unavailable.") }
        if #available(macOS 26, iOS 26, *) {
            let receiver = writer.inputReceiver(for: input)
            offer = { try receiver.appendImmediately(.init(unsafeBuffer: $0)) }
            end = receiver.finish
            try writer.start()
        } else {
            input.expectsMediaDataInRealTime = true
            writer.add(input)
            offer = { sample in
                guard input.isReadyForMoreMediaData else { return false }
                guard input.append(sample) else { throw NexError.capture("Video encoding failed.") }
                return true
            }
            end = input.markAsFinished
            guard writer.startWriting() else { throw NexError.capture("Video encoding couldn’t start.") }
        }
        writer.startSession(atSourceTime: startTime)
    }

    /// Live capture may drop a frame when the encoder has no capacity.
    @discardableResult
    func append(_ sample: CMSampleBuffer) throws -> Bool {
        guard writer.status == .writing else { throw NexError.capture("Video encoding stopped.") }
        guard sample.dataReadiness == .ready, try offer?(sample) == true else { return false }
        let length = sample.duration.seconds
        duration = (sample.presentationTimeStamp - startTime).seconds + (length.isFinite && length > 0 ? length : 1 / 30)
        return true
    }

    func finish(_ completion: @escaping @Sendable (Data?, Double) -> Void) {
        end?()
        writer.finishWriting { [self] in
            let data = lock.withLock { bytes }
            completion(writer.status == .completed && !data.isEmpty ? data : nil, duration)
        }
    }

    func assetWriter(_ writer: AVAssetWriter, didOutputSegmentData segmentData: Data, segmentType: AVAssetSegmentType) {
        lock.withLock { bytes.append(segmentData) }
    }
}
