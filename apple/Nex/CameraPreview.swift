import os
import SwiftUI
import VideoToolbox

/// Retain start order even when discovery refreshes or a second camera starts.
@MainActor
final class CameraPreviews: ObservableObject {
    enum Blocker { case workspace, session, sleep, screenLock }

    @Published private var active = [CameraPreviewFeed]()
    @Published private var blockers: Set<Blocker> = [.workspace]

    private var visible: Bool { blockers.isEmpty }

    var portrait: CameraPreviewFeed? {
        visible ? active.first { $0.session.mode == .record } : nil
    }

    subscript(source: CameraSource) -> CameraPreviewFeed? {
        guard visible, !source.server else { return nil }
        return active.first { $0.session.source.id == source.id }
    }

    func start(_ session: CameraSession) -> CameraPreviewFeed? {
        guard !session.source.server, session.mode != .off else { return nil }
        let feed = CameraPreviewFeed(session: session)
        feed.visible = visible
        active.append(feed)
        return feed
    }

    func stop(_ session: CameraSession) {
        guard let index = active.firstIndex(where: { $0.session.id == session.id }) else { return }
        active.remove(at: index).visible = false
    }

    // Waking a display must not unhide the feed while the Mac is still locked.
    func setBlocked(_ blocked: Bool, by reason: Blocker) {
        guard blocked != blockers.contains(reason) else { return }
        if blocked { blockers.insert(reason) } else { blockers.remove(reason) }
        for feed in active { feed.visible = visible }
    }
}

/// Share the camera's BGRA frame between visible layers. A busy UI replaces
/// its one pending frame instead of queuing work or holding up the recorder.
@MainActor
final class CameraPreviewFeed {
    let session: CameraSession
    private let layers = NSHashTable<CALayer>.weakObjects()
    private struct Pending {
        var subscription: UUID?
        var image: CGImage?
    }
    private nonisolated let pending = OSAllocatedUnfairLock(initialState: Pending())

    fileprivate var visible = false {
        didSet {
            updateDelivery()
            if !visible { display(nil) }
        }
    }

    init(session: CameraSession) { self.session = session }

    func attach(_ layer: CALayer) {
        layers.add(layer)
        updateDelivery()
    }

    func detach(_ layer: CALayer) {
        layers.remove(layer)
        layer.contents = nil
        updateDelivery()
    }

    private func updateDelivery() {
        let enabled = visible && layers.anyObject != nil
        pending.withLock {
            $0.subscription = enabled ? UUID() : nil
            if !enabled { $0.image = nil }
        }
    }

    nonisolated func offer(_ buffer: CVPixelBuffer) {
        guard let subscription = pending.withLock({ $0.subscription }) else { return }
        var image: CGImage?
        guard VTCreateCGImageFromCVPixelBuffer(buffer, options: nil, imageOut: &image) == noErr,
              let image else { return }
        let schedule = pending.withLock { state in
            guard state.subscription == subscription else { return false }
            let empty = state.image == nil
            state.image = image
            return empty
        }
        if schedule {
            DispatchQueue.main.async { [weak self] in self?.displayLatest() }
        }
    }

    private func displayLatest() {
        let image = pending.withLock { state in
            defer { state.image = nil }
            return state.image
        }
        if let image { display(image) }
    }

    private func display(_ image: CGImage?) {
        CATransaction.begin()
        CATransaction.setDisableActions(true)
        for layer in layers.allObjects { layer.contents = image }
        CATransaction.commit()
    }
}

struct LiveCameraPreview: View {
    let feed: CameraPreviewFeed
    var fill = false

    var body: some View {
        CameraSurface(feed: feed, fill: fill)
            .id(ObjectIdentifier(feed))
            .background(.black)
            .clipped()
            .privacySensitive()
            .accessibilityLabel("Live camera preview")
    }
}

private struct CameraSurface {
    let feed: CameraPreviewFeed
    let fill: Bool

    @MainActor func makeCoordinator() -> CameraPreviewFeed { feed }

    @MainActor func configure(_ layer: CALayer) {
        layer.contentsGravity = fill ? .resizeAspectFill : .resizeAspect
        layer.masksToBounds = true
        feed.attach(layer)
    }
}

#if os(macOS)
extension CameraSurface: NSViewRepresentable {
    func makeNSView(context: Context) -> NSView {
        let view = NSView()
        let layer = CALayer()
        view.layer = layer
        view.wantsLayer = true
        configure(layer)
        return view
    }

    func updateNSView(_ view: NSView, context: Context) {}

    static func dismantleNSView(_ view: NSView, coordinator: CameraPreviewFeed) {
        if let layer = view.layer { coordinator.detach(layer) }
    }
}
#else
extension CameraSurface: UIViewRepresentable {
    func makeUIView(context: Context) -> UIView {
        let view = UIView()
        view.isUserInteractionEnabled = false
        configure(view.layer)
        return view
    }

    func updateUIView(_ view: UIView, context: Context) {}

    static func dismantleUIView(_ view: UIView, coordinator: CameraPreviewFeed) {
        coordinator.detach(view.layer)
    }
}
#endif
