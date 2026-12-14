import CoreGraphics

/// Store the focal point in image coordinates so resizing the window preserves the composition.
struct ImagePlacement: Equatable {
    static let zoomRange: ClosedRange<CGFloat> = 1...8
    private(set) var zoom: CGFloat = 1
    private var focus = CGPoint(x: 0.5, y: 0.5)

    enum Mode { case fit, portrait }

    func frame(image: CGSize, in viewport: CGSize, mode: Mode) -> CGRect {
        guard image.width > 0, image.height > 0, viewport.width > 0, viewport.height > 0 else { return .zero }
        let horizontal = viewport.width / image.width
        let vertical = viewport.height / image.height
        let scale = zoom * (mode == .fit ? min(horizontal, vertical) : max(horizontal, vertical))
        let width = image.width * scale
        let height = image.height * scale
        return CGRect(x: origin(focus.x, length: width, available: viewport.width),
                      y: origin(focus.y, length: height, available: viewport.height),
                      width: width, height: height)
    }

    private func origin(_ focus: CGFloat, length: CGFloat, available: CGFloat) -> CGFloat {
        if length <= available { return (available - length) / 2 }
        return min(0, max(available - length, available / 2 - focus * length))
    }

    func adjusted(image: CGSize, in viewport: CGSize, mode: Mode, zoom proposed: CGFloat,
                  drag: CGSize = .zero, anchor: CGPoint? = nil) -> Self {
        let original = frame(image: image, in: viewport, mode: mode)
        guard !original.isEmpty else { return self }
        var next = self
        next.zoom = min(Self.zoomRange.upperBound, max(Self.zoomRange.lowerBound, proposed))
        let center = CGPoint(x: viewport.width / 2, y: viewport.height / 2)
        let pivot = anchor ?? center
        let ratio = next.zoom / zoom
        func focalPoint(_ mid: CGFloat, _ pivot: CGFloat, _ drag: CGFloat, _ origin: CGFloat, _ size: CGFloat) -> CGFloat {
            (pivot - origin + (mid - pivot - drag) / ratio) / size
        }
        next.focus = CGPoint(x: focalPoint(center.x, pivot.x, drag.width, original.minX, original.width),
                             y: focalPoint(center.y, pivot.y, drag.height, original.minY, original.height))
        // Commit the clamped position, so reversing a drag at an edge responds immediately.
        let visible = next.frame(image: image, in: viewport, mode: mode)
        next.focus = CGPoint(x: (center.x - visible.minX) / visible.width, y: (center.y - visible.minY) / visible.height)
        return next
    }

    func portraitCrop(image: CGSize) -> CGRect {
        let frame = frame(image: image, in: CGSize(width: 1, height: 1), mode: .portrait)
        guard !frame.isEmpty else { return .zero }
        let side = max(1, (min(image.width, image.height) / zoom).rounded())
        let scale = image.width / frame.width
        return CGRect(x: min(image.width - side, max(0, (-frame.minX * scale).rounded())),
                      y: min(image.height - side, max(0, (-frame.minY * scale).rounded())),
                      width: side, height: side)
    }
}
