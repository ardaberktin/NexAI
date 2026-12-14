import AVFoundation
import Combine
import CoreImage
import Foundation
#if os(macOS)
import AppKit
import CoreAudio
#else
import UIKit
#endif

@MainActor
enum PrivateVoiceDevice {
    static let launch = UUID().uuidString.lowercased()

    #if os(macOS)
    private static var lockedScreen = false
    private static var observers = Set<AnyCancellable>()
    static var locked: Bool { lockedScreen }

    static func trackLock() {
        guard observers.isEmpty else { return }
        let workspace = NSWorkspace.shared.notificationCenter
        let system = DistributedNotificationCenter.default()
        Publishers.Merge3(
            workspace.publisher(for: NSWorkspace.sessionDidResignActiveNotification),
            workspace.publisher(for: NSWorkspace.screensDidSleepNotification),
            system.publisher(for: .init("com.apple.screenIsLocked"))
        ).receive(on: DispatchQueue.main).sink { _ in lockedScreen = true }.store(in: &observers)
        Publishers.Merge(
            workspace.publisher(for: NSWorkspace.sessionDidBecomeActiveNotification),
            system.publisher(for: .init("com.apple.screenIsUnlocked"))
        ).receive(on: DispatchQueue.main).sink { _ in lockedScreen = false }.store(in: &observers)
    }

    static var headphones: Bool {
        guard let output = property(kAudioHardwarePropertyDefaultOutputDevice,
                                    of: AudioObjectID(kAudioObjectSystemObject), scope: kAudioObjectPropertyScopeGlobal)
        else { return false }
        // Require a positive headphone port report. Bluetooth speakers and
        // unclassified external outputs must not be treated as headphones.
        return property(kAudioDevicePropertyDataSource, of: output,
                        scope: kAudioObjectPropertyScopeOutput) == 0x6864706E // 'hdpn'
    }

    private static func property(_ selector: AudioObjectPropertySelector, of device: AudioObjectID,
                                 scope: AudioObjectPropertyScope) -> UInt32? {
        var address = AudioObjectPropertyAddress(mSelector: selector, mScope: scope,
                                                 mElement: kAudioObjectPropertyElementMain)
        var value: UInt32 = 0
        var size = UInt32(MemoryLayout<UInt32>.size)
        return AudioObjectGetPropertyData(device, &address, 0, nil, &size, &value) == noErr ? value : nil
    }
    #else
    static var locked: Bool {
        !UIApplication.shared.isProtectedDataAvailable || UIApplication.shared.applicationState != .active
    }

    static var headphones: Bool {
        let outputs = AVAudioSession.sharedInstance().currentRoute.outputs
        return !outputs.isEmpty && outputs.allSatisfy { $0.portType == .headphones }
    }
    #endif
}

/// Only short-lived preview frames. This capture has no server recording session,
/// file writer, image history or activity observation callback.
@MainActor
final class PrivatePresenceCamera {
    private let capture = CameraCapture()
    private var session: String?
    private var frame: (Date, Data)?

    var jpeg: Data? {
        guard let (date, data) = frame, Date.now.timeIntervalSince(date) < 1.8 else { return nil }
        return data
    }

    func start() async throws {
        guard await AVCaptureDevice.requestAccess(for: .video) else {
            throw NexError.capture("Camera access is required by your private conversation settings.")
        }
        #if os(iOS)
        let camera = AVCaptureDevice.default(.builtInWideAngleCamera, for: .video, position: .front)
        #else
        let camera = AVCaptureDevice.default(for: .video)
        #endif
        guard let camera else { throw NexError.capture("A camera is required for your presence checks.") }
        try Task.checkCancellation()
        let id = UUID().uuidString
        session = id
        let source = CameraSource(id: id, name: camera.localizedName, deviceID: camera.uniqueID)
        let context = CIContext(options: [.cacheIntermediates: false])
        capture.start(CameraSession(source: source, mode: .observe, id: id)) { [weak self] event in
            guard case .frame(let frame) = event, let image = CIImage(data: frame.jpeg) else { return }
            let scale = min(1, 320 / max(image.extent.width, image.extent.height))
            let thumbnail = image.transformed(by: CGAffineTransform(scaleX: scale, y: scale))
            let quality = CIImageRepresentationOption(rawValue: kCGImageDestinationLossyCompressionQuality as String)
            guard let jpeg = context.jpegRepresentation(of: thumbnail, colorSpace: CGColorSpaceCreateDeviceRGB(),
                                                        options: [quality: 0.45]), jpeg.count <= 20_000 else { return }
            Task { @MainActor in
                if self?.session == id { self?.frame = (frame.observed, jpeg) }
            }
        }
    }

    func stop() {
        if let session { capture.stop(session) }
        self.session = nil
        frame = nil
    }
}
