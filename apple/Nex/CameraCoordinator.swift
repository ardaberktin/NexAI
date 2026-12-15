import AVFoundation
import Combine
import Foundation
#if os(macOS)
import AppKit
#else
import UIKit
#endif

@MainActor
final class CameraCoordinator: ObservableObject {
    @Published private(set) var local = [CameraSource]()
    @Published private(set) var inventory: CameraInventory?
    @Published private(set) var starting = [String: UUID]()
    @Published private(set) var sessions = [String: CameraSession]()
    @Published private(set) var presenceEnabled = false
    @Published private(set) var latency: Double?
    @Published private(set) var problem: String?
    @Published var continueLocked = false
    @Published var privatePause = false {
        didSet { if privatePause { stopAll() } }
    }

    private let capture = CameraCapture()
    private(set) lazy var enrollment = FaceEnrollmentCamera(previews: previews, capture: capture)
    let uploads = CameraUploads()
    let previews = CameraPreviews()
    private var scope: String?
    private weak var api: NexAPI?
    private weak var privacy: AppPrivacy?
    private var observers = Set<AnyCancellable>()
    private var observations = [String: Task<Void, Never>]()
    private var leases = [String: Task<Void, Never>]()
    private var checks = [String: Task<Void, Never>]()
    private var stops = [UUID: Task<Void, Never>]()
    private var revision = UUID()

    #if os(macOS)
    private var screenObservers = Set<AnyCancellable>()

    init() {
        let workspace = NSWorkspace.shared.notificationCenter
        observe(.session, on: workspace, hide: NSWorkspace.sessionDidResignActiveNotification,
                show: NSWorkspace.sessionDidBecomeActiveNotification)
        observe(.sleep, on: workspace, hide: NSWorkspace.screensDidSleepNotification,
                show: NSWorkspace.screensDidWakeNotification)
        observe(.screenLock, on: DistributedNotificationCenter.default(),
                hide: .init("com.apple.screenIsLocked"), show: .init("com.apple.screenIsUnlocked"))
    }

    private func observe(_ reason: CameraPreviews.Blocker, on center: NotificationCenter,
                         hide: Notification.Name, show: Notification.Name) {
        center.publisher(for: hide).map { _ in true }
            .merge(with: center.publisher(for: show).map { _ in false })
            .receive(on: DispatchQueue.main)
            .sink { [weak self] hidden in
                self?.previews.setBlocked(hidden, by: reason)
                if hidden { self?.lock() }
            }.store(in: &screenObservers)
    }
    #endif

    var active: Bool { !sessions.isEmpty || !starting.isEmpty }
    var recording: Bool { sessions.values.contains { $0.mode == .record } }
    var remote: [CameraSource] {
        inventory?.items.map { CameraSource(id: $0.source, name: $0.name, deviceID: nil) } ?? []
    }

    func bind(_ connection: NexAPI?, scope: String?, spool: Spool, privacy: AppPrivacy) {
        stopAll()
        observers.removeAll()
        local = []
        inventory = nil
        latency = nil
        presenceEnabled = false
        problem = nil
        continueLocked = false
        previews.setBlocked(true, by: .workspace)
        self.privacy = privacy
        self.scope = scope
        api = connection
        uploads.bind(connection, spool: spool, scope: scope)
        guard connection != nil else { return }
        privacy.$access.sink { [weak self] access in
            if access != .unlocked { self?.lock() }
        }.store(in: &observers)
        privacy.$access.combineLatest(privacy.$connected)
            .sink { [weak self] access, connected in
                self?.previews.setBlocked(access != .unlocked || !connected, by: .workspace)
            }.store(in: &observers)
        #if os(iOS)
        NotificationCenter.default.publisher(for: UIApplication.didEnterBackgroundNotification)
            .sink { [weak self] _ in self?.stopAll() }.store(in: &observers)
        #endif
    }

