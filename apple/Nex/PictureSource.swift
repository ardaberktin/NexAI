import Foundation
import ImageIO
import UniformTypeIdentifiers

extension CGImage {
    var pixelSize: CGSize { CGSize(width: width, height: height) }
}

struct PictureSource: Identifiable {
    let id = UUID()
    let image: CGImage

    static func load(_ data: Data) async throws -> Self {
        let options: [CFString: Any] = [kCGImageSourceCreateThumbnailFromImageAlways: true,
                                        kCGImageSourceThumbnailMaxPixelSize: 3072,
                                        kCGImageSourceCreateThumbnailWithTransform: true]
        guard let source = CGImageSourceCreateWithData(data as CFData, nil),
              let image = CGImageSourceCreateThumbnailAtIndex(source, 0, options as CFDictionary)
        else { throw CocoaError(.fileReadCorruptFile) }
        return Self(image: image)
    }

    static func encode(_ image: CGImage, placement: ImagePlacement) async throws -> Data {
        let rect = placement.portraitCrop(image: image.pixelSize)
        let side = min(768, Int(rect.width))
        let buffer = NSMutableData()
        guard let crop = image.cropping(to: rect),
              let context = CGContext(data: nil, width: side, height: side, bitsPerComponent: 8, bytesPerRow: 0,
                                      space: CGColorSpaceCreateDeviceRGB(), bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue),
              let destination = CGImageDestinationCreateWithData(buffer, UTType.jpeg.identifier as CFString, 1, nil)
        else { throw CocoaError(.fileReadCorruptFile) }
        context.interpolationQuality = .high
        context.draw(crop, in: CGRect(x: 0, y: 0, width: side, height: side))
        guard let thumbnail = context.makeImage() else { throw CocoaError(.fileWriteUnknown) }
        CGImageDestinationAddImage(destination, thumbnail, [kCGImageDestinationLossyCompressionQuality: 0.95] as CFDictionary)
        guard CGImageDestinationFinalize(destination) else { throw CocoaError(.fileWriteUnknown) }
        return buffer as Data
    }
}
