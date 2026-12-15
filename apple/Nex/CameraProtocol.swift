import Foundation

enum CameraMode: String, Codable {
    case off, observe, record
}

struct CameraSource: Identifiable {
    let id: String
    let name: String
    let deviceID: String?

    var server: Bool { deviceID == nil }
}

struct CameraSession {
    let source: CameraSource
    let mode: CameraMode
    let id: String
}

struct CameraFrame {
    let observed: Date
    let jpeg: Data
    let send: Bool
    var motion: CameraHandMotion?
}

struct CameraSegment: Codable {
    let id: String
    let session: String
    let source: String
    let name: String
    let observed: String
    let duration: Double
    let video: Data

    init(_ recording: CameraSession, started: Date, duration: Double, video: Data) {
        id = nexID()
        session = recording.id
        source = recording.source.id
        name = recording.source.name
        observed = NexDate.wire(started)
        self.duration = duration
        self.video = video
    }
}

struct CameraInventory: Decodable {
    struct Remote: Decodable {
        let source: String
        let name: String
        let mode: CameraMode
        let preview: Data?
    }

    let items: [Remote]
    let latencyMs: Double?
    let status: String
    let videoHours: Int
    let quotaMb: Int
    let usedMb: Double
    let memoryMb: Double?
    let cpuPercent: Double?
    let presenceEnabled: Bool?
}

struct CameraResponse: Decodable {
    let ok: Bool
    let session: String?
    let latencyMs: Double?

    func validate() throws {
        guard ok else { throw NexError.capture("The camera request wasn’t confirmed.") }
    }
}

extension NexAPI {
    func setCamera(_ source: CameraSource, mode: CameraMode, session: String? = nil) async throws -> String {
        struct Selection: Encodable {
            let source, name: String
            let mode: CameraMode
            let session: String?
        }
        let body = Selection(source: source.id, name: source.name, mode: mode, session: session)
        let result: CameraResponse = try await send("/v1/vision/session", body: body, timeout: mode == .off ? 4 : 12)
        try result.validate()
        if mode == .off { return "" }
        guard let id = result.session, UUID(uuidString: id) != nil else { throw URLError(.badServerResponse) }
        return id
    }

    func observeCamera(_ frame: CameraFrame, recording: CameraSession, presence: Bool = false) async throws -> Double? {
        struct Observation: Encodable {
            let session, source, name, observed: String
            let jpeg: Data
            let motion: CameraHandMotion?
        }
        let body = Observation(session: recording.id, source: recording.source.id, name: recording.source.name,
                               observed: NexDate.wire(frame.observed), jpeg: frame.jpeg,
                               motion: presence ? nil : frame.motion)
        let path = presence ? "/v1/vision/presence" : "/v1/vision/frame"
        let result: CameraResponse = try await send(path, body: body, timeout: presence ? 4 : 65)
        try result.validate()
        return result.latencyMs
    }

    func saveCameraStorage(hours: Int, megabytes: Int) async throws {
        let result: CameraResponse = try await send("/v1/vision/retention", method: "PUT",
                                                    body: ["video_hours": hours, "quota_mb": megabytes])
        try result.validate()
    }
}

/// Compare the current small luma grid to the last sampled scene. Accumulate
/// movement until the next permitted observation, even if the subject stops.
struct CameraSampling {
    private var previous: [UInt8] = []
    private var moved = false
    private var last = -Double.infinity

    mutating func sample(_ grid: [UInt8], seconds: Double, handMotion: Bool = false) -> Bool {
        if previous.count == grid.count, !grid.isEmpty {
            let changes = zip(grid, previous).filter { abs(Int($0) - Int($1)) >= 18 }.count
            moved = moved || changes * 12 >= grid.count
        }
        previous = grid
        guard handMotion || seconds - last >= (moved ? 8 : 45) else { return false }
        last = seconds
        moved = false
        return true
    }
}
