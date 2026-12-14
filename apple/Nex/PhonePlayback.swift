import Foundation

/// Fixed-capacity storage keeps speaker rendering independent of network and memory allocations.
final class PhonePlayback {
    private let rate: Double
    private let capacity: Int
    private let samples: UnsafeMutablePointer<Int16>
    private let guardLock = NSLock()
    private var head = 0
    private var size = 0
    private var tail = 0
    private var paused = false

    init(rate: Double) {
        self.rate = rate
        capacity = Int(rate * 45)
        samples = .allocate(capacity: capacity)
    }

    deinit { samples.deallocate() }

    func setPaused(_ value: Bool) {
        guardLock.withLock { paused = value }
    }

    var isAudible: Bool {
        guard guardLock.try() else { return true }
        defer { guardLock.unlock() }
        return size > 0 || tail > 0
    }

    func append(_ data: Data) {
        guard data.count >= 2, data.count.isMultiple(of: 2) else { return }
        let sourceFrames = data.count / 2
        let ratio = 24_000 / rate
        let length = Int((Double(sourceFrames) / ratio).rounded())
        let output = data.withUnsafeBytes { bytes -> [Int16] in
            func sample(_ i: Int) -> Double {
                Double(Int16(littleEndian: bytes.loadUnaligned(fromByteOffset: i * 2, as: Int16.self)))
            }
            return (0..<length).map { i in
                let position = Double(i) * ratio
                let start = min(Int(position), sourceFrames - 1)
                let end = min(start + 1, sourceFrames - 1)
                return Int16(sample(start) + (sample(end) - sample(start)) * (position - Double(start)))
            }
        }
        guardLock.lock()
        defer { guardLock.unlock() }
        output.withUnsafeBufferPointer { values in
            guard let base = values.baseAddress else { return }
            let n = min(capacity - size, values.count)
            let destination = (head + size) % capacity
            let first = min(n, capacity - destination)
            samples.advanced(by: destination).update(from: base, count: first)
            samples.update(from: base.advanced(by: first), count: n - first)
            size += n
        }
    }

    func read(into target: UnsafeMutablePointer<Int16>, frames: Int) {
        target.update(repeating: 0, count: frames)
        guard guardLock.try() else { return }
        defer { guardLock.unlock() }
        let n = paused ? 0 : min(size, frames)
        if n > 0 {
            let first = min(n, capacity - head)
            target.update(from: samples.advanced(by: head), count: first)
            target.advanced(by: first).update(from: samples, count: n - first)
            head = (head + n) % capacity
            size -= n
            tail = Int(rate * 0.20)
        } else {
            tail = max(0, tail - frames)
        }
    }

    func clear() {
        guardLock.lock()
        defer { guardLock.unlock() }
        head = 0
        size = 0
        tail = 0
        paused = false
    }
}