    private func lock() {
        revision = UUID()
        enrollment.interrupt()
        inventory = nil
        starting.removeAll()
        if !continueLocked { stopAll() }
    }

    func enrollmentSources() async throws -> [CameraSource] {
        guard let scope, let privacy, privacy.unlocked, privacy.connected, !privatePause else {
            throw CancellationError()
        }
        let opening = revision
        if AVCaptureDevice.authorizationStatus(for: .video) == .notDetermined {
            _ = await privacy.autoLock.requestPermission {
                await AVCaptureDevice.requestAccess(for: .video)
            }
        }
        try Task.checkCancellation()
        guard AVCaptureDevice.authorizationStatus(for: .video) == .authorized else {
            throw NexError.capture("Allow camera access for Nex in Privacy & Security settings.")
        }
        let sources = await capture.discover(in: scope, forEnrollment: true)
        try Task.checkCancellation()
        guard opening == revision, privacy.unlocked, privacy.connected, !privatePause else {
            throw CancellationError()
        }
        guard !sources.isEmpty else { throw NexError.capture("Connect a camera and try again.") }
        return sources
    }

    func discover() async {
        guard let scope, privacy?.unlocked == true else { return }
        let sources = await capture.discover(in: scope)
        guard self.scope == scope, privacy?.unlocked == true else { return }
        local = sources
        await refresh()
    }

    func refresh() async {
        guard let api, privacy?.unlocked == true else { return }
        let opening = revision
        do {
            let snapshot: CameraInventory = try await api.get("/v1/vision/cameras")
            guard opening == revision, privacy?.unlocked == true, !Task.isCancelled else { return }
            if inventory == nil { problem = nil }
            inventory = snapshot
            presenceEnabled = snapshot.presenceEnabled == true
            uploads.retention = snapshot.videoHours
            if let ms = snapshot.latencyMs { latency = ms }
        } catch {
            if opening == revision && !Task.isCancelled { problem = error.localizedDescription }
        }
    }

    func start(_ source: CameraSource, mode: CameraMode) {
        guard let api, !privatePause, enrollment.feed == nil, mode != .off,
              privacy?.connected == true, privacy?.unlocked == true,
              sessions[source.id] == nil, starting[source.id] == nil else { return }
        guard inventory != nil else {
            problem = "Refresh the camera list and check the server status before starting."
            return
        }
        problem = nil
        let request = UUID()
        starting[source.id] = request
        Task { [self, api] in
            defer { if starting[source.id] == request { starting[source.id] = nil } }
            do {
                guard !privatePause, starting[source.id] == request else { return }
                if !source.server {
                    guard await AVCaptureDevice.requestAccess(for: .video) else {
                        throw NexError.capture("Allow camera access for Nex in Privacy & Security settings.")
                    }
                    if mode == .record { try await uploads.prepare() }
                }
                guard !privatePause, starting[source.id] == request, privacy?.unlocked == true else { return }
                let id = try await api.setCamera(source, mode: mode)
                guard !privatePause, starting[source.id] == request, privacy?.unlocked == true else {
                    _ = try? await api.setCamera(source, mode: .off, session: id)
                    return
                }
                let session = CameraSession(source: source, mode: mode, id: id)
                sessions[source.id] = session
                renew(session, api: api)
                if !source.server {
                    capture.start(session, preview: previews.start(session), trackMotion: true,
                                  save: { [weak self, weak api] segment in
                        guard let self, let api, self.api === api, !self.privatePause else { return }
                        if let failure = await self.uploads.enqueue(segment) {
                            self.fail(session, message: failure)
                        }
                    }) { [weak self, weak api] event in
                        Task { @MainActor in
                            guard let self, let api, self.api === api else { return }
                            self.handle(event, session: session, api: api)
                        }
                    }
                }
            } catch {
                if starting[source.id] == request { problem = error.localizedDescription }
            }
        }
    }

