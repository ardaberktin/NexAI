import SwiftUI

struct StudioActivity: Decodable {
    let cursor: String
    let unchanged: Bool?
    let id: String?
    let kind: String?
    let total: Int?
    let checked: Int?
    let opened: Int?
    let host: String?
    let frame: Data?
    let controlled: Bool?
    let mine: Bool?
    let finished: Bool?
}

struct ChatStudio: View {
    let model: Controller
    @ObservedObject var privacy: AppPrivacy
    let sending: Bool
    @Binding var showingActivity: Bool
    @Environment(\.scenePhase) private var scene
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @State private var status: StudioActivity?

    private var enabled: Bool { scene == .active && privacy.connected && privacy.unlocked }

    var body: some View {
        VStack(spacing: 0) {
            if enabled, let status, let kind = status.kind, kind != "image" {
                Group {
                    if kind == "browser", let frame = status.frame, let image = Image(studioData: frame) {
                        ComputerPanel(model: model, status: status, image: image)
                            .id(status.id)
                    } else {
                        ToolProgress(status: status)
                    }
                }
                .padding(.vertical, 7)
                .padding(.horizontal, WorkspaceStyle.inset)
                .privacySensitive()
                .transition(reduceMotion ? .opacity : .scale(scale: 0.94, anchor: .top).combined(with: .opacity))
            }
        }
        .animation(reduceMotion ? nil : .smooth(duration: 0.25), value: status?.kind)
        .onChange(of: status?.kind) { showingActivity = status?.kind != nil && status?.kind != "image" }
        .task(id: status?.kind == "image" ? status?.id : nil) {
            // Pick up the matching request and chat immediately, ahead of the regular inbox poll.
            if status?.kind == "image" { try? await privacy.refresh(model) }
        }
        .task(id: enabled) {
            status = nil
            if enabled { await observe() }
        }
    }

    private func observe() async {
        let generation = privacy.generation
        while !Task.isCancelled && generation == privacy.generation {
            do {
                var query: [URLQueryItem] = []
                if let cursor = status?.cursor { query.append(.init(name: "cursor", value: cursor)) }
                let update: StudioActivity = try await model.connection().get(
                    "/v1/workspace/studio/activity", query: query, timeout: 14)
                guard !Task.isCancelled, generation == privacy.generation else { return }
                if update.unchanged != true { status = update }
            } catch NexError.api(404, _) {
                status = nil
                return
            } catch {
                guard !Task.isCancelled else { return }
                status = nil
                try? await Task.sleep(for: .seconds(sending ? 1 : 5))
            }
        }
    }
}

private struct ToolProgress: View {
    let status: StudioActivity
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    private var title: String {
        switch status.kind {
        case "browser": "Opening the browser"
        default: "Searching the web"
        }
    }

    private var subtitle: String {
        if let total = status.total, let checked = status.checked {
            return "\(checked) of \(total) checked · \(status.opened ?? 0) read"
        }
        return status.host ?? "Looking for sources"
    }

    var body: some View {
        HStack(spacing: 11) {
            NexPortrait(size: 38)
            VStack(alignment: .leading, spacing: 3) {
                Text(title).font(.subheadline.weight(.semibold))
                Text(subtitle).monospacedDigit().contentTransition(.numericText())
                    .font(.caption).foregroundStyle(.secondary)
                if status.kind == "search", let host = status.host, status.checked != nil {
                    Text(verbatim: host).font(.caption2).foregroundStyle(WorkspaceStyle.accent)
                        .lineLimit(1).truncationMode(.middle)
                }
            }
            ActivityDots()
        }
        .padding(.vertical, 9).padding(.leading, 10).padding(.trailing, 15)
        .background(.regularMaterial, in: RoundedRectangle(cornerRadius: 24))
        .overlay(RoundedRectangle(cornerRadius: 24).stroke(.primary.opacity(0.08)))
        .shadow(color: .black.opacity(0.07), radius: 10, y: 4)
        .animation(reduceMotion ? nil : .smooth(duration: 0.25), value: status.checked)
        .accessibilityElement(children: .combine)
    }
}

struct ReplyProgress: View {
    var body: some View {
        ActivityDots()
            .frame(height: 22)
            .accessibilityElement(children: .ignore)
            .accessibilityLabel("Nex is working")
    }
}

private struct ActivityDots: View {
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @State private var animate = false

    var body: some View {
        HStack(spacing: 4) {
            ForEach(0..<3, id: \.self) { index in
                Circle().fill(WorkspaceStyle.accent).frame(width: 5, height: 5)
                    .opacity(!reduceMotion && animate ? 0.4 : 1)
                    .offset(y: !reduceMotion && animate ? -3 : 1)
                    .animation(reduceMotion ? nil : .easeInOut(duration: 0.52).repeatForever()
                        .delay(0.13 * Double(index)), value: animate)
            }
        }
        .onAppear { animate = true }
        .accessibilityHidden(true)
    }
}
