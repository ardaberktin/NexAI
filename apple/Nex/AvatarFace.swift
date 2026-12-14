import SwiftUI

extension AvatarDrawing {
    func drawHood(in context: GraphicsContext) {
        for side in [-1.0, 1.0] {
            var ear = context
            ear.translateBy(x: 50 + side * 20, y: 30)
            ear.scaleBy(x: side, y: 1)
            ear.rotate(by: .degrees(pose.ear))
            if let character { drawEar(character.form, in: ear) }
            else { drawEar(in: ear) }
        }

        var hood = Path()
        hood.move(to: CGPoint(x: 50, y: 14))
        hood.addCurve(to: CGPoint(x: 81, y: 44), control1: CGPoint(x: 69, y: 14), control2: CGPoint(x: 80, y: 27))
        hood.addCurve(to: CGPoint(x: 50, y: 65), control1: CGPoint(x: 82, y: 61), control2: CGPoint(x: 66, y: 65))
        hood.addCurve(to: CGPoint(x: 19, y: 44), control1: CGPoint(x: 34, y: 65), control2: CGPoint(x: 18, y: 61))
        hood.addCurve(to: CGPoint(x: 50, y: 14), control1: CGPoint(x: 20, y: 27), control2: CGPoint(x: 31, y: 14))
        if character?.form == .robot {
            hood = Path(roundedRect: CGRect(x: 19, y: 15, width: 62, height: 49), cornerRadius: 14)
        }
        shaded(hood, in: context, [palette.coat, palette.shadow, palette.coat], width: 1.7)
        var seam = Path()
        seam.move(to: CGPoint(x: 29, y: 27))
        seam.addQuadCurve(to: CGPoint(x: 43, y: 18), control: CGPoint(x: 34, y: 20))
        context.stroke(seam, with: .color(palette.shine.opacity(0.46)), style: StrokeStyle(lineWidth: 2, lineCap: .round))
        if let character {
            drawBadge(character.badge, in: context)
            return
        }
        sparkle(in: context, x: 50, y: 22, radius: 6, color: palette.trim)
        for side in [-1.0, 1.0] {
            context.fill(oval(50 + 7 * side, 23, 2, 2), with: .color(Self.cream))
        }
    }

    private func drawEar(in context: GraphicsContext) {
        var ear = Path()
        ear.move(to: CGPoint(x: -12, y: -7))
        ear.addQuadCurve(to: CGPoint(x: 4, y: -20), control: CGPoint(x: -3, y: -19))
        ear.addCurve(to: CGPoint(x: 7, y: 6), control1: CGPoint(x: 11, y: -22), control2: CGPoint(x: 10, y: 0))
        ear.closeSubpath()
        shaded(ear, in: context, [palette.coat, palette.shadow], width: 1.6)
        var inner = Path()
        inner.move(to: CGPoint(x: -6, y: -6))
        inner.addQuadCurve(to: CGPoint(x: 4, y: -15), control: CGPoint(x: -2, y: -12))
        inner.addQuadCurve(to: CGPoint(x: 4, y: 0), control: CGPoint(x: 7, y: -11))
        inner.closeSubpath()
        context.fill(inner, with: .color(palette.shine))
    }

    func drawFace(in context: GraphicsContext) {
        var face = Path()
        face.move(to: CGPoint(x: 50, y: 32))
        face.addCurve(to: CGPoint(x: 75, y: 46), control1: CGPoint(x: 63, y: 24), control2: CGPoint(x: 75, y: 32))
        face.addCurve(to: CGPoint(x: 50, y: 61), control1: CGPoint(x: 75, y: 56), control2: CGPoint(x: 65, y: 61))
        face.addCurve(to: CGPoint(x: 25, y: 46), control1: CGPoint(x: 35, y: 61), control2: CGPoint(x: 25, y: 56))
        face.addCurve(to: CGPoint(x: 50, y: 32), control1: CGPoint(x: 25, y: 32), control2: CGPoint(x: 37, y: 24))
        if character?.form == .robot {
            face = Path(roundedRect: CGRect(x: 25, y: 29, width: 50, height: 29), cornerRadius: 9)
        }
        shaded(face, in: context, [Self.cream, .white, Self.cream],
               edge: palette.shine.opacity(0.85), width: 1.6)
        var features = context
        features.translateBy(x: pose.gaze, y: pose.activity == .thinking ? -2 : 0)
        for side in [-1.0, 1.0] {
            let blush = oval(50 + 17 * side, 49, 7.5, 4.8)
            features.fill(blush, with: .color(palette.accent.opacity(0.4)))
            drawEye(in: features, x: 50 + 12 * side)
        }
        drawMuzzle(in: features)
    }

    private func drawEye(in context: GraphicsContext, x: Double) {
        if pose.eyeHeight < 0.32 {
            var lid = Path()
            lid.move(to: CGPoint(x: x - 3.3, y: 44))
            lid.addQuadCurve(to: CGPoint(x: x + 3.3, y: 44), control: CGPoint(x: x, y: 41))
            context.stroke(lid, with: .color(Self.ink), style: StrokeStyle(lineWidth: 1.9, lineCap: .round))
            return
        }
        var eye = context
        eye.translateBy(x: x, y: 43)
        eye.scaleBy(x: 1, y: pose.eyeHeight)
        eye.fill(oval(0, 0, 6.9, 8.5), with: .color(Self.ink))
        eye.fill(oval(0.5, 2, 3.8, 2.1), with: .color(palette.coat))
        eye.fill(oval(-1, -1.8, 2.5, 2.5), with: .color(.white))
        eye.fill(oval(1.5, 1.6, 1.2, 1.2), with: .color(palette.shine))
    }

    private func drawMuzzle(in context: GraphicsContext) {
        context.fill(oval(50, 51, 19, 12), with: .color(.white.opacity(0.87)))
        if character?.form == .owl || character?.form == .penguin {
            let beak = polygon([(46, 46), (54, 46), (50, 52 + pose.mouth)])
            shaded(beak, in: context, [palette.trim, palette.accent], width: 0.8)
            return
        }
        if character?.form != .robot && character?.form != .alien {
            context.fill(oval(50, 47, 4.6, 3.4), with: .color(Self.ink))
        }
        if pose.activity == .speaking {
            context.fill(oval(50, 51.6, 7.5, pose.mouth + 1), with: .color(Self.ink))
            context.fill(oval(50, 52.7, 4, pose.mouth * 0.48), with: .color(palette.accent))
        } else if pose.activity == .thinking {
            context.fill(oval(50, 52, 3.2, 3.2), with: .color(Self.ink))
        } else {
            var smile = Path()
            smile.move(to: CGPoint(x: 45, y: 51))
            smile.addQuadCurve(to: CGPoint(x: 50, y: 50), control: CGPoint(x: 47, y: 54))
            smile.addQuadCurve(to: CGPoint(x: 55, y: 51), control: CGPoint(x: 53, y: 54))
            context.stroke(smile, with: .color(Self.ink), style: StrokeStyle(lineWidth: 1.6, lineCap: .round))
        }
    }
}
