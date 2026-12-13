import Foundation

@main
enum StandbyRecoveryCheck {
    static func main() {
        var recovery = StandbyRecovery()
        let initial = StandbyFrame(pcm: Data([1, 2, 3, 4]), wakeHint: false)
        let wake = StandbyFrame(pcm: Data([5, 6, 7, 8]), wakeHint: true)
        recovery.append(initial)
        precondition(recovery.beginConnection().map(\.pcm) == [initial.pcm])
        recovery.append(wake)
        // Network acknowledgements can split a capture buffer. Keep the next word exactly once.
        recovery.acknowledge(through: 1)
        recovery.markCue()
        let reconnect = recovery.beginConnection()
        precondition(recovery.alreadyChimed)
        precondition(reconnect.map(\.pcm) == [Data([3, 4]), wake.pcm])
        precondition(reconnect.map(\.wakeHint) == [false, true])
        recovery.acknowledge(through: 4)
        precondition(recovery.frames.count == 2)
        recovery.acknowledge(through: 3)
        precondition(recovery.frames.isEmpty)
        precondition(!recovery.alreadyChimed)

        recovery = StandbyRecovery()
        for index in 0..<100 {
            recovery.append(StandbyFrame(pcm: Data(repeating: UInt8(index), count: 3200), wakeHint: false))
            if index == 0 { recovery.markCue() }
        }
        precondition(!recovery.alreadyChimed)
        precondition(recovery.frames.count == 90)
        precondition(recovery.frames.first?.pcm.first == 10)
        recovery.acknowledge(through: 16_000)
        precondition(recovery.frames.count == 90)
        recovery.acknowledge(through: 32_000)
        precondition(recovery.frames.count == 80)
        print("Standby audio recovery, sample offsets, hints and bounded buffering passed.")
    }
}
