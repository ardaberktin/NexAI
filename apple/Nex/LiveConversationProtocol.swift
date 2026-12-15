import Foundation

extension LiveConversation {
    /// A media player starting should end automatic follow-ups without cancelling
    /// the accepted question already being answered on the socket.
    struct Delivery {
        private(set) var awaitingReplyID: String?
        private(set) var endAfterPlayback: Bool

        init(namedOverMedia: Bool = false) {
            endAfterPlayback = namedOverMedia
        }

        mutating func accept(_ id: String) { awaitingReplyID = id }

        mutating func delivered(_ id: String?) {
            if awaitingReplyID == id { awaitingReplyID = nil }
        }

        mutating func finishPendingReply(playing: Bool) -> Bool {
            guard awaitingReplyID != nil || playing else { return false }
            endAfterPlayback = true
            return true
        }

        func audioForServer(_ frame: Data) -> Data {
            // Keep the sample clock aligned with the ambient archive. No new
            // microphone content goes to the live recognizer during playback.
            endAfterPlayback ? Data(count: frame.count) : frame
        }
    }

    struct Event: Decodable {
        let kind: String
        let id: String?
        let start: Int?
        let end: Int?
        let reply: Reply?
        let transcript: String?
        let archiveProgress: Bool?
        let privacyVersion: Int?
        let thinkingModeSupported: Bool?
        let checkInSupported: Bool?
        let speaker: String?

        func accepts(_ start: Start) -> Bool {
            kind == "ready" && archiveProgress == true && privacyVersion == 1 &&
                (start.check_in == nil || checkInSupported == true)
        }
    }

    struct Start: Encodable {
        let language: String
        let time_zone: String
        let wake: Bool
        let local_chime: Bool
        let early_pickup = true
        let playback_pause = true
        let opening_chimed: Bool
        let archive_progress = true
        var weather_location_supported = true
        var clock_supported = true
        let attention_ticket: String?
        let selective_followups: Bool
        let daybook_day: String?
        let daybook_source: String?
        let daybook_focus: String?
        var thinking_mode: ThinkingMode = .off
        var check_in: String?
        var check_in_unlocked: Bool?
    }

    struct ClockResult: Encodable {
        let kind = "clock_result"
        let id: String
        let device_clock = DeviceClockReading.current
    }

    /// A single sender orders mode changes with the microphone frames for the next question.
    struct ThinkingUpdates {
        var lastSent: ThinkingMode?

        mutating func update(to mode: ThinkingMode) throws -> URLSessionWebSocketTask.Message? {
            guard let lastSent, lastSent != mode else { return nil }
            let data = try JSONEncoder().encode(Control(mode: mode))
            self.lastSent = mode
            return .string(String(decoding: data, as: UTF8.self))
        }

        private struct Control: Encodable {
            let kind = "thinking_mode"
            let mode: ThinkingMode
        }
    }
}
