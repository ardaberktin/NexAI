import SwiftUI

extension AvatarDrawing {
    func polygon(_ points: [(Double, Double)]) -> Path {
        var path = Path()
        path.addLines(points.map { CGPoint(x: $0.0, y: $0.1) })
        path.closeSubpath()
        return path
    }

    func drawBackdrop(in context: GraphicsContext) {
        let rect = Path(CGRect(x: 0, y: 0, width: 100, height: 100))
        if character?.finish == .glow {
            context.fill(rect, with: .radialGradient(Gradient(colors: [palette.coat, Self.ink, .black]),
                center: CGPoint(x: 50, y: 47), startRadius: 22, endRadius: 58))
        } else {
            context.fill(rect, with: .linearGradient(Gradient(colors: [Self.cream, .white, palette.shine]),
                startPoint: .zero, endPoint: CGPoint(x: 80, y: 105)))
            if character?.finish == .comic {
                for x in stride(from: 2.0, through: 98, by: 6) {
                    for y in stride(from: 2.0, through: 98, by: 6) {
                        context.fill(oval(x, y, 2, 2), with: .color(palette.coat.opacity(0.35)))
                    }
                }
            }
        }
    }

    // Each side is drawn relative to its moving ear pivot.
    func drawEar(_ form: AvatarCharacter.Form, in context: GraphicsContext) {
        let colors = [palette.coat, palette.shadow]
        switch form {
        case .cat, .fox, .owl:
            let tip: Double = form == .owl ? 9 : 7
            let y: Double = form == .fox ? -21 : -18
            shaded(polygon([(-12, -7), (tip, y), (9, 9)]), in: context, colors)
            context.fill(polygon([(-5, -6), (tip - 2, y + 6), (6, 0)]), with: .color(palette.trim))
        case .bear:
            shaded(oval(1, -8, 22, 22), in: context, colors)
            context.fill(oval(1, -8, 13, 13), with: .color(palette.trim))
        case .rabbit:
            var ear = context
            ear.rotate(by: .degrees(18))
            shaded(oval(-5, -7, 13, 33), in: ear, colors)
            ear.fill(oval(-5, -8, 7, 24), with: .color(palette.trim))
        case .dog:
            shaded(oval(8, 10, 17, 38), in: context, colors)
        case .dragon:
            shaded(polygon([(-10, -5), (0, -22), (2, -12), (12, -15), (6, 6)]),
                   in: context, [palette.trim, palette.accent])
        case .robot, .alien:
            let x: Double = form == .robot ? 2 : -4
            var antenna = Path()
            antenna.move(to: CGPoint(x: -6, y: -6))
            antenna.addLine(to: CGPoint(x: x, y: -20))
            context.stroke(antenna, with: .color(Self.ink), lineWidth: 3)
            shaded(oval(x, -20, 8, 8), in: context, [palette.trim, palette.accent])
        case .penguin:
            break
        }
    }

    func drawBadge(_ badge: AvatarCharacter.Badge, in context: GraphicsContext) {
        let mark: Path
        switch badge {
        case .none: return
        case .star:
            sparkle(in: context, x: 50, y: 22, radius: 6, color: palette.trim)
            return
        case .heart:
            mark = polygon([(50, 27), (44, 21), (47, 18), (50, 20), (53, 18), (56, 21)])
        case .leaf:
            mark = polygon([(45, 26), (46, 20), (55, 17), (53, 24)])
        case .bolt:
            mark = polygon([(50, 17), (55, 17), (51, 21), (55, 21), (46, 28), (49, 23), (45, 23)])
        case .crown:
            mark = polygon([(44, 19), (47, 22), (50, 17), (53, 22), (56, 19), (55, 26), (45, 26)])
        case .moon:
            var moon = oval(50, 22, 10, 10)
            moon = moon.subtracting(oval(52, 20, 8.5, 8.5))
            mark = moon
        case .flower:
            for i in 0..<5 {
                let t = Double(i) * .pi * 0.4
                context.fill(oval(50 + 3 * sin(t), 22 + 3 * cos(t), 5, 5), with: .color(palette.trim))
            }
            mark = oval(50, 22, 4, 4)
        }
        shaded(mark, in: context, [palette.trim, palette.accent], width: 0.6)
    }

    func drawDetail(in context: GraphicsContext) {
        guard let character else { return }
        let accent = [palette.accent, palette.trim]
        for side in [-1.0, 1.0] {
            var face = context
            face.translateBy(x: 50, y: 0)
            face.scaleBy(x: side, y: 1)
            switch character.detail {
            case .glasses:
                face.stroke(oval(12, 43, 17, 15), with: .color(Self.ink), lineWidth: 1.5)
                face.fill(Path(CGRect(x: 0, y: 42, width: 3.5, height: 1.6)), with: .color(Self.ink))
            case .headphones:
                shaded(oval(30, 43, 10, 22), in: face, accent)
                face.fill(oval(31, 43, 4, 12), with: .color(palette.shadow))
            case .stripes:
                for y in [34.0, 41.0, 48.0] {
                    face.fill(polygon([(29, y), (22, y + 2), (29, y + 4)]), with: .color(palette.accent))
                }
            case .whiskers:
                for y in [45.0, 52.0] {
                    face.fill(polygon([(16, 49), (28, y), (28, y + 1.2)]), with: .color(Self.ink))
                }
            case .freckles:
                for x in [13.0, 16.0, 19.0] {
                    face.fill(oval(x, x == 16 ? 52 : 50, 1.7, 1.7), with: .color(palette.shadow))
                }
            case .none: break
            }
        }
    }

    func drawOutfit(_ outfit: AvatarCharacter.Outfit, in context: GraphicsContext) {
        for side in [-1.0, 1.0] {
            var body = context
            body.translateBy(x: 50, y: 0)
            body.scaleBy(x: side, y: 1)
            let shape: Path
            switch outfit {
            case .bow: shape = polygon([(0, 67), (10, 62), (10, 73)])
            case .cape: shape = polygon([(0, 66), (18, 61), (25, 84), (11, 80)])
            case .jacket: shape = polygon([(0, 76), (4, 65), (15, 62), (10, 70)])
            case .scarf: return
            }
            shaded(shape, in: body, [palette.accent, palette.trim], width: 1)
        }
        if outfit != .jacket { shaded(oval(50, 67, 6, 6), in: context, [palette.trim, palette.accent]) }
    }
}
