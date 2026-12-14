import Foundation

// Compile the production WebSocket messages independently from AVFoundation and microphone hardware.
enum LiveConversation {}

@main
enum LiveThinkingCheck {
    static func checkSpokenReplies(_ decoder: JSONDecoder) throws {
        let body = #"{"text":"Full explanation.","spoken_text":"Short answer.","language":"en","engine":"local_model","sources":[]}"#
        let reply = try decoder.decode(Reply.self, from: Data(body.utf8))
        precondition(reply.voiceText == "Short answer." && reply.text == "Full explanation.")
        let legacy = Reply(text: "Earlier answer.", language: "en", sources: [], engine: "local_model")
        precondition(legacy.voiceText == legacy.text)
        let gated = Reply(text: "Hidden.", language: "en", sources: [], engine: "private_request", spokenText: "Hidden.")
        precondition(gated.voiceText.isEmpty)
        let stream = #"{"kind":"speech","speech_complete":true}"#
        let event = try decoder.decode(VoiceStreamEvent.self, from: Data(stream.utf8))
        precondition(event.speechComplete == true)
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
        try checkSpokenReplies(decoder)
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
