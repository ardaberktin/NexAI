import SwiftUI

struct PageDraftConversation: View {
    let turns: [PageDetail.Turn]
    @Binding var prompt: String
    let generatingSince: Date?
    let failure: String?
    let ask: () -> Void
    @FocusState private var focused: Bool

    private var canAsk: Bool {
        generatingSince == nil && prompt.utf8.count <= PageChange.promptLimit &&
            !prompt.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
    }

    var body: some View {
        VStack(spacing: 12) {
            ScrollViewReader { reader in
                ScrollView {
                    if turns.isEmpty {
                        WorkspaceEmpty(title: "Build a Page with Nex", symbol: "wand.and.stars",
                                       detail: "Describe what the Page should show and what you want to do with it.",
                                       detailFont: .title3)
                    } else {
                        VStack(spacing: 14) {
                            ForEach(turns.indices, id: \.self) { index in
                                turn(turns[index])
                            }
                            Color.clear.frame(height: 1).id("end")
                        }
                    }
                }
                .onChange(of: turns.last?.text, initial: true) { reader.scrollTo("end", anchor: .bottom) }
            }
            if let generatingSince {
                progress(since: generatingSince)
            } else if prompt.utf8.count > PageChange.promptLimit {
                Text("Shorten the Page description to \(PageChange.promptLimit) bytes to send or keep it.")
                    .foregroundStyle(.orange)
            } else if let failure {
                WorkspaceIssue(message: failure) { send() }
                    .disabled(!canAsk)
            }
            HStack(alignment: .bottom, spacing: 8) {
                TextField(turns.isEmpty ? "Describe your Page" : "Ask for a change", text: $prompt, axis: .vertical)
                    .lineLimit(3...6)
                    .font(.title3)
                    .textFieldStyle(.plain)
                    .focused($focused)
                Button("Ask Nex", systemImage: "arrow.up.circle.fill", action: send)
                .buttonStyle(.plain)
                .foregroundStyle(WorkspaceStyle.accent)
                .font(.title)
                .labelStyle(.iconOnly)
                .disabled(!canAsk)
            }
            .padding(12)
            .background(.quaternary, in: RoundedRectangle(cornerRadius: 14))
        }
    }

    private func send() {
        focused = false
        ask()
    }

    private func progress(since start: Date) -> some View {
        HStack(spacing: 14) {
            ProgressView().controlSize(.regular)
            VStack(alignment: .leading, spacing: 5) {
                HStack {
                    Text("Preparing your Page").font(.headline)
                    Spacer()
                    Text(start, style: .timer).monospacedDigit().fixedSize()
                        .accessibilityLabel("Elapsed time")
                }
                Text("Writing and checking the preview can take a few minutes. Keep this window open.")
                    .foregroundStyle(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
        .padding(14)
        .background(WorkspaceStyle.accent.opacity(0.08), in: RoundedRectangle(cornerRadius: 14))
    }

    static func recovery(for error: Error) -> String {
        switch error {
        case NexError.api(429, _), NexError.api(503, _):
            return "Page generation is unavailable. Wait a moment and retry, or choose Keep draft to continue later."
        case NexError.api(422, _):
            return "The Page couldn’t be previewed. Retry, or describe one feature first and add more after it works."
        case NexError.api(400, let reason):
            return "Check the Page settings before retrying. \(reason)"
        case NexError.api(401, _), NexError.api(403, _):
            return "Page access expired. Unlock the workspace before retrying."
        case is URLError, NexError.connection:
            return "The Page request didn’t finish. Check the connection and retry the same description."
        default:
            return "Couldn’t load the Page draft. Retry or choose Keep draft to save your description for later."
        }
    }

    private func turn(_ item: PageDetail.Turn) -> some View {
        let outgoing = item.role == "user"
        return Text(verbatim: item.text)
            .textSelection(.enabled)
            .padding(outgoing ? 10 : 0)
            .background(outgoing ? WorkspaceStyle.accent.opacity(0.12) : .clear, in: RoundedRectangle(cornerRadius: 12))
            .frame(maxWidth: .infinity, alignment: outgoing ? .trailing : .leading)
    }
}
