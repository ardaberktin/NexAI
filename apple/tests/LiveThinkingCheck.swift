import Foundation

// Compile the production WebSocket messages independently from AVFoundation and microphone hardware.
enum LiveConversation {}

@main
enum LiveThinkingCheck {
    static func checkInvitation(_ start: LiveConversation.Start, decoder: JSONDecoder) throws {
        let legacy = #"{"kind":"ready","archive_progress":true,"privacy_version":1}"#
        let modern = #"{"kind":"ready","archive_progress":true,"privacy_version":1,"check_in_supported":true}"#
        let existing = try decoder.decode(LiveConversation.Event.self, from: Data(legacy.utf8))
        let upgraded = try decoder.decode(LiveConversation.Event.self, from: Data(modern.utf8))
        precondition(existing.accepts(start) && upgraded.accepts(start))
        let ordinary = try JSONSerialization.jsonObject(with: JSONEncoder().encode(start)) as! [String: Any]
        precondition(ordinary["check_in"] == nil && ordinary["check_in_unlocked"] == nil)
        for unlocked in [true, false] {
            var invitation = start
            invitation.check_in = "single-use"
            invitation.check_in_unlocked = unlocked
            let fields = try JSONSerialization.jsonObject(with: JSONEncoder().encode(invitation)) as! [String: Any]
            precondition(fields["check_in"] as? String == "single-use")
            precondition(fields["check_in_unlocked"] as? Bool == unlocked)
            precondition(fields["wake"] as? Bool == false && fields["attention_ticket"] == nil)
            precondition(fields["opening_chimed"] as? Bool == false)
            precondition(!existing.accepts(invitation) && upgraded.accepts(invitation))
            for invalid in [#"{"kind":"ready","check_in_supported":true}"#,
                            #"{"kind":"ready","archive_progress":true,"privacy_version":2,"check_in_supported":true}"#,
                            #"{"kind":"ready","archive_progress":true,"privacy_version":1,"check_in_supported":false}"#] {
                let event = try decoder.decode(LiveConversation.Event.self, from: Data(invalid.utf8))
                precondition(!event.accepts(invitation))
            }
        }
    }

    static func checkSpokenReplies(_ decoder: JSONDecoder) throws {
        let body = #"{"text":"Full explanation.","spoken_text":"Short answer.","language":"en","engine":"local_model","sources":[]}"#
        let reply = try decoder.decode(Reply.self, from: Data(body.utf8))
        precondition(reply.voiceText == "Short answer." && reply.text == "Full explanation.")
        let legacy = Reply(text: "Earlier answer.", language: "en", sources: [], engine: "local_model")
        precondition(legacy.voiceText == legacy.text)
        let gated = Reply(text: "Hidden.", language: "en", sources: [], engine: "private_request", spokenText: "Hidden.")
        precondition(gated.voiceText.isEmpty && gated.failure == nil)
        let blank = Reply(text: "  ", language: "en", sources: [], engine: "unknown")
        precondition(blank.failure == .failed && blank.voiceText.isEmpty)
        let failed = Reply(text: "", language: "en", sources: [], engine: "model_unavailable", spokenText: "Partial")
        precondition(failed.failure == .modelUnavailable && failed.statusMessage != nil && failed.voiceText.isEmpty)
        let stream = #"{"kind":"speech","speech_complete":true}"#
        let event = try decoder.decode(VoiceStreamEvent.self, from: Data(stream.utf8))
        precondition(event.speechComplete == true)
    }

    static func checkMediaDuringReply() {
        let audio = Data([0, 1, 2, 3])
        let silence = Data(count: audio.count)
        var idle = LiveConversation.Delivery()
        precondition(!idle.finishPendingReply(playing: false))
        precondition(idle.audioForServer(audio) == audio)
        precondition(idle.finishPendingReply(playing: true) && idle.audioForServer(audio) == silence)
        var active = LiveConversation.Delivery()
        active.accept("current")
        active.delivered("earlier")
        precondition(active.awaitingReplyID == "current" && active.audioForServer(audio) == audio)
        precondition(active.finishPendingReply(playing: false))
        precondition(active.endAfterPlayback && active.audioForServer(audio) == silence)
        active.delivered("current")
        precondition(active.awaitingReplyID == nil && !active.finishPendingReply(playing: false))
        precondition(active.audioForServer(audio) == silence)

        var named = LiveConversation.Delivery(namedOverMedia: true)
        precondition(named.endAfterPlayback && named.audioForServer(audio) == silence)
        named.accept("opening")
        precondition(named.awaitingReplyID == "opening" && named.audioForServer(audio) == silence)
    }

    @MainActor
    static func main() throws {
        let name = "nex.live-thinking-test." + UUID().uuidString
        let defaults = UserDefaults(suiteName: name)!
        defer { defaults.removePersistentDomain(forName: name) }
        defaults.set("on", forKey: ThinkingMode.chatPreferenceKey)
        let preference = LiveThinkingPreference(defaults: defaults)
        precondition(preference.mode == .off)
        for mode in [ThinkingMode.auto, .off, .on] {
            preference.mode = mode
            precondition(LiveThinkingPreference(defaults: defaults).mode == mode)
            precondition(defaults.string(forKey: ThinkingMode.chatPreferenceKey) == "on")
        }
        defaults.set("off", forKey: ThinkingMode.chatPreferenceKey)
        precondition(LiveThinkingPreference(defaults: defaults).mode == .on)

        var start = LiveConversation.Start(language: "en", time_zone: "UTC", wake: false, local_chime: false,
                                           opening_chimed: false, attention_ticket: nil, selective_followups: false,
                                           daybook_day: nil, daybook_source: nil, daybook_focus: nil)
        precondition(start.thinking_mode == .off)
        for mode in [ThinkingMode.off, .on, .auto] {
            start.thinking_mode = mode
            let object = try JSONSerialization.jsonObject(with: JSONEncoder().encode(start)) as? [String: Any]
            precondition(object?["thinking_mode"] as? String == mode.rawValue)
            precondition(object?["early_pickup"] as? Bool == true)
            precondition(object?["playback_pause"] as? Bool == true)
        }
        let decoder = JSONDecoder()
        decoder.keyDecodingStrategy = .convertFromSnakeCase
        try checkInvitation(start, decoder: decoder)
        try checkSpokenReplies(decoder)
        checkMediaDuringReply()
        for welcome in [#"{"kind":"ready"}"#, #"{"kind":"ready","thinking_mode_supported":true}"#] {
            let event = try decoder.decode(LiveConversation.Event.self, from: Data(welcome.utf8))
            let supported = event.thinkingModeSupported == true
            var updates = LiveConversation.ThinkingUpdates(lastSent: supported ? .off : nil)
            var previous = ThinkingMode.off
            for selection in [ThinkingMode.off, .on, .on, .auto, .off] {
                let update = try updates.update(to: selection)
                if supported && previous != selection {
                    guard case .string(let text) = update else { fatalError("Missing mode change") }
                    let fields = try JSONDecoder().decode([String: String].self, from: Data(text.utf8))
                    precondition(fields == ["kind": "thinking_mode", "mode": selection.rawValue])
                } else {
                    precondition(update == nil)
                }
                previous = selection
            }
        }
        print("Independent preferences, live handshake, capability negotiation and in-call mode changes passed.")
    }
}
