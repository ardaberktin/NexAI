import AVFoundation
import CryptoKit
import Foundation

/// All capture graph changes and delegate calls are serialized, independent
/// of microphone recording. iOS shares one MultiCam session where available.
final class CameraCapture: @unchecked Sendable {
    private let queue = DispatchQueue(label: "nex.camera.capture", qos: .userInitiated)
    private var streams: [String: CameraStream] = [:]
    private let finalizing = DispatchGroup()

    func enrollmentSources(in scope: String) async throws -> [CameraSource] {
        guard await AVCaptureDevice.requestAccess(for: .video) else {
            throw NexError.capture("Allow camera access for Nex in Privacy & Security settings.")
        }
        try Task.checkCancellation()
        let sources = await discover(in: scope, forEnrollment: true)
        guard !sources.isEmpty else { throw NexError.capture("Connect a camera and try again.") }
        return sources
    }

    func discover(in scope: String, forEnrollment: Bool = false) async -> [CameraSource] {
        await withCheckedContinuation { completion in
            queue.async {
                var types: [AVCaptureDevice.DeviceType] = [.builtInWideAngleCamera, .external]
                #if os(macOS)
                types.append(.continuityCamera)
                #else
                types += [.builtInUltraWideCamera, .builtInTelephotoCamera]
                #endif
                let selection = AVCaptureDevice.DiscoverySession(deviceTypes: types, mediaType: .video,
                                                                   position: .unspecified)
                var devices = selection.devices
                if forEnrollment {
                    #if os(iOS)
                    let preferred = AVCaptureDevice.default(.builtInWideAngleCamera, for: .video, position: .front)
                    #else
                    let preferred = AVCaptureDevice.default(for: .video)
                    #endif
                    if let index = devices.firstIndex(where: { $0.uniqueID == preferred?.uniqueID }) {
                        let device = devices.remove(at: index)
                        devices.insert(device, at: 0)
                    }
                }
                completion.resume(returning: devices.map { device in
                    let id = SHA256.hash(data: Data((scope + ":" + device.uniqueID).utf8))
                    return CameraSource(id: id.map { String(format: "%02x", $0) }.joined(),
                                        name: String(device.localizedName.prefix(80)), deviceID: device.uniqueID)
                })
            }
        }
    }

    func start(_ recording: CameraSession, preview: CameraPreviewFeed? = nil,
               save: CameraStream.Save? = nil, event: @escaping CameraStream.Notify) {
        queue.async { [self] in
            do {
                guard let id = recording.source.deviceID, let device = AVCaptureDevice(uniqueID: id),
                      device.isConnected else { throw NexError.capture("This camera is disconnected.") }
                let session = try makeSession(for: device)
                let stream = try CameraStream(session: session, recording: recording, device: device,
                                              previewFeed: preview, finalizing: finalizing, save: save, event: event)
                try attach(stream, device: device)
                streams[recording.id] = stream
                if !session.isRunning { session.startRunning() }
                if !session.isRunning { event(.failure("The camera couldn’t start. Check camera access and other apps.")) }
            } catch {
                event(.failure(error.localizedDescription))
            }
        }
    }

    func stop(_ id: String) {
        queue.async { [self] in
            guard let stream = streams.removeValue(forKey: id) else { return }
            stream.finish()
            let session = stream.session
            if !streams.values.contains(where: { $0.session === session }) { session.stopRunning() }
            session.beginConfiguration()
            session.removeOutput(stream.output)
            session.removeInput(stream.input)
            session.commitConfiguration()
        }
    }

    func drain() async {
        await withCheckedContinuation { continuation in
            // Every queued stop must register its last writer before we wait.
            // Release the app's account binding only after encryption completes.
            queue.async { [self] in
                finalizing.notify(queue: queue) { continuation.resume() }
            }
        }
    }

    private func makeSession(for device: AVCaptureDevice) throws -> AVCaptureSession {
        #if os(iOS)
        if let current = streams.values.first?.session {
            guard current is AVCaptureMultiCamSession else {
                throw NexError.capture("Stop the current camera before using another on this device.")
            }
            return current
        }
        if AVCaptureMultiCamSession.isMultiCamSupported, device.formats.contains(where: \.isMultiCamSupported) {
            let multi = AVCaptureMultiCamSession()
            multi.automaticallyConfiguresApplicationAudioSession = false
            return multi
        }
        #endif
        let session = AVCaptureSession()
        #if os(iOS)
        session.automaticallyConfiguresApplicationAudioSession = false
        #endif
        return session
    }

    private func attach(_ stream: CameraStream, device: AVCaptureDevice) throws {
        let session = stream.session
        session.beginConfiguration()
        defer { session.commitConfiguration() }
        let unsupported = NexError.capture("These cameras can’t run together. Stop another camera and try again.")
        guard session.canAddInput(stream.input) else { throw unsupported }
        session.addInputWithNoConnections(stream.input)
        do {
            #if os(iOS)
            if session is AVCaptureMultiCamSession {
                let formats = device.formats.filter { $0.isMultiCamSupported }
                guard let format = formats.min(by: { Self.cost($0) < Self.cost($1) }) else { throw unsupported }
                try device.lockForConfiguration()
                device.activeFormat = format
                let fps: Int32 = 15
                if format.videoSupportedFrameRateRanges.contains(where: {
                    $0.minFrameRate <= Double(fps) && $0.maxFrameRate >= Double(fps)
                }) {
                    let interval = CMTime(value: 1, timescale: fps)
                    device.activeVideoMinFrameDuration = interval
                    stream.input.videoMinFrameDurationOverride = interval
                }
                device.unlockForConfiguration()
            } else if session.canSetSessionPreset(.vga640x480) {
                session.sessionPreset = .vga640x480
            }
            #else
            if session.canSetSessionPreset(.medium) { session.sessionPreset = .medium }
            #endif
            guard let port = stream.input.ports.first(where: { $0.mediaType == .video }),
                  session.canAddOutput(stream.output) else { throw unsupported }
            session.addOutputWithNoConnections(stream.output)
            let route = AVCaptureConnection(inputPorts: [port], output: stream.output)
            guard session.canAddConnection(route) else { throw unsupported }
            session.addConnection(route)
            #if os(iOS)
            if let multi = session as? AVCaptureMultiCamSession, multi.hardwareCost > 1 { throw unsupported }
            let rotation = AVCaptureDevice.RotationCoordinator(device: device, previewLayer: nil)
            let angle = rotation.videoRotationAngleForHorizonLevelCapture
            if route.isVideoRotationAngleSupported(angle) { route.videoRotationAngle = angle }
            #endif
            stream.output.setSampleBufferDelegate(stream, queue: queue)
        } catch {
            if session.outputs.contains(stream.output) { session.removeOutput(stream.output) }
            session.removeInput(stream.input)
            throw error
        }
    }

    private static func cost(_ format: AVCaptureDevice.Format) -> Int {
        let size = format.formatDescription.dimensions
        return abs(Int(size.width) - 640) + abs(Int(size.height) - 480)
    }
}
