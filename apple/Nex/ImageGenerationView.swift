import SwiftUI

struct ImageGenerationView: View {
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @State private var visible = true

    var body: some View {
        TimelineView(.animation(minimumInterval: 1 / 24, paused: reduceMotion || !visible)) { timeline in
            let time = reduceMotion ? 0 : timeline.date.timeIntervalSinceReferenceDate
            Canvas { context, size in
                let side = size.width
                context.scaleBy(x: side, y: side)
                drawSky(&context, time: time)
                drawWaves(&context, time: time)
                drawStars(&context, time: time)
            }
            .overlay {
                Image(systemName: "photo")
                    .font(.system(size: 36, weight: .light))
                    .overlay(alignment: .topTrailing) {
                        Image(systemName: "sparkles")
                            .font(.system(size: 19, weight: .medium))
                            .scaleEffect(1 + 0.15 * sin(time * 2.4))
                            .offset(x: 12, y: -14)
                    }
                    .foregroundStyle(.white)
                    .shadow(color: .black.opacity(0.22), radius: 10, y: 3)
                    .offset(y: -5 + 3 * sin(time * 1.5))
            }
        }
        .aspectRatio(1, contentMode: .fit)
        .frame(maxWidth: 360)
        .clipShape(RoundedRectangle(cornerRadius: 20, style: .continuous))
        .overlay { RoundedRectangle(cornerRadius: 20).strokeBorder(.white.opacity(0.15)) }
        .onGeometryChange(for: Bool.self) { proxy in
            guard let bounds = proxy.bounds(of: .scrollView) else { return true }
            return bounds.intersects(proxy.frame(in: .local))
        } action: { visible = $0 }
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("Creating an image")
    }

    private func drawSky(_ context: inout GraphicsContext, time: Double) {
        let sky = Path(CGRect(x: 0, y: 0, width: 1, height: 1))
        context.fill(sky, with: .linearGradient(Gradient(colors: [
            Color(red: 0.06, green: 0.12, blue: 0.21), Color(red: 0.08, green: 0.35, blue: 0.40)
        ]), startPoint: .zero, endPoint: CGPoint(x: 0.8, y: 1)))
        let colors: [Color] = [.mint, .indigo, .cyan, .pink]
        for (index, color) in colors.enumerated() {
            let phase = time * 0.48 + Double(index) * .pi / 2
            let point = CGPoint(x: 0.5 + 0.47 * cos(phase), y: 0.48 + 0.38 * sin(phase * 1.5))
            context.fill(sky, with: .radialGradient(Gradient(colors: [color.opacity(0.7), color.opacity(0)]),
                                                   center: point, startRadius: 0, endRadius: 0.75))
        }
    }

    private func drawWaves(_ context: inout GraphicsContext, time: Double) {
        let colors: [Color] = [.cyan, .mint, .indigo, .teal]
        for (index, color) in colors.enumerated() {
            let phase = time * 0.65 + Double(index) * 1.6
            let y = 0.62 + Double(index) * 0.082
            var wave = Path()
            wave.move(to: CGPoint(x: 0, y: y + 0.11 * cos(phase)))
            wave.addCurve(to: CGPoint(x: 1, y: y - 0.15 * sin(phase)),
                          control1: CGPoint(x: 0.4, y: y + 0.27 * sin(phase)),
                          control2: CGPoint(x: 0.6, y: y - 0.3 * cos(phase)))
            wave.addLine(to: CGPoint(x: 1, y: 1))
            wave.addLine(to: CGPoint(x: 0, y: 1))
            wave.closeSubpath()
            context.fill(wave, with: .linearGradient(Gradient(colors: [
                color.opacity(0.46), Color(red: 0.03, green: 0.12, blue: 0.2).opacity(0.6)
            ]), startPoint: CGPoint(x: 0, y: y - 0.12), endPoint: CGPoint(x: 0.18, y: 1)))
            context.stroke(wave, with: .color(.white.opacity(0.16)), lineWidth: 0.002)
        }
    }

    private func drawStars(_ context: inout GraphicsContext, time: Double) {
        for index in 1...46 {
            let seed = Double(index)
            let phase = time * 0.8 + seed
            let x = (seed * 0.618).truncatingRemainder(dividingBy: 1)
            let y = 0.38 + 0.31 * sin(seed * 13) + 0.035 * sin(phase)
            let dot = CGRect(x: x, y: y, width: 0.005, height: 0.005)
            context.fill(Path(ellipseIn: dot), with: .color(.white.opacity(0.5 + 0.4 * cos(phase))))
        }
    }
}

struct GenerationRing: View {
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    var body: some View {
        TimelineView(.animation(minimumInterval: 1 / 24, paused: reduceMotion)) { timeline in
            Circle()
                .strokeBorder(AngularGradient(colors: [.mint, .cyan, .indigo, .pink, .mint], center: .center), lineWidth: 2)
                .rotationEffect(.radians(reduceMotion ? 0 : timeline.date.timeIntervalSinceReferenceDate * 1.8))
        }
        .allowsHitTesting(false)
        .accessibilityHidden(true)
    }
}