    func stop(_ source: CameraSource, remoteOverride: Bool = false) {
        starting[source.id] = nil
        let session = sessions.removeValue(forKey: source.id)
        if let session {
            observations.removeValue(forKey: session.id)?.cancel()
            leases.removeValue(forKey: session.id)?.cancel()
            checks.removeValue(forKey: session.id)?.cancel()
            previews.stop(session)
            if enrollment.feed?.session.id == session.id { enrollment.interrupt() }
            if !source.server { capture.stop(session.id) }
        }
        guard let api, session != nil || remoteOverride else { return }
        let request = UUID()
        stops[request] = Task {
            defer { stops[request] = nil }
            do {
                _ = try await api.setCamera(source, mode: .off, session: session?.id)
                if source.server, self.api === api, privacy?.unlocked == true {
                    Task { await refresh() }
                }
            } catch {
                if self.api === api {
                    problem = source.server ? "Server camera stop unconfirmed. It will time out without renewal."
                                            : "Camera stopped locally. The server couldn’t confirm the stop."
                }
            }
        }
    }

    func stopAll() {
        revision = UUID()
        starting.removeAll()
        for camera in Array(sessions.values) { stop(camera.source) }
        enrollment.interrupt()
    }

    func drainCapture() async {
        await capture.drain()
        for stop in Array(stops.values) { await stop.value }
    }

    private func renew(_ session: CameraSession, api: NexAPI) {
        leases[session.id] = Task { [weak self] in
            while !Task.isCancelled {
                do {
                    try await Task.sleep(for: .seconds(15))
                    let response: CameraResponse = try await api.send("/v1/vision/heartbeat",
                                                                      body: ["session": session.id], timeout: 8)
                    try response.validate()
                    if !session.source.server, !Task.isCancelled {
                        await self?.refreshPresence(api)
                    }
                } catch {
                    if !Task.isCancelled { self?.fail(session, message: "Camera stopped. The server connection expired.") }
                    return
                }
            }
        }
    }

    func profileChanged(_ profile: FaceProfile) {
        revision = UUID()
        presenceEnabled = profile.enrolled
    }

    // A different device may change enrollment while a camera is already
    // running and neither Settings nor the camera controls are on screen.
    private func refreshPresence(_ api: NexAPI) async {
        let opening = revision
        guard self.api === api, privacy?.unlocked == true, privacy?.connected == true,
              let profile: FaceProfile = try? await api.get(FaceProfile.path, timeout: 3),
              opening == revision, !Task.isCancelled else { return }
        presenceEnabled = profile.enrolled
    }

    private func fail(_ session: CameraSession, message: String) {
        guard sessions[session.source.id]?.id == session.id else { return }
        problem = message
        stop(session.source)
    }

    private func handle(_ event: CameraStream.Event, session: CameraSession, api: NexAPI) {
        guard sessions[session.source.id]?.id == session.id else { return }
        enrollment.receive(event, from: session)
        switch event {
        case .failure(let message):
            fail(session, message: message)
        case .frame(let frame):
            if presenceEnabled, checks[session.id] == nil {
                checks[session.id] = Task {
                    defer { checks[session.id] = nil }
                    do { _ = try await api.observeCamera(frame, recording: session, presence: true) }
                    catch { if !Task.isCancelled { problem = "Camera presence checks are unavailable." } }
                }
            }
            guard frame.send, observations[session.id] == nil else { return }
            observations[session.id] = Task {
                defer { observations[session.id] = nil }
                do {
                    let ms = try await api.observeCamera(frame, recording: session)
                    if !Task.isCancelled, let ms { latency = ms }
                } catch NexError.api(let code, let message) where (400..<500).contains(code) && code != 429 {
                    fail(session, message: message)
                } catch {
                    if !Task.isCancelled { problem = "Visual observations are delayed. Nex will retry with a fresh frame." }
                }
            }
        }
    }
}
