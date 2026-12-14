import WebKit

@MainActor
final class PageWebSession: NSObject, WKScriptMessageHandlerWithReply {
    private var page: PageRuntimeView?
    private var fail: (@MainActor (String) -> Void)?
    private weak var view: WKWebView?
    private var frame: WKFrameInfo?
    private var loading: Task<Void, Never>?
    private var watchdog: Task<Void, Never>?
    private var pending: Task<Void, Never>?
    private var snapshot: PageWebSnapshot?
    private var ready = false
    private var waiting = false
    private var nextWrite = ContinuousClock.now
    var started: Bool { frame != nil }

    init(page: PageRuntimeView, fail: @escaping @MainActor (String) -> Void) {
        self.page = page
        self.fail = fail
    }

    func makeView() -> WKWebView {
        let web = WKWebView(frame: .zero, configuration: PageWebPolicy.configuration(handler: self))
        view = web
        web.allowsLinkPreview = false
        web.uiDelegate = self
        web.navigationDelegate = self
        loading = Task { [weak self, weak web] in
            guard let self, let web, let page else { return }
            do {
                try Task.checkCancellation()
                guard [page.html, page.css, page.javascript].allSatisfy({ $0.utf8.count <= 128 * 1024 }),
                      page.snapshot.isValid else {
                    stop("Invalid or oversized page.")
                    return
                }
                try await PageWebPolicy.install(in: web)
                page.diagnostic(nil)
                web.loadHTMLString(PageWebPolicy.document(javascript: page.javascript), baseURL: nil)
                monitor()
            } catch {
                if !Task.isCancelled { stop("Could not enable offline page protections.") }
            }
        }
        return web
    }

    func update(_ next: PageRuntimeView) {
        guard page != nil else { return }
        page = next
        guard ready, let frame, let view else { return }
        let latest = next.snapshot
        guard latest != snapshot else { return }
        var update: [String: String] = [:]
        if latest.data != snapshot?.data { update["data"] = latest.data }
        if latest.state != snapshot?.state { update["state"] = latest.state }
        guard latest.isValid else {
            Task { [weak self] in self?.stop("Invalid or oversized data.") }
            return
        }
        snapshot = latest
        view.callAsyncJavaScript(PageWebScripts.update, arguments: ["update": update], in: frame,
                                 in: PageWebPolicy.world) { [weak self] outcome in
            if case .failure = outcome { self?.stop("The page could not accept the updated data.") }
        }
    }

    /// Probe the frame's isolated event loop. Page code cannot fake the response.
    func monitor(interval: Duration = .seconds(6)) {
        watchdog?.cancel()
        watchdog = Task { [weak self] in
            while !Task.isCancelled {
                do { try await Task.sleep(for: interval) } catch { return }
                guard let self, let view else { return }
                guard ready, let frame, !waiting else {
                    stop("This page took too long to respond.")
                    return
                }
                waiting = true
                view.evaluateJavaScript("true", in: frame, in: PageWebPolicy.world) { [weak self] result in
                    if case .success = result { self?.waiting = false }
                }
            }
        }
    }

    func stop(_ reason: String) {
        guard let fail else { return }
        close()
        fail(reason)
    }

    func close() {
        loading?.cancel()
        watchdog?.cancel()
        pending?.cancel()
        loading = nil
        watchdog = nil
        pending = nil
        fail = nil
        page = nil
        let content = view?.configuration.userContentController
        content?.removeScriptMessageHandler(forName: PageWebBridge.name, contentWorld: PageWebPolicy.world)
        content?.removeAllUserScripts()
        view?.navigationDelegate = nil
        view?.uiDelegate = nil
        view?.isHidden = true
        view?.stopLoading()
        view?.loadHTMLString("", baseURL: nil)
        view = nil
        frame = nil
        snapshot = nil
    }

    typealias Reply = @MainActor (Any?, String?) -> Void

    func userContentController(_ userContentController: WKUserContentController, didReceive message: WKScriptMessage,
                               replyHandler reply: @escaping Reply) {
        guard let page, let view, message.webView === view, message.world == PageWebPolicy.world,
              !message.frameInfo.isMainFrame, message.frameInfo.request.url?.absoluteString == "about:srcdoc",
              let command = PageWebBridge.request(message.body, preview: page.preview) else {
            reply(nil, "Invalid page request.")
            return
        }
        if !started, command == .boot, page.snapshot.isValid {
            frame = message.frameInfo
            snapshot = page.snapshot
            reply(["html": page.html, "javascript": page.javascript, "css": page.css, "preview": page.preview,
                   "data": page.dataJSON, "state": page.stateJSON], nil)
            return
        }
        guard started else { reply(nil, "Page unavailable."); return }
        switch command {
        case .boot: reply(nil, "Page already loaded.")
        case .ready:
            ready = true
            reply(true, nil)
            update(page)
        case .diagnostic(let text):
            page.diagnostic(text)
            reply(true, nil)
        case .save, .action:
            submit(command, reply: reply)
        }
    }

    private func submit(_ command: PageWebBridge.Request, reply: @escaping Reply) {
        guard pending == nil, ContinuousClock.now >= nextWrite else {
            reply(nil, "Wait for the previous request to finish.")
            return
        }
        nextWrite = .now.advanced(by: .milliseconds(120))
        pending = Task { [weak self] in
            guard let self, let page, !Task.isCancelled else { reply(nil, "Page closed."); return }
            defer { pending = nil }
            do {
                let result: String
                switch command {
                case .save(let json):
                    try await page.saveState(json)
                    result = json
                case .action(let action, let json):
                    result = try await page.requestAction(action, json)
                    guard PageWebBridge.validate(result, bytes: 32 * 1024, object: true) else {
                        reply(nil, "Invalid action result.")
                        return
                    }
                default:
                    reply(nil, "Invalid page request.")
                    return
                }
                try Task.checkCancellation()
                reply(result, nil)
            } catch {
                reply(nil, "The page request did not complete.")
            }
        }
    }
}
