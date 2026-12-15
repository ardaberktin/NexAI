import SwiftUI

struct ComputerPanel: View {
    let model: Controller
    let status: StudioActivity
    let image: Image
    @State private var error: String?
    @State private var renewalError: String?
    @State private var expanded = false
    @State private var pending: BrowserCommand?
    @State private var draft = ""
    @FocusState private var typing: Bool

    private var mine: Bool { status.mine == true }
    private var label: String {
        if status.occupied { return "Controlled on another device" }
        if mine { return "You’re in control" }
        switch status.phase {
        case "loading": return "Nex is loading the page"
        case "reading": return "Nex is reading"
        case "thinking": return "Nex is thinking"
        case "acting": return "Nex is navigating"
        default: return "Nex’s browser"
        }
    }

    var body: some View {
        VStack(spacing: 6) {
            header
            BrowserViewport(image: image, host: status.host, expanded: expanded, typing: typing, send: send)
                .allowsHitTesting(!status.occupied && pending == nil)
            if mine {
                navigation
                if status.interactive == true { textEntry }
            }
            if let issue = error ?? status.inputError ?? renewalError {
                Text(issue).font(.caption).foregroundStyle(.secondary)
            }
        }
        .disabled(status.finished == true)
        .padding(10)
        .frame(maxWidth: expanded ? 820 : 436)
        .background(.regularMaterial, in: RoundedRectangle(cornerRadius: 20))
        .overlay(RoundedRectangle(cornerRadius: 20).strokeBorder(.primary.opacity(0.1)).allowsHitTesting(false))
        .shadow(color: .black.opacity(0.06), radius: 10, y: 3)
        .onChange(of: status.mine) { clearEntry() }
        .onChange(of: status.host) { clearEntry() }
        .task(id: pending) {
            guard let pending else { return }
            await submit(pending)
            self.pending = nil
        }
        .task(id: status.renewsControl) { await maintainControl() }
    }

    private var header: some View {
        HStack(spacing: 6) {
            VStack(alignment: .leading, spacing: 2) {
                Text(label).font(.subheadline.weight(.semibold)).lineLimit(2)
                Text(status.host ?? "").lineLimit(1).truncationMode(.middle)
                    .font(.caption2).foregroundStyle(.secondary)
            }
            Spacer(minLength: 0)
            Button(expanded ? "Fit page" : "Zoom in", systemImage: expanded ?
                   "minus.magnifyingglass" : "plus.magnifyingglass") { expanded.toggle() }
                .labelStyle(.iconOnly)
                .help(expanded ? "Fit page" : "Zoom in")
                .frame(minWidth: 32, minHeight: 36)
            if !status.occupied {
                if status.interactive == true {
                    Button("Stop browsing", systemImage: "stop.fill", role: .destructive) { send(.stop) }
                        .labelStyle(.iconOnly)
                        .help("Stop browsing")
                        .frame(minWidth: 32, minHeight: 36)
                        .disabled(pending != nil)
                }
                Button(mine ? "Resume Nex" : "Take over") { send(mine ? .resume : .take) }
                    .font(.caption.weight(.semibold)).buttonStyle(.borderedProminent)
                    .buttonBorderShape(.capsule)
                    .disabled(pending != nil)
            }
        }
    }

    private var navigation: some View {
        HStack {
            Button("Back", systemImage: "chevron.left") { send(.back) }
            Spacer()
            if status.interactive != true {
                Text("Nex resumes after 12s idle").foregroundStyle(.secondary)
            } else {
                Button("Scroll up", systemImage: "arrow.up") { send(.scroll(-0.75)) }
                Button("Scroll down", systemImage: "arrow.down") { send(.scroll(0.75)) }
            }
        }
        .font(.caption)
        .disabled(pending != nil)
    }

    private var textEntry: some View {
        VStack(alignment: .leading, spacing: 4) {
            HStack(spacing: 8) {
                TextField("Public search text", text: $draft)
                    .textFieldStyle(.roundedBorder)
                    .autocorrectionDisabled()
                    .focused($typing)
                    .submitLabel(.done)
                    .onSubmit {
                        typing = false
                        send(.type(draft))
                    }
                Button("Type") { send(.type(draft)) }
                    .disabled(pending != nil || !BrowserCommand.validText(draft))
                Button("Enter", systemImage: "return") { send(.enter) }
                    .disabled(pending != nil || !draft.isEmpty)
            }
            Text("Select a search field on the page. Use public text only, up to 200 characters.")
                .font(.caption2).foregroundStyle(.secondary)
        }
    }

    private func clearEntry() {
        draft = ""
        typing = false
        error = nil
    }

    private func send(_ action: BrowserAction) {
        guard pending == nil else { return }
        pending = status.command(action)
    }

    private func submit(_ command: BrowserCommand) async {
        do {
            let _: [String: Bool] = try await model.connection().send(StudioActivity.path, body: command, timeout: 5)
            guard !Task.isCancelled else { return }
            error = nil
            if command.text == draft { clearEntry() }
        } catch {
            if !Task.isCancelled { self.error = error.localizedDescription }
        }
    }

    // Keep the page paused only while the unlocked controller is visible.
    // A delayed renewal cannot reacquire control after the user resumes Nex.
    private func maintainControl() async {
        renewalError = nil
        guard let command = status.command(.renew) else { return }
        var next = ContinuousClock.now + .seconds(5)
        while !Task.isCancelled {
            do { try await Task.sleep(until: next, clock: .continuous) } catch { return }
            next = .now + .seconds(5)
            do {
                let reply: [String: Bool] = try await model.connection().send(StudioActivity.path, body: command, timeout: 4)
                guard !Task.isCancelled, reply["ok"] == true else { return }
                renewalError = nil
            } catch {
                if !Task.isCancelled { renewalError = error.localizedDescription }
            }
        }
    }
}

private struct BrowserViewport: View {
    let image: Image
    let host: String?
    let expanded: Bool
    let typing: Bool
    let send: (BrowserAction) -> Void

    private var height: CGFloat {
        #if os(iOS)
        if typing { return 105 }
        return expanded ? 285 : 200
        #else
        return expanded ? 420 : 260
        #endif
    }

    var body: some View {
        Group {
            if expanded {
                ScrollView([.horizontal, .vertical]) {
                    image.resizable().frame(width: 800, height: 500)
                        .onTapGesture { point in send(.tap(CGPoint(x: point.x / 800, y: point.y / 500))) }
                }
                .frame(height: height)
            } else {
                image.resizable().aspectRatio(contentMode: .fit)
                    .overlay { gestures }
                    .frame(maxWidth: height * 1.6)
            }
        }
        .clipShape(RoundedRectangle(cornerRadius: 12))
        .accessibilityElement()
        .accessibilityLabel("Live browser on \(host ?? "Excalibur")")
        .accessibilityHint(expanded ? "Drag to pan. Tap to take control." : "Tap or swipe to take control.")
        .accessibilityAction(named: "Scroll down") { send(.scroll(0.75)) }
        .accessibilityAction(named: "Scroll up") { send(.scroll(-0.75)) }
    }

    private var gestures: some View {
        GeometryReader { geometry in
            Color.clear.contentShape(Rectangle())
                .gesture(DragGesture(minimumDistance: 0).onEnded { value in
                    let size = geometry.size
                    guard size.width > 0, size.height > 0 else { return }
                    if abs(value.translation.height) > 6 {
                        send(.scroll(-value.translation.height / size.height))
                    } else if abs(value.translation.width) < 7 {
                        send(.tap(CGPoint(x: value.startLocation.x / size.width, y: value.startLocation.y / size.height)))
                    }
                })
        }
    }
}
