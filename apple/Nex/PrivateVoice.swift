import AVFoundation
import Combine
import Foundation

@MainActor
final class PrivateVoice: ObservableObject {
    @Published private(set) var active = false
    @Published private(set) var status: String?
    @Published private(set) var remotePause = false
    private var current: PrivateVoiceStream?
    private var operation: Task<Void, Never>?
    private var monitor: Task<Void, Never>?
    private var generation = UUID()
    private weak var controller: Controller?

    func bind(_ api: NexAPI?, model: Controller) {
        stop()
        monitor?.cancel()
        controller = model
        remotePause = false
        model.pauseCaptureForPrivacy(false)
        status = nil
        #if os(macOS)
        PrivateVoiceDevice.trackLock()
        #endif
        guard let api else { return }
        monitor = Task { [weak self, weak model] in
            while !Task.isCancelled {
                if let model, self?.active == false,
                   self?.remotePause == true || model.capturingPrivateContext {
                    await self?.refreshPause(api)
                }
                do { try await Task.sleep(for: .seconds(1)) } catch { break }
            }
        }
    }

    // Preserve offline recording on transport failure. The archive also checks
    // capture timestamps on every upload, including retries from offline devices.
    func refreshPause(_ api: NexAPI) async {
        let opening = generation
        let state: [String: Bool]? = try? await api.get(PrivateVoicePath.base + "pause", timeout: 2)
        guard !Task.isCancelled, opening == generation, !active,
              let pause = state?["pause"], pause != remotePause else { return }
        remotePause = pause
        if pause { controller?.pauseForPrivateVoice() }
        else { controller?.pauseCaptureForPrivacy(false) }
    }

    func start(_ model: Controller) async {
        guard !active, !remotePause else { return }
        let id = UUID()
        generation = id
        active = true
        status = "Checking private voice access…"
        operation = Task { [self] in
            do {
                let api = try model.connection()
                let grant = try await authorize(api, model.privacy)
                guard let ticket = grant.ticket, let settings = grant.policy else {
                    throw NexError.connection("Private voice access was not granted.")
                }
                try Task.checkCancellation()
                let stream = PrivateVoiceStream(settings: settings, microphone: model.capture.preferredMicrophone)
                current = stream
                stream.update = { [weak self] text in
                    if self?.generation == id { self?.status = text }
                }
                model.pauseForPrivateVoice()
                await model.cameras.drainCapture()
                try Task.checkCancellation()
                try await stream.run(api: api, ticket: ticket, language: model.language.rawValue)
            } catch {
                guard generation == id else { return }
                let detail = (error as? NexError)?.errorDescription ?? "Private voice ended. No recorded fallback was used."
                stop(message: detail)
                return
            }
            if generation == id { stop() }
        }
    }

    private func authorize(_ api: NexAPI, _ privacy: AppPrivacy) async throws -> PrivateVoiceAuthorization {
        let path = PrivateVoicePath.base + "open"
        let body = ["launch": PrivateVoiceDevice.launch]
        let result: PrivateVoiceAuthorization = try await api.send(path, body: body)
        if !result.authentication { return result }
        return try await privacy.withBiometrics("Begin a private voice conversation") { context in
            let key = try OwnerKey.load(using: context, slot: api.biometricSlot)
            let proof = try await OwnerKey.proof(api, key: key, purpose: "private_voice", subject: PrivateVoiceDevice.launch)
            try Task.checkCancellation()
            return try await api.send(path, body: body.merging(proof) { _, value in value })
        }
    }

    func stop(message: String? = nil) {
        generation = UUID()
        operation?.cancel()
        operation = nil
        current?.stop()
        current = nil
        active = false
        if !remotePause { controller?.pauseCaptureForPrivacy(false) }
        status = message
    }

    func lock(_ model: Controller) async {
        stop()
        do {
            let _: [String: Bool] = try await model.connection().send(PrivateVoicePath.base + "lock", body: [String: Bool]())
            status = "Private voice access cleared."
        } catch { status = "Stopped here. Excalibur could not confirm the lock." }
    }
}

@MainActor
private final class PrivateVoiceStream {
    private let settings: PrivateVoicePolicy
    private let microphone: MicrophoneInput?
    private let audio = LiveAudio()
    private let presence = PrivatePresenceCamera()
    private var socket: URLSessionWebSocketTask?
    private var sender: Task<Void, Never>?
    private var heartbeat: Task<Void, Never>?
    private var route: NSObjectProtocol?
    private var stopped = false
    private var microphoneEnabled = false
    var update: ((String) -> Void)?

    init(settings: PrivateVoicePolicy, microphone: MicrophoneInput?) {
        self.settings = settings
        self.microphone = microphone
    }

