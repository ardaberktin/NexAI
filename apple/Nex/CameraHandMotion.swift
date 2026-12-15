import Foundation
import Vision
import os

/// Coarse temporal evidence only. The local model interprets what the motion means.
struct CameraHandMotion: Encodable, Sendable {
    let samples, durationMs, fingersAboveWrist: Int
    let horizontalSpanPercent, verticalSpanPercent: Int
    let horizontalReversals, verticalReversals: Int

    enum CodingKeys: String, CodingKey {
        case samples, durationMs = "duration_ms", fingersAboveWrist = "fingers_above_wrist"
        case horizontalSpanPercent = "horizontal_span_percent", verticalSpanPercent = "vertical_span_percent"
        case horizontalReversals = "horizontal_reversals", verticalReversals = "vertical_reversals"
    }
}

struct CameraHandTrack {
    struct Sample {
        let time: Double
        let wrist, fingertips: CGPoint
        let above: Int
    }
    private var samples = [Sample]()

    func isFresh(at time: Double) -> Bool {
        guard let last = samples.last else { return false }
        return (0...0.5).contains(time - last.time)
    }

    mutating func append(_ sample: Sample) {
        if let last = samples.last {
            let gap = sample.time - last.time
            // Never join distant detections or jump between different hands.
            if gap <= 0 || gap > 0.55 || hypot(last.wrist.x - sample.wrist.x, last.wrist.y - sample.wrist.y) > 0.35 {
                samples.removeAll()
            }
        }
        samples.removeAll { sample.time - $0.time > 2 }
        samples.append(sample)
    }

    func motion(at time: Double) -> CameraHandMotion? {
        guard samples.count >= 4, let first = samples.first, let last = samples.last,
              isFresh(at: time), last.time - first.time >= 0.4 else { return nil }
        let horizontal = Self.measure(samples.map { $0.fingertips.x })
        let vertical = Self.measure(samples.map { $0.fingertips.y })
        guard max(horizontal.span, vertical.span) >= 6 else { return nil }
        let above = samples.map(\.above).sorted()
        return CameraHandMotion(samples: samples.count, durationMs: Int((last.time - first.time) * 1000),
                                fingersAboveWrist: above[above.count / 2],
                                horizontalSpanPercent: horizontal.span, verticalSpanPercent: vertical.span,
                                horizontalReversals: horizontal.changes, verticalReversals: vertical.changes)
    }

    /// Use excursion from the most recent extreme, so small tracking jitter
    /// does not count as a reversal and gradual motion still registers.
    private static func measure(_ values: [CGFloat]) -> (span: Int, changes: Int) {
        var extreme = values[0], direction: CGFloat = 0, changes = 0
        for value in values.dropFirst() {
            let delta = value - extreme
            if delta * direction > 0 {
                extreme = value
            } else if abs(delta) >= 0.04 {
                if direction != 0 { changes += 1 }
                direction = delta.sign == .plus ? 1 : -1
                extreme = value
            }
        }
        let span = (values.max() ?? 0) - (values.min() ?? 0)
        return (Int((span * 100).rounded()), changes)
    }
}

/// Called only from the capture queue. Skip work while a detection is pending
/// so pose estimation never blocks video writing or queues a stream of images.
final class CameraHandTracker: @unchecked Sendable {
    private let queue = DispatchQueue(label: "nex.camera.hands", qos: .utility)
    private let slot = DispatchSemaphore(value: 1)
    private let tracks = OSAllocatedUnfairLock(initialState: [Int: CameraHandTrack]())
    private var last = -Double.infinity

    func offer(_ image: CVPixelBuffer, seconds: Double) {
        guard seconds - last >= 0.15, slot.wait(timeout: .now()) == .success else { return }
        last = seconds
        let input = VNImageRequestHandler(cvPixelBuffer: image, options: [:])
        queue.async { [self] in
            defer { slot.signal() }
            let request = VNDetectHumanHandPoseRequest()
            request.maximumHandCount = 2
            do { try input.perform([request]) } catch { return }
            let hands = Dictionary(grouping: request.results ?? []) { $0.chirality.rawValue }
            for (key, matches) in hands where matches.count == 1 {
                if let sample = Self.sample(matches[0], at: seconds) {
                    tracks.withLock { $0[key, default: CameraHandTrack()].append(sample) }
                }
            }
        }
    }

    func motion(at seconds: Double) -> CameraHandMotion? {
        tracks.withLock { tracks in
            tracks = tracks.filter { $0.value.isFresh(at: seconds) }
            return tracks.values.compactMap { $0.motion(at: seconds) }.max {
                max($0.horizontalSpanPercent, $0.verticalSpanPercent) < max($1.horizontalSpanPercent, $1.verticalSpanPercent)
            }
        }
    }

    private static func sample(_ hand: VNHumanHandPoseObservation, at time: Double) -> CameraHandTrack.Sample? {
        func point(_ joint: VNHumanHandPoseObservation.JointName) -> CGPoint? {
            guard let p = try? hand.recognizedPoint(joint), p.confidence >= 0.5,
                  (0...1).contains(p.location.x), (0...1).contains(p.location.y) else { return nil }
            return p.location
        }
        guard let wrist = point(.wrist) else { return nil }
        let fingers: [VNHumanHandPoseObservation.JointName] = [.indexTip, .middleTip, .ringTip, .littleTip]
        let tips = fingers.compactMap(point)
        guard tips.count >= 3 else { return nil }
        let center = CGPoint(x: tips.map(\.x).reduce(0, +) / CGFloat(tips.count),
                             y: tips.map(\.y).reduce(0, +) / CGFloat(tips.count))
        return .init(time: time, wrist: wrist, fingertips: center, above: tips.filter { $0.y > wrist.y + 0.04 }.count)
    }
}
