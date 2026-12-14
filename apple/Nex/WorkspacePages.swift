import SwiftUI

struct PageEditorTarget: Identifiable {
    let id: String
    let creating: Bool
    var detail: PageDetail?
}

struct PageOpening: Hashable {
    let id: String
    private let session = UUID()
}

@MainActor
final class WorkspacePages: ObservableObject {
    @Published private(set) var active: PageOpening?
    @Published private(set) var change = 0
    @Published var editor: PageEditorTarget?

    var selection: String? { active?.id }

    func create() {
        editor = PageEditorTarget(id: nexID(), creating: true)
    }

    func edit(_ id: String, detail: PageDetail? = nil) {
        editor = PageEditorTarget(id: id, creating: false, detail: detail)
    }

    func open(_ id: String, draft: Bool = false) {
        if draft { edit(id) } else { active = PageOpening(id: id) }
    }

    func close() {
        active = nil
    }

    func reset() {
        editor = nil
        close()
        invalidate()
    }

    func invalidate() {
        change += 1
    }

    func saved(_ id: String) {
        editor = nil
        open(id)
        invalidate()
    }
}

struct PageReceiptButton: View {
    @EnvironmentObject private var pages: WorkspacePages
    let link: PrivateAnswer.PageLink
    let presentDraft: ((String) -> Void)?

    var body: some View {
        Button {
            if link.draft, let presentDraft { presentDraft(link.id) }
            else { pages.open(link.id, draft: link.draft) }
        } label: {
            HStack(spacing: 10) {
                Image(systemName: link.draft ? "square.and.pencil" : "rectangle.grid.2x2")
                VStack(alignment: .leading, spacing: 2) {
                    Text(verbatim: link.title).font(.callout.weight(.medium)).lineLimit(2)
                    Text(link.draft ? "Review Page draft" : "Open Page").font(.caption)
                }
                Spacer()
                Image(systemName: "chevron.right")
            }
            .multilineTextAlignment(.leading)
            .padding(12)
            .frame(maxWidth: 340)
            .background(WorkspaceStyle.accent.opacity(0.10), in: RoundedRectangle(cornerRadius: 14))
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .foregroundStyle(WorkspaceStyle.accent)
    }
}
