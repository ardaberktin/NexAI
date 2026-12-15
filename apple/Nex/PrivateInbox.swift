import SwiftUI

struct PrivateInbox: View {
    @ObservedObject var model: Controller
    @ObservedObject var privacy: AppPrivacy
    @State private var expanded = false
    @State private var source: MemoryItem?

    private var inboxItems: [PrivateAnswer] {
        privacy.items.filter { $0.askedAt == nil }
    }

    private var visibleItems: [PrivateAnswer] {
        if expanded { return inboxItems }
        guard let first = inboxItems.first else { return [] }
        if first.answer == nil, let ready = inboxItems.first(where: { $0.answer != nil }) { return [first, ready] }
        return [first]
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            if model.serverProfile != nil && !privacy.connected {
                if privacy.authenticating {
                    ProgressView("Connecting to Excalibur…").controlSize(.small)
                } else {
                    Text(privacy.error ?? "Unlock your connection to Excalibur to view private answers.")
                        .font(.callout)
                    Button(privacy.error == nil ? "Connect private workspace" : "Retry connection") {
                        Task { await privacy.unlock(model) }
                    }
                }
            } else if !inboxItems.isEmpty {
                HStack {
                    Label("Private answers", systemImage: "lock.fill").font(.headline)
                    Spacer()
                    if inboxItems.count > 1 {
                        Button(expanded ? "Latest only" : "Show all (\(inboxItems.count))") { expanded.toggle() }
                    }
                }
                ScrollView {
                    VStack(alignment: .leading, spacing: 12) {
                        ForEach(visibleItems) { item in
                            entry(item)
                        }
                    }.frame(maxWidth: .infinity, alignment: .leading)
                }
                .frame(maxHeight: expanded ? 280 : 150)
            }
            if privacy.connected, let error = privacy.error { Text(error).font(.caption).foregroundStyle(.secondary) }
        }
        .padding(inboxItems.isEmpty && privacy.error == nil && (model.serverProfile == nil || privacy.connected) ? 0 : 12)
        .sheet(item: $source) { item in SourceSheet(item: item, model: model) }
    }

    @ViewBuilder private func entry(_ item: PrivateAnswer) -> some View {
        Text(item.question).font(.subheadline.bold())
        if item.speaker == "recognized" { Label("Recognized voice", systemImage: "waveform").font(.caption) }
        if let answer = item.answer {
            MarkdownMessageBody(answer)
            ForEach(Array(item.sources.enumerated()), id: \.offset) { index, id in
                Button("Source \(index + 1)") {
                    Task {
                        let opening = privacy.generation
                        do {
                            let found = try await model.source(id)
                            if privacy.unlocked, opening == privacy.generation { source = found }
                        } catch { if privacy.unlocked { privacy.error = error.localizedDescription } }
                    }
                }.font(.caption)
            }
        }
        PrivateAnswerActions(item: item, model: model, privacy: privacy, allowsDismissal: false)
    }
}

struct ChatReplyIssue: View {
    let failure: ReplyFailure

    var body: some View {
        Label {
            Text(failure.message)
        } icon: {
            Image(systemName: "exclamationmark.circle").foregroundStyle(.orange)
        }
        .font(.caption.weight(.medium))
        .fixedSize(horizontal: false, vertical: true)
        .accessibilityElement(children: .combine)
    }
}

struct PrivateAnswerActions: View {
    let item: PrivateAnswer
    let model: Controller
    @ObservedObject var privacy: AppPrivacy
    let allowsDismissal: Bool
    var presentDraft: ((String) -> Void)? = nil

    var body: some View {
        if let page = item.page, privacy.connected, model.workspaceFeatures?[.pages] == true {
            PageReceiptButton(link: page, presentDraft: presentDraft)
        }
        if item.state == "pending" && privacy.resolvingRequest != item.id {
            Text("Approval lets Nex process this request and show the result here. It stays silent.")
                .font(.caption).foregroundStyle(.secondary)
            Button("Approve request") {
                Task { await privacy.resolve(item, model: model) }
            }
            .buttonStyle(.borderedProminent)
            .disabled(!privacy.connected || privacy.resolvingRequest != nil)
        } else if let failure = item.failure {
            ChatReplyIssue(failure: failure)
        } else if item.state == "screen" {
            Text("Waiting for your unlocked Mac")
        } else if item.state != "ready" {
            if item.imageRequest == true {
                ImageGenerationView()
            } else {
                ReplyProgress()
            }
        }
        if allowsDismissal, ["ready", "pending", "failed"].contains(item.state) {
            Button("Dismiss") { Task { await privacy.dismiss(item, model: model) } }
                .font(.caption).disabled(privacy.resolvingRequest == item.id)
        }
    }
}
