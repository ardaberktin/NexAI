import CryptoKit
import WebKit

/// WKWebView loads one fixed document with one opaque, scripts-only srcdoc child.
/// The source panes and private snapshot never become HTML in the parent.
@MainActor
enum PageWebPolicy {
    static let world = WKContentWorld.world(name: "NexPageHost")

    // Content blocker source is constant across pages. Compile before loading anything.
    private static var cachedRules: WKContentRuleList?

    private static func rules() async throws -> WKContentRuleList {
        if let cachedRules { return cachedRules }
        guard let list = try await WKContentRuleListStore.default().compileContentRuleList(
            forIdentifier: "NexPagesOfflineV1",
            encodedContentRuleList: #"""
            [
              {"trigger":{"url-filter":".*"},"action":{"type":"block"}},
              {"trigger":{"url-filter":"^about:blank$"},"action":{"type":"ignore-previous-rules"}},
              {"trigger":{"url-filter":"^about:srcdoc$"},"action":{"type":"ignore-previous-rules"}},
              {"trigger":{"url-filter":"^data:image/","resource-type":["image"]},"action":{"type":"ignore-previous-rules"}}
            ]
            """#
        ) else { throw CocoaError(.coderInvalidValue) }
        cachedRules = list
        return list
    }

    static func install(in view: WKWebView) async throws {
        let list = try await rules()
        try Task.checkCancellation()
        view.configuration.userContentController.add(list)
    }

    static func document(javascript: String) -> String {
        let hash = Data(SHA256.hash(data: Data(javascript.utf8))).base64EncodedString()
        let policy = "default-src 'none'; script-src 'sha256-\(hash)'; style-src 'unsafe-inline'; " +
            "img-src data:; connect-src 'none'; object-src 'none'; worker-src 'none'; " +
            "base-uri 'none'; form-action 'none'; frame-src 'none'"
        let child = """
        <!doctype html><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="\(policy)">
        <meta name="referrer" content="no-referrer"><meta http-equiv="x-dns-prefetch-control" content="off">
        <meta name="viewport" content="width=device-width,initial-scale=1">
        <meta name="color-scheme" content="light dark"><body></body>
        """
        return """
        <!doctype html><html><head><meta charset="utf-8">
        <meta name="viewport" content="width=device-width,initial-scale=1">
        <meta name="referrer" content="no-referrer">
        <meta http-equiv="x-dns-prefetch-control" content="off">
        <style>html,body,iframe{margin:0;width:100%;height:100%;display:block;border:0;overflow:hidden}</style>
        </head><body><iframe title="Page" sandbox="allow-scripts" referrerpolicy="no-referrer"
        allow="camera 'none'; microphone 'none'; geolocation 'none'; display-capture 'none'; payment 'none'"
        srcdoc="\(child.replacingOccurrences(of: "\"", with: "&quot;"))"></iframe></body></html>
        """
    }

    static func configuration(handler: WKScriptMessageHandlerWithReply) -> WKWebViewConfiguration {
        let config = WKWebViewConfiguration()
        config.websiteDataStore = .nonPersistent()
        config.preferences.javaScriptCanOpenWindowsAutomatically = false
        config.mediaTypesRequiringUserActionForPlayback = .all
        config.allowsAirPlayForMediaPlayback = false
        #if os(iOS)
        config.dataDetectorTypes = []
        config.allowsPictureInPictureMediaPlayback = false
        #endif
        let content = config.userContentController
        content.addScriptMessageHandler(handler, contentWorld: world, name: PageWebBridge.name)
        content.addUserScript(WKUserScript(source: PageWebScripts.bootstrap, injectionTime: .atDocumentStart,
                                           forMainFrameOnly: false, in: .page))
        content.addUserScript(WKUserScript(source: PageWebScripts.bridge, injectionTime: .atDocumentEnd,
                                           forMainFrameOnly: false, in: world))
        return config
    }
}

extension PageWebSession: WKUIDelegate, WKNavigationDelegate {
    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction) async -> WKNavigationActionPolicy {
        guard let frame = action.targetFrame, !action.shouldPerformDownload, !started,
              action.navigationType == .other, let url = action.request.url?.absoluteString else { return .cancel }
        return url == (frame.isMainFrame ? "about:blank" : "about:srcdoc") ? .allow : .cancel
    }

    func webViewWebContentProcessDidTerminate(_ webView: WKWebView) {
        stop("The page renderer closed unexpectedly.")
    }

    func webView(_ webView: WKWebView, createWebViewWith configuration: WKWebViewConfiguration,
                 for navigationAction: WKNavigationAction, windowFeatures: WKWindowFeatures) -> WKWebView? { nil }

    func webView(_ webView: WKWebView, decideMediaCapturePermissionsFor origin: WKSecurityOrigin,
                 initiatedBy frame: WKFrameInfo, type: WKMediaCaptureType) async -> WKPermissionDecision { .deny }

    @available(iOS 18.4, *)
    func webView(_ webView: WKWebView, runOpenPanelWith parameters: WKOpenPanelParameters,
                 initiatedByFrame frame: WKFrameInfo) async -> [URL]? { nil }

    #if compiler(>=6.4)
    @available(macOS 27.0, iOS 27.0, *)
    func webView(_ webView: WKWebView, requestGeolocationPermissionFor origin: WKSecurityOrigin,
                 initiatedBy frame: WKFrameInfo) async -> WKPermissionDecision { .deny }
    #endif

    #if os(iOS)
    func webView(_ webView: WKWebView, requestDeviceOrientationAndMotionPermissionFor origin: WKSecurityOrigin,
                 initiatedByFrame frame: WKFrameInfo) async -> WKPermissionDecision { .deny }

    func webView(_ webView: WKWebView, contextMenuConfigurationFor elementInfo: WKContextMenuElementInfo)
        async -> UIContextMenuConfiguration? { nil }
    #endif
}
