import SwiftUI

struct ImageStage: View {
    let image: CGImage
    let mode: ImagePlacement.Mode
    @Binding var placement: ImagePlacement
    @GestureState private var preview: ImagePlacement?
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @State private var viewportSize = CGSize(width: 1, height: 1)
    private var current: ImagePlacement { preview ?? placement }

    var body: some View {
        VStack(spacing: 0) {
            canvas
            ImageZoomControls(placement: $placement, image: image, mode: mode, viewport: viewportSize)
                .padding(.vertical, 8)
        }
    }

    private var canvas: some View {
        GeometryReader { proxy in
            let size = proxy.size
            let side = max(1, min(size.width, size.height) - 40)
            let viewport = mode == .fit ? size : CGSize(width: side, height: side)
            let frame = current.frame(image: image.pixelSize, in: viewport, mode: mode)
            ZStack {
                Color.black
                Image(decorative: image, scale: 1)
                    .resizable()
                    .frame(width: frame.width, height: frame.height)
                    .offset(x: frame.midX - viewport.width / 2, y: frame.midY - viewport.height / 2)
                if mode == .portrait {
                    PortraitMask(diameter: side)
                        .fill(.black.opacity(0.68), style: FillStyle(eoFill: true))
                        .overlay {
                            Circle().strokeBorder(.white, lineWidth: 1.5).frame(width: side, height: side)
                        }
                        .allowsHitTesting(false)
                }
            }
            .frame(width: size.width, height: size.height)
            .clipped()
            .onChange(of: viewport, initial: true) { viewportSize = viewport }
            .contentShape(Rectangle())
            .gesture(manipulation(viewport: viewport, size: size))
            .simultaneousGesture(SpatialTapGesture(count: 2).onEnded { tap in
                let anchor = relativePoint(tap.location, viewport: viewport, size: size)
                withAnimation(reduceMotion ? nil : .snappy(duration: 0.26)) {
                    placement = placement.zoom > 1 ? ImagePlacement() :
                        placement.adjusted(image: image.pixelSize, in: viewport, mode: mode, zoom: 2.5, anchor: anchor)
                }
            })
            .accessibilityElement(children: .ignore)
            .accessibilityLabel(mode == .portrait ? "Position Nex’s picture" : "Generated image")
            .accessibilityHint("Double tap to zoom or reset. Drag to move the image.")
            .accessibilityAction(named: "Move left") { move(-1, 0, in: viewport) }
            .accessibilityAction(named: "Move right") { move(1, 0, in: viewport) }
            .accessibilityAction(named: "Move up") { move(0, -1, in: viewport) }
            .accessibilityAction(named: "Move down") { move(0, 1, in: viewport) }
        }
    }

    private func relativePoint(_ point: CGPoint, viewport: CGSize, size: CGSize) -> CGPoint {
        CGPoint(x: point.x - (size.width - viewport.width) / 2, y: point.y - (size.height - viewport.height) / 2)
    }

    private func manipulation(viewport: CGSize, size: CGSize) -> some Gesture {
        let gesture = MagnifyGesture().simultaneously(with: DragGesture(minimumDistance: 2))
        func adjusted(_ value: SimultaneousGesture<MagnifyGesture, DragGesture>.Value) -> ImagePlacement {
            let anchor = value.first.map {
                relativePoint(CGPoint(x: $0.startAnchor.x * size.width, y: $0.startAnchor.y * size.height),
                              viewport: viewport, size: size)
            }
            return placement.adjusted(image: image.pixelSize, in: viewport, mode: mode,
                                      zoom: placement.zoom * (value.first?.magnification ?? 1),
                                      drag: value.second?.translation ?? .zero, anchor: anchor)
        }
        return gesture.updating($preview) { value, state, _ in state = adjusted(value) }
            .onEnded { placement = adjusted($0) }
    }

    private func move(_ x: CGFloat, _ y: CGFloat, in size: CGSize) {
        placement = placement.adjusted(image: image.pixelSize, in: size, mode: mode, zoom: placement.zoom,
                                       drag: CGSize(width: x * size.width / 10, height: y * size.height / 10))
    }
}

private struct PortraitMask: Shape {
    let diameter: CGFloat

    func path(in rect: CGRect) -> Path {
        var path = Path(rect)
        path.addEllipse(in: CGRect(x: rect.midX - diameter / 2, y: rect.midY - diameter / 2,
                                   width: diameter, height: diameter))
        return path
    }
}

private struct ImageZoomControls: View {
    @Binding var placement: ImagePlacement
    let image: CGImage
    let mode: ImagePlacement.Mode
    let viewport: CGSize

    var body: some View {
        HStack(spacing: 8) {
            zoomButton("Zoom out", symbol: "minus.magnifyingglass", factor: 1 / 1.35)
                .disabled(placement.zoom <= ImagePlacement.zoomRange.lowerBound)
            Slider(value: Binding(get: { placement.zoom }, set: changeZoom), in: ImagePlacement.zoomRange)
                .accessibilityLabel("Zoom")
                .accessibilityValue(Double(placement.zoom).formatted(.percent.precision(.fractionLength(0))))
            zoomButton("Zoom in", symbol: "plus.magnifyingglass", factor: 1.35)
                .disabled(placement.zoom >= ImagePlacement.zoomRange.upperBound)
            Button("Reset", systemImage: "arrow.counterclockwise") { placement = ImagePlacement() }
                .labelStyle(.iconOnly)
                .frame(width: 36, height: 44)
                .disabled(placement == ImagePlacement())
                .help("Reset zoom and position")
        }
        .buttonStyle(.plain)
        .font(.system(size: 17, weight: .medium))
        .frame(maxWidth: 380)
        .padding(.horizontal, 14)
    }

    private func zoomButton(_ name: LocalizedStringKey, symbol: String, factor: CGFloat) -> some View {
        Button { changeZoom(placement.zoom * factor) } label: {
            Label(name, systemImage: symbol).labelStyle(.iconOnly)
                .frame(width: 40, height: 44).contentShape(Rectangle())
        }
        .help(Text(name))
    }

    private func changeZoom(_ zoom: CGFloat) {
        placement = placement.adjusted(image: image.pixelSize, in: viewport, mode: mode, zoom: zoom)
    }
}
