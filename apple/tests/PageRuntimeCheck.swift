import WebKit
import SwiftUI

/// Run on a display-capable CI worker with an isolated synthetic workspace.
#if os(macOS)
@main
#endif
@MainActor
struct PageRuntimeCheck {
    #if os(macOS)
    static func main() {
        let app = NSApplication.shared
        app.setActivationPolicy(.prohibited)
        Task { await run() }
        app.run()
    }
    #endif

    static func run() async {
        do {
            checkPayloads()
            try await checkSavedPage()
            #if os(macOS)
            try await checkUserAction()
            #endif
            try await checkPreview()
            try await checkOffline()
            try await checkRendererTermination()
            try await checkWatchdog()
            try await checkDiagnostics()
            try await checkSourceLimit()
            try await PageExamples.run()
            print("Page runtime checks passed.")
            exit(0)
        } catch {
            FileHandle.standardError.write(Data("Page runtime check failed: \(error)\n".utf8))
            exit(1)
        }
    }

    #if os(macOS)
    static func checkUserAction() async throws {
        let fixture = Fixture(script: #"""
        const button = document.getElementById("rating");
        button.style = "width: 100%; height: 100vh";
        button.addEventListener("click", async () => {
          const receipt = await nex.requestAction("create_task", {title: "Read"});
          if (receipt.status === "ok") throw Error("Receipt OK");
        });
        nex.saveState({loaded: true});
        """#)
        defer { fixture.session.close() }
        let window = NSWindow(contentRect: CGRect(x: 0, y: 0, width: 500, height: 420),
                              styleMask: .borderless, backing: .buffered, defer: false)
        window.alphaValue = 0
        window.ignoresMouseEvents = true
        window.contentView = fixture.view
        window.orderBack(nil)
        defer { window.orderOut(nil) }
        try await fixture.wait { fixture.states == [#"{"loaded":true}"#] }
        try await Task.sleep(for: .milliseconds(200))
        for eventType in [NSEvent.EventType.leftMouseDown, .leftMouseUp] {
            let event = NSEvent.mouseEvent(with: eventType, location: NSPoint(x: 100, y: 180),
                                           modifierFlags: [], timestamp: ProcessInfo.processInfo.systemUptime,
                                           windowNumber: window.windowNumber, context: nil,
                                           eventNumber: 1, clickCount: 1, pressure: 1)
            guard let event else { preconditionFailure("Missing mouse event") }
            if eventType == .leftMouseDown { fixture.view?.mouseDown(with: event) }
            else { fixture.view?.mouseUp(with: event) }
        }
        try await fixture.wait { fixture.messages.contains { $0.contains("Receipt OK") } }
        precondition(fixture.actions == 1)
    }
    #endif

    static func checkPayloads() {
        let action = ["kind": "action", "id": "create_event", "json": "{}"]
        precondition(PageWebBridge.request(action, preview: false) == .action("create_event", "{}"))
        precondition(PageWebBridge.request(action, preview: true) == nil)
        for change in [["id": "create.event"], ["id": String(repeating: "a", count: 41)], ["kind": "run"],
                       ["json": "[]"], ["json": "{"], ["page": "elsewhere"]] {
            let message = action.merging(change) { _, new in new }
            precondition(PageWebBridge.request(message, preview: false) == nil)
        }
        let huge = "\"" + String(repeating: "é", count: 131072) + "\""
        precondition(PageWebBridge.request(["kind": "save", "json": huge], preview: false) == nil)
        precondition(PageWebBridge.request(["kind": "save", "json": "{}"], preview: true) == nil)
        precondition(PageWebBridge.request(["kind": "save", "json": "null"], preview: false) == .save("null"))
    }

    static func checkSavedPage() async throws {
        let fixture = Fixture(script: #"""
        const rating = document.getElementById("rating");
        rating.textContent = nex.data.title;
        nex.onData(data => { if (data.title === "Updated") nex.saveState({updated: true}); });
        rating.addEventListener("click", async () => {
          for (let attempt = 0; attempt < 4; attempt++) {
            try { await nex.requestAction("create_task", {title: "Read"}); return; }
            catch {}
          }
          await nex.saveState({favorite: nex.state.rating, name: rating.textContent});
        });
        rating.click();
        """#)
        defer { fixture.session.close() }
        try await fixture.wait { fixture.states.count == 1 }
        let value = try JSONSerialization.jsonObject(with: Data(fixture.states[0].utf8)) as? [String: Any]
        precondition(value?["favorite"] as? Int == 5, "Page must receive its state.")
        precondition(value?["name"] as? String == "</script>Book", "Data must remain literal.")
        precondition(fixture.actions == 0, "A synthetic click cannot request an action.")
        try await Task.sleep(for: .milliseconds(200))
        fixture.session.update(fixture.page(data: #"{"title":"Updated"}"#))
        try await fixture.wait { fixture.states.last == #"{"updated":true}"# }
    }

    static func checkPreview() async throws {
        let fixture = Fixture(script: #"""
        (async () => {
          await nex.saveState({rating: 4});
          try { await nex.requestAction("create_task", {}); }
          catch { if (nex.state.rating === 4) throw Error("Preview OK"); }
        })();
        """#, preview: true)
        defer { fixture.session.close() }
        try await fixture.wait { fixture.messages.contains { $0.contains("Preview OK") } }
        precondition(fixture.states.isEmpty && fixture.actions == 0)
    }

    static func checkOffline() async throws {
        let fixture = Fixture(script: #"""
        (async () => {
          const deniedDirectives = new Set();
          addEventListener("securitypolicyviolation", e => deniedDirectives.add(e.effectiveDirective));
          let privateFrame = false;
          try { void parent.document; } catch { privateFrame = true; }
          let denied = false;
          try { await fetch("https://example.invalid/nex-runtime-check"); } catch { denied = true; }
          const image = new Image();
          image.src = "https://example.invalid/nex-runtime-check.jpg";
          try { await image.decode(); } catch {}
          await new Promise(resolve => setTimeout(resolve, 100));
          await nex.saveState({
            isolated: privateFrame, offline: denied, noRTC: !window.RTCPeerConnection,
            requests: deniedDirectives.has("connect-src"), images: deniedDirectives.has("img-src"),
            noDevices: !navigator.mediaDevices && !navigator.geolocation, noPopups: !window.open,
            noHost: !window.webkit?.messageHandlers?.nexPage
          });
        })();
        """#)
        defer { fixture.session.close() }
        try await fixture.wait {
            fixture.states.count == 1 && fixture.messages.contains { $0.contains("Blocked by offline policy") }
        }
        let value = try JSONSerialization.jsonObject(with: Data(fixture.states[0].utf8)) as? [String: Bool]
        precondition(value?.count == 8 && value?.values.allSatisfy { $0 } == true, "Offline policy: \(String(describing: value))")
    }

    static func checkRendererTermination() async throws {
        let fixture = Fixture(script: "nex.saveState({ready: true});")
        defer { fixture.session.close() }
        try await fixture.wait { fixture.states.count == 1 }
        guard let view = fixture.view else { preconditionFailure("Missing renderer") }
        fixture.session.webViewWebContentProcessDidTerminate(view)
        precondition(fixture.failure != nil && !fixture.session.started && view.isHidden)
        precondition(view.configuration.userContentController.userScripts.isEmpty)
    }

    static func checkWatchdog() async throws {
        let stalled = Fixture(script: #"""
        nex.onData(() => {
          const deadline = performance.now() + 900;
          while (performance.now() < deadline) {} // Bounded so test failures cannot wedge CI.
        });
        nex.saveState(true);
        """#)
        defer { stalled.session.close() }
        try await stalled.wait { stalled.states == ["true"] }
        stalled.session.monitor(interval: .milliseconds(150))
        stalled.session.update(stalled.page(data: #"{"stall":true}"#))
        try await stalled.wait { stalled.failure != nil }
        precondition(stalled.failure?.contains("too long") == true)
        precondition(stalled.view?.isHidden == true && !stalled.session.started)
        let reloaded = Fixture(script: "nex.saveState(true);")
        defer { reloaded.session.close() }
        try await reloaded.wait { reloaded.states == ["true"] }
    }

    static func checkDiagnostics() async throws {
        let fixture = Fixture(script: "const broken = ;")
        defer { fixture.session.close() }
        try await fixture.wait { !fixture.messages.isEmpty }
        precondition(fixture.states.isEmpty && fixture.actions == 0)
    }

    static func checkSourceLimit() async throws {
        let fixture = Fixture(script: String(repeating: "é", count: 65537))
        defer { fixture.session.close() }
        try await fixture.wait { fixture.failure != nil }
        precondition(!fixture.session.started && fixture.failure?.contains("oversized") == true)
    }
}

@MainActor final class Fixture {
    let script: String
    let html: String
    let initialData: String
    let initialState: String
    let preview: Bool
    var states: [String] = []
    var actions = 0
    var messages: [String] = []
    var failure: String?
    lazy var session = PageWebSession(page: page()) { [weak self] in self?.failure = $0 }
    private(set) var view: WKWebView?

    init(script: String, preview: Bool = false, html: String = #"<button id="rating">Favorite</button>"#,
         data: String = #"{"title":"</script>Book"}"#, state: String = #"{"rating":5}"#) {
        self.script = script
        self.preview = preview
        self.html = html
        initialData = data
        initialState = state
        view = session.makeView()
        view?.frame = CGRect(x: 0, y: 0, width: 500, height: 420)
        precondition(view?.configuration.websiteDataStore.isPersistent == false)
    }

    func page(data: String? = nil) -> PageRuntimeView {
        PageRuntimeView(html: html, css: "body { margin: 0 }",
                        javascript: script, dataJSON: data ?? initialData, stateJSON: initialState, preview: preview,
                        saveState: { [weak self] in self?.states.append($0) },
                        requestAction: { [weak self] id, input in
                            precondition(id == "create_task" && input == #"{"title":"Read"}"#)
                            self?.actions += 1
                            return #"{"status":"ok"}"#
                        },
                        diagnostic: { [weak self] text in if let text { self?.messages.append(text) } })
    }

    func wait(until complete: () -> Bool) async throws {
        for _ in 0..<150 {
            if complete() { return }
            if let failure { throw CheckError(detail: failure) }
            try await Task.sleep(for: .milliseconds(50))
        }
        throw CheckError(detail: "No result. Diagnostics \(messages)")
    }

    private struct CheckError: Error { let detail: String }
}

#if os(iOS)
@main
struct PhoneRuntimeCheck: App {
    var body: some Scene {
        WindowGroup {
            Text("Checking Page isolation").task { await PageRuntimeCheck.run() }
        }
    }
}
#endif
