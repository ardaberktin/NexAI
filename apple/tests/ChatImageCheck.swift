import Foundation
import ImageIO

@main
enum ChatImageCheck {
    static let wide = CGSize(width: 800, height: 400)
    static let square = CGSize(width: 320, height: 320)

    static func main() async throws {
        let initial = ImagePlacement()
        precondition(initial.frame(image: wide, in: square, mode: .fit) == CGRect(x: 0, y: 80, width: 320, height: 160))
        precondition(initial.portraitCrop(image: wide) == CGRect(x: 200, y: 0, width: 400, height: 400))

        let anchored = initial.adjusted(image: wide, in: square, mode: .fit, zoom: 2, anchor: CGPoint(x: 80, y: 160))
        precondition(anchored.frame(image: wide, in: square, mode: .fit) == CGRect(x: -80, y: 0, width: 640, height: 320))
        let edge = anchored.adjusted(image: wide, in: square, mode: .fit, zoom: 2, drag: CGSize(width: -900, height: 9))
        precondition(edge.frame(image: wide, in: square, mode: .fit).maxX == square.width)
        let reset = edge.adjusted(image: wide, in: square, mode: .fit, zoom: 0.5)
        precondition(reset == initial)
        try await checkCrop()
    }

    static func checkCrop() async throws {
        let tall = CGSize(width: 400, height: 800)
        let placement = ImagePlacement().adjusted(image: tall, in: square, mode: .portrait, zoom: 2,
                                                 drag: CGSize(width: 1000, height: -1000))
        precondition(placement.portraitCrop(image: tall) == CGRect(x: 0, y: 600, width: 200, height: 200))
        let limit = placement.adjusted(image: tall, in: square, mode: .portrait, zoom: 20)
        precondition(limit.zoom == 8 && limit.portraitCrop(image: tall).width == 50)

        // Only the bottom left of the test image is green. Verify the encoded pixels, including Y direction.
        let context = CGContext(data: nil, width: 400, height: 800, bitsPerComponent: 8, bytesPerRow: 0,
                                space: CGColorSpaceCreateDeviceRGB(), bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue)!
        context.setFillColor(red: 1, green: 0, blue: 0, alpha: 1)
        context.fill(CGRect(origin: .zero, size: tall))
        context.setFillColor(red: 0, green: 1, blue: 0, alpha: 1)
        context.fill(CGRect(x: 0, y: 0, width: 200, height: 200))
        let data = try await PictureSource.encode(context.makeImage()!, placement: placement)
        let output = try await PictureSource.load(data).image
        precondition(output.width == 200 && output.height == 200)
        let sample = CGContext(data: nil, width: 1, height: 1, bitsPerComponent: 8, bytesPerRow: 4,
                               space: CGColorSpaceCreateDeviceRGB(), bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue)!
        sample.interpolationQuality = .high
        sample.draw(output, in: CGRect(x: 0, y: 0, width: 1, height: 1))
        let pixel = sample.data!.assumingMemoryBound(to: UInt8.self)
        precondition(pixel[0] < 10 && pixel[1] > 245 && pixel[2] < 10)
    }
}
