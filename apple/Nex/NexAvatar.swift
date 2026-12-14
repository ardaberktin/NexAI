import SwiftUI

extension EnvironmentValues {
    @Entry var avatarActivity: AvatarActivity = .idle
}

struct NexAvatar: View {
    let activity: AvatarActivity
    let size: CGFloat
    var animated = true
    var character: AvatarCharacter?
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @Environment(\.scenePhase) private var scene

    var body: some View {
        Group {
            if AvatarActivity.shouldAnimate(enabled: animated, reduceMotion: reduceMotion, active: scene == .active) {
                TimelineView(.animation(minimumInterval: 1.0 / 24)) { frame in
                    avatar(AvatarPose(activity, time: frame.date.timeIntervalSinceReferenceDate))
                }
            } else {
                avatar(AvatarPose(activity))
            }
        }
        .frame(width: size, height: size)
        .clipShape(Circle())
        .accessibilityHidden(true)
    }

    private func avatar(_ pose: AvatarPose) -> some View {
        Canvas { context, bounds in
            AvatarDrawing(pose: pose, character: character).draw(in: &context, size: bounds.width)
        }
    }
}

/// Draw in a 100-point circle. Small portraits use a tighter crop to keep the eyes legible.
struct AvatarDrawing {
    let pose: AvatarPose
    let character: AvatarCharacter?
    let palette: AvatarPalette

    init(pose: AvatarPose, character: AvatarCharacter? = nil) {
        self.pose = pose
        self.character = character
        palette = AvatarPalette(character)
    }

    static let ink = Color(red: 0.055, green: 0.115, blue: 0.15)
    static let cream = Color(red: 1, green: 0.93, blue: 0.81)

    func draw(in context: inout GraphicsContext, size: CGFloat) {
        context.scaleBy(x: size / 100, y: size / 100)
        drawBackdrop(in: context)
        if size <= 40 {
            context.translateBy(x: -19, y: -7)
            context.scaleBy(x: 1.38, y: 1.38)
        } else {
            if character != nil {
                // Leave room for long ears, antennae and head tilts inside the circular mask.
                context.translateBy(x: 4, y: 6)
                context.scaleBy(x: 0.92, y: 0.92)
            }
            context.fill(oval(50, 92, 38, 5), with: .color(palette.coat.opacity(0.21)))
            sparkle(in: context, x: 13, y: 62, radius: 2 + pose.pulse, color: palette.trim)
            sparkle(in: context, x: 86, y: 62, radius: 3 - pose.pulse, color: palette.coat)
        }
        drawCoat(in: context)
        let base = context
        context.translateBy(x: 50, y: 55 - pose.lift)
        context.rotate(by: .degrees(pose.tilt))
        context.translateBy(x: -50, y: -55)
        drawHood(in: context)
        drawFace(in: context)
        drawDetail(in: context)
        if size > 40 { drawActivity(in: context) }
        drawPaw(in: base, side: -1)
        drawPaw(in: base, side: 1)
    }

    func oval(_ x: Double, _ y: Double, _ width: Double, _ height: Double) -> Path {
        Path(ellipseIn: CGRect(x: x - width / 2, y: y - height / 2, width: width, height: height))
    }

    func shaded(_ shape: Path, in context: GraphicsContext, _ colors: [Color],
                edge: Color = Self.ink, width: Double = 1.3) {
        let box = shape.boundingRect
        if character?.finish == .comic {
            context.fill(shape, with: .color(colors[0]))
            context.stroke(shape, with: .color(Self.ink), lineWidth: width * 1.5)
        } else {
            context.fill(shape, with: .linearGradient(Gradient(colors: colors),
                startPoint: CGPoint(x: box.midX, y: box.minY), endPoint: CGPoint(x: box.midX, y: box.maxY)))
            let outline = character?.finish == .glow ? palette.shine : edge
            context.stroke(shape, with: .color(outline), lineWidth: width)
        }
    }

    func sparkle(in context: GraphicsContext, x: Double, y: Double, radius: Double, color: Color) {
        var star = Path()
        star.move(to: CGPoint(x: x, y: y - radius))
        for corner in [CGPoint(x: x + radius * 0.8, y: y), CGPoint(x: x, y: y + radius),
                       CGPoint(x: x - radius * 0.8, y: y), CGPoint(x: x, y: y - radius)] {
            star.addQuadCurve(to: corner, control: CGPoint(x: x, y: y))
        }
        context.fill(star, with: .color(color))
    }

    private func drawPaw(in context: GraphicsContext, side: Double) {
        var arm = context
        let raised = side < 0 ? pose.wave : 0
        arm.translateBy(x: 50 + side * (15 + raised / 20), y: 67 - pose.lift * 0.5)
        arm.rotate(by: .degrees(-side * (33 + raised + pose.lift * 2)))
        shaded(oval(0, 14, 10, 11), in: arm, [.white, Self.cream])
        shaded(oval(0, 6, 11, 15), in: arm, [palette.coat, palette.shadow])
        arm.fill(oval(0, 12, 9, 3), with: .color(palette.shine))
    }

    private func drawCoat(in context: GraphicsContext) {
        for x in [41.0, 59.0] {
            shaded(oval(x, 86, 15, 15), in: context, [palette.coat, palette.shadow])
            context.fill(oval(x, 90, 12, 3), with: .color(palette.shine.opacity(0.6)))
        }
        var body = context
        body.translateBy(x: 0, y: -pose.lift * 0.5)
        let coat = Path(roundedRect: CGRect(x: 32, y: 58, width: 36, height: 27), cornerRadius: 10)
        shaded(coat, in: body, [palette.shadow, palette.coat, palette.shadow])
        for y in [73.0, 79.0] {
            body.fill(oval(50, y, 2.8, 2.8), with: .color(palette.trim))
        }
        if let character, character.outfit != .scarf {
            drawOutfit(character.outfit, in: body)
            return
        }
        var scarf = body
        scarf.translateBy(x: 41, y: 65)
        scarf.rotate(by: .degrees(15 + pose.lift * 4))
        shaded(Path(roundedRect: CGRect(x: -4, y: 0, width: 8, height: 17), cornerRadius: 2),
               in: scarf, [palette.accent, palette.trim], width: 1)
        scarf.fill(Path(CGRect(x: -3.5, y: 12, width: 7, height: 2)), with: .color(Self.cream))
        shaded(oval(50, 64, 41, 12), in: body, [palette.accent, palette.trim, palette.accent])
    }

    private func drawActivity(in context: GraphicsContext) {
        switch pose.activity {
        case .thinking:
            for index in 0..<3 {
                let x = 42 + 8 * Double(index)
                let scale = 1 - abs(pose.pulse * 2 - Double(index)) * 0.3
                context.fill(oval(x, 9 - 3 * scale, 6 * scale, 6 * scale), with: .color(palette.coat))
            }
        case .listening:
            for radius in [5.0, 10.0] {
                var arc = Path()
                arc.addArc(center: CGPoint(x: 79, y: 35), radius: radius + pose.pulse * 2,
                           startAngle: .degrees(-50), endAngle: .degrees(50), clockwise: false)
                context.stroke(arc, with: .color(palette.coat), style: StrokeStyle(lineWidth: 2.4, lineCap: .round))
            }
        case .idle, .speaking:
            sparkle(in: context, x: 85, y: 34, radius: 3 + pose.pulse * 2, color: palette.trim)
        }
    }
}
