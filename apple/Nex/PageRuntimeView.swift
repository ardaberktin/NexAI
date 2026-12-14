import SwiftUI
import WebKit

/// The enclosing workspace gives this view a new identity on page / revision changes.
struct PageRuntimeView: View {
    let html: String
    let css: String
    let javascript: String
    let dataJSON: String
    let stateJSON: String
    let preview: Bool
    let saveState: @MainActor (String) async throws -> Void
    let requestAction: @MainActor (String, String) async throws -> String
    let diagnostic: @MainActor (String?) -> Void

    fileprivate var source: PageWebSource {
        PageWebSource(html: html, css: css, javascript: javascript, preview: preview)
    }

    var snapshot: PageWebSnapshot {
        PageWebSnapshot(data: dataJSON, state: stateJSON)
    }

    var body: some View {
        if preview {
            PageDraftRenderer(draft: self)
        } else {
            PageRenderer(page: self).id(source)
        }
    }
}

/// Keep the last preview visible instead of allocating a new WebKit view on every keystroke.
private struct PageDraftRenderer: View {
    let draft: PageRuntimeView
    @State private var rendered: PageRuntimeView?

    var body: some View {
        Group {
            if let rendered {
                let page = rendered.source == draft.source ? draft : rendered
                PageRenderer(page: page).id(page.source)
            } else {
                ProgressView("Loading preview…")
            }
        }
        .task(id: draft.source) {
            do { try await Task.sleep(for: .milliseconds(300)) } catch { return }
            rendered = draft
        }
    }
}

private struct PageRenderer: View {
    let page: PageRuntimeView
    @State private var failure: String?

    var body: some View {
        if let failure {
            ContentUnavailableView {
                Label("Page stopped", systemImage: "exclamationmark.triangle")
            } description: {
                Text(verbatim: failure)
            } actions: {
                Button("Reload") { self.failure = nil }
            }
        } else {
            PageWebSurface(page: page) { message in
                failure = message
                page.diagnostic(message)
            }
        }
    }
}

#if os(macOS)
private typealias PageWebRepresentable = NSViewRepresentable
#else
private typealias PageWebRepresentable = UIViewRepresentable
#endif

private struct PageWebSurface: PageWebRepresentable {
    let page: PageRuntimeView
    let fail: @MainActor (String) -> Void

    func makeCoordinator() -> PageWebSession { PageWebSession(page: page, fail: fail) }

    #if os(macOS)
    func makeNSView(context: Context) -> WKWebView { context.coordinator.makeView() }
    func updateNSView(_ view: WKWebView, context: Context) { context.coordinator.update(page) }
    static func dismantleNSView(_ view: WKWebView, coordinator: PageWebSession) { coordinator.close() }
    #else
    func makeUIView(context: Context) -> WKWebView { context.coordinator.makeView() }
    func updateUIView(_ view: WKWebView, context: Context) { context.coordinator.update(page) }
    static func dismantleUIView(_ view: WKWebView, coordinator: PageWebSession) { coordinator.close() }
    #endif
}