    func run(api: NexAPI, ticket: String, language: String) async throws {
        guard await AVCaptureDevice.requestAccess(for: .audio) else {
            throw NexError.capture("Allow microphone access for private voice.")
        }
        try Task.checkCancellation()
        try await api.checkPrivacyVersion(live: true)
        try Task.checkCancellation()
        let task = try api.liveSocket(path: PrivateVoicePath.socket)
        socket = task
        task.resume()
        try await send(["ticket": ticket, "language": language, "zone": NexDate.timeZone], to: task)
        switch try await task.receive() {
        case .string(let welcome):
            let kind = try JSONDecoder().decode(Event.self, from: Data(welcome.utf8)).kind
            if kind == "face_unavailable" {
                throw NexError.capture("Install presence models on Excalibur and check face enrollment in Privacy.")
            }
            if kind == "speaker_unavailable" {
                throw NexError.capture("Install speaker separation models on Excalibur.")
            }
            guard kind == "private_ready" else { throw URLError(.badServerResponse) }
        default: throw URLError(.badServerResponse)
        }
        try Task.checkCancellation()
        if settings.needsCamera { try await presence.start() }
        try Task.checkCancellation()
        let (frames, sink) = AsyncThrowingStream<Data, Error>.makeStream(bufferingPolicy: .bufferingOldest(40))
        defer { sink.finish() }
        #if os(macOS)
        try await audio.start(output: sink, microphone: microphone)
        #else
        try audio.start(output: sink, microphone: microphone)
        #endif
        try Task.checkCancellation()
        route = NotificationCenter.default.addObserver(forName: audio.routeNotification, object: audio.routeObject,
                                                        queue: .main) { [weak self] _ in
            Task { @MainActor in
                if self?.canPlay == false { self?.audio.interrupt() }
            }
        }
        sender = Task {
            do {
                for try await frame in frames {
                    guard microphoneEnabled, canPlay else { audio.interrupt(); continue }
                    try await task.send(.data(frame))
                }
            } catch { if !Task.isCancelled { stop() } }
        }
        heartbeat = Task {
            do {
                while !Task.isCancelled {
                    let packet = Presence(locked: PrivateVoiceDevice.locked, headphones: PrivateVoiceDevice.headphones,
                                          jpeg: presence.jpeg)
                    try await send(packet, to: task)
                    try await Task.sleep(for: .milliseconds(850))
                }
            } catch { if !Task.isCancelled { stop() } }
        }
        while !stopped {
            switch try await task.receive() {
            case .data(let data):
                guard canPlay else { audio.interrupt(); continue }
                update?("Private voice is speaking")
                audio.play(data)
            case .string(let message):
                try handle(JSONDecoder().decode(Event.self, from: Data(message.utf8)).kind)
            @unknown default: throw URLError(.badServerResponse)
            }
        }
    }

    private struct Event: Decodable { let kind: String }
    private struct Presence: Encodable {
        let kind = "presence"
        let locked, headphones: Bool
        let jpeg: Data?
    }

    private var canPlay: Bool {
        (settings.locked || !PrivateVoiceDevice.locked) &&
            (!settings.headphones || PrivateVoiceDevice.headphones) &&
            (!settings.needsCamera || presence.jpeg != nil)
    }

    private func send<T: Encodable>(_ packet: T, to task: URLSessionWebSocketTask) async throws {
        let encoder = JSONEncoder()
        encoder.outputFormatting = .withoutEscapingSlashes
        try await task.send(.string(String(decoding: encoder.encode(packet), as: UTF8.self)))
    }

    private func handle(_ kind: String) throws {
        switch kind {
        case "paused":
            microphoneEnabled = false
            audio.interrupt()
            update?("Paused for privacy. Check presence, headphones and device lock.")
        case "turn":
            audio.interrupt()
            update?("Listening privately")
        case "listening":
            microphoneEnabled = true
            update?("Private voice is active")
        case "thinking": update?("Nex is thinking privately")
        case "unverified": update?("Speaker check failed. Try again when alone.")
        case "unrecognized": update?("No clear speech detected.")
        case "locked": throw NexError.capture("Private voice locked. Start a new conversation to resume.")
        case "unavailable": throw NexError.capture("The private voice model is unavailable.")
        default: throw URLError(.badServerResponse)
        }
    }

    func stop() {
        guard !stopped else { return }
        stopped = true
        if let route { NotificationCenter.default.removeObserver(route) }
        heartbeat?.cancel()
        sender?.cancel()
        audio.stop()
        presence.stop()
        socket?.cancel(with: .normalClosure, reason: nil)
        #if os(iOS)
        try? AVAudioSession.sharedInstance().setActive(false, options: .notifyOthersOnDeactivation)
        #endif
    }
}
