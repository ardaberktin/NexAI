import AVFoundation
import UniformTypeIdentifiers

/// AVPlayer requests byte ranges from memory. The server credential and
/// the decrypted movie never appear in a URL or a temporary playback file.
final class CameraMovie: NSObject, AVAssetResourceLoaderDelegate {
    private let data: Data
    let player = AVPlayer()

    init(data: Data) throws {
        self.data = data
        super.init()
        guard let url = URL(string: "nex-video://local/\(nexID()).mp4") else { throw URLError(.badURL) }
        let asset = AVURLAsset(url: url)
        asset.resourceLoader.setDelegate(self, queue: DispatchQueue(label: "nex.camera.playback"))
        player.allowsExternalPlayback = false
        player.replaceCurrentItem(with: AVPlayerItem(asset: asset))
    }

    func resourceLoader(_ resourceLoader: AVAssetResourceLoader,
                        shouldWaitForLoadingOfRequestedResource request: AVAssetResourceLoadingRequest) -> Bool {
        if let info = request.contentInformationRequest {
            info.contentType = UTType.mpeg4Movie.identifier
            info.contentLength = Int64(data.count)
            info.isByteRangeAccessSupported = true
        }
        if let range = request.dataRequest {
            let offset = max(range.currentOffset, range.requestedOffset)
            guard offset >= 0, offset <= data.count, range.requestedLength >= 0 else {
                request.finishLoading(with: URLError(.cannotDecodeContentData))
                return true
            }
            let start = Int(offset)
            let length = range.requestsAllDataToEndOfResource ? data.count : range.requestedLength
            let end = start + min(data.count - start, length)
            range.respond(with: data.subdata(in: start..<end))
        }
        request.finishLoading()
        return true
    }

    func stop() {
        player.pause()
        player.replaceCurrentItem(with: nil)
    }
}
