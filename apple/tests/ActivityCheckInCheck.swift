import Foundation

// Run the real claim and playback sequence without a workspace, microphone or speaker.
@MainActor
final class NexAPI {
    var claim = #"{"prompt":"public","invitation":"ticket","message":"private"}"#
    var confirmation: String? = #"{"authorized":true}"#
    var unlocked = true
    var events = [String]()
    var didConfirm: () -> Void = {}

    func send<T: Decodable, Body: Encodable>(_ path: String, body: Body, timeout: Double = 12) async throws -> T {
        let request = try JSONSerialization.jsonObject(with: JSONEncoder().encode(body)) as! [String: Any]
        precondition(request["unlocked"] as? Bool == unlocked && request.count == 2)
        let response: String
        switch path {
        case "/v1/privacy/check-in":
            precondition(request["revalidate"] as? Bool == true)
            events.append("claim")
            response = claim
        case "/v1/privacy/check-in/confirm":
            precondition(request["id"] as? String == "ticket")
            events.append("confirm")
            didConfirm()
            guard let confirmation else { throw URLError(.timedOut) }
            response = confirmation
        default:
            preconditionFailure("Unexpected check-in route")
        }
        return try JSONDecoder().decode(T.self, from: Data(response.utf8))
    }
}

@MainActor
final class Controller {
    let api = NexAPI()
    var canStartChatSpeech = true
    var playingInvitation: String?
    var privateVoice = (active: false, remotePause: false)
    var current = true
    var dismissDuringSynthesis = false
    var synthesisUnavailable = false
    var dismissDuringPlayback = false

    func serverSpeech(_ text: String, language: String, using api: NexAPI) async throws -> Data {
        precondition(api === self.api && text == "public")
        api.events.append("synthesize")
        if dismissDuringSynthesis { current = false }
        if synthesisUnavailable { throw URLError(.cannotConnectToHost) }
        return Data([1])
    }

    func playSpeech(_ audio: Data?, text: String, language: String, invitation: String) {
        precondition(text == "public" && invitation == "ticket")
        api.events.append(audio == nil ? "device" : "play")
        if dismissDuringPlayback {
            playingInvitation = invitation
            current = false
        }
    }

    func stopPlayback() {
        api.events.append("stop")
        playingInvitation = nil
    }
}

@main
@MainActor
enum ActivityCheckInCheck {
    static func exercise(_ expected: [String], configure: (Controller) -> Void = { _ in }) async throws {
        let model = Controller()
        configure(model)
        let api = model.api
        let item = try await ActivityCheckIn.claim(using: api, unlocked: api.unlocked)
        await item.playInvitation(on: model, using: api, unlocked: api.unlocked, language: "en") { model.current }
        precondition(api.events == ["claim"] + expected, "Unexpected sequence \(api.events)")
    }

    static func main() async throws {
        try await exercise([]) { $0.api.claim = #"{"message":"private"}"# }
        try await exercise([]) { $0.api.claim = #"{"prompt":"public"}"# }
        try await exercise([]) { $0.api.claim = #"{"prompt":"public","invitation":""}"# }
        try await exercise(["synthesize"]) { $0.dismissDuringSynthesis = true }

        let checked = ["synthesize", "confirm"]
        for reply in [nil, "{}", #"{"authorized":false}"#, #"{"authorized":"yes"}"#] {
            try await exercise(checked) { $0.api.confirmation = reply }
        }
        try await exercise(checked) { model in
            model.api.didConfirm = { [weak model] in model?.canStartChatSpeech = false }
        }
        try await exercise(checked) { model in
            model.api.didConfirm = { [weak model] in model?.current = false }
        }
        try await exercise(checked) { model in
            model.synthesisUnavailable = true
            model.api.confirmation = nil
        }
        try await exercise(checked + ["play"])
        try await exercise(checked + ["play"]) { $0.api.unlocked = false }
        try await exercise(checked + ["device"]) { $0.synthesisUnavailable = true }
        try await exercise(checked + ["play", "stop"]) { $0.dismissDuringPlayback = true }
        print("Activity check-in delivery checks passed.")
    }
}
