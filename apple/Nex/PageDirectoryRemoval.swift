import SwiftUI

private struct PageRemoval {
    let page: PageSummary
    let kind: PageRemovalKind

    var title: Text {
        switch kind {
        case .page: Text("Delete “\(page.title)” and all of its data?")
        case .draft: Text("Delete the draft for “\(page.title)”?")
        }
    }

    var message: Text {
        if kind.removesEntry(page) {
            Text("This permanently removes the item from Pages on all your devices.")
        } else {
            Text("The saved page and its data will stay.")
        }
    }
}

private extension PageRemovalKind {
    var label: LocalizedStringKey { self == .draft ? "Delete Draft" : "Delete Page" }
}

@MainActor
private final class PageRemovalState: ObservableObject {
    @Published var pending: PageRemoval?
    @Published var working = false
    @Published var issue: String?
    var failed: (id: String, command: PageChange)?
}

struct PageRemovalActions: ViewModifier {
    @EnvironmentObject private var removal: PageRemovalState
    let page: PageSummary

    func body(content: Content) -> some View {
        content
            .contextMenu { actions }
            .swipeActions(edge: .trailing, allowsFullSwipe: false) { actions }
    }

    private var actions: some View {
        ForEach(page.removalOptions, id: \.self) { kind in
            Button(kind.label, systemImage: "trash", role: .destructive) {
                removal.pending = PageRemoval(page: page, kind: kind)
            }
            .disabled(removal.working)
        }
    }
}

struct PageRemovalManagement: ViewModifier {
    @EnvironmentObject private var pages: WorkspacePages
    @StateObject private var removal = PageRemovalState()
    let model: Controller

    func body(content: Content) -> some View {
        content
            .environmentObject(removal)
            .alert(removal.pending?.title ?? Text("Delete from Pages"),
                   isPresented: presented($removal.pending), presenting: removal.pending) { request in
                Button("Cancel", role: .cancel) {}
                Button(request.kind.label, role: .destructive) { remove(request) }
            } message: { request in
                request.message
            }
            .alert("Couldn’t delete from Pages", isPresented: presented($removal.issue),
                   presenting: removal.issue) { _ in
                Button("OK", role: .cancel) {}
            } message: { issue in
                Text(verbatim: issue)
            }
            .onChange(of: model.privacy.generation) {
                removal.pending = nil
                removal.failed = nil
                removal.issue = nil
            }
    }

    private func presented<Value>(_ value: Binding<Value?>) -> Binding<Bool> {
        Binding(get: { value.wrappedValue != nil }, set: { if !$0 { value.wrappedValue = nil } })
    }

    private func remove(_ request: PageRemoval) {
        guard !removal.working else { return }
        removal.working = true
        let id = request.page.id
        let previous = removal.failed?.id == id ? removal.failed?.command : nil
        let command = PageChange(request.kind.operation, summary: request.page, retrying: previous)
        let session = model.privacy.generation
        let api = PageAccess(model)
        Task {
            defer { removal.working = false }
            do {
                try await api.remove(id, command: command)
                removal.failed = nil
                if request.kind.removesEntry(request.page), pages.selection == id { pages.close() }
                pages.invalidate()
            } catch is CancellationError {
                return
            } catch {
                guard session == model.privacy.generation else { return }
                removal.failed = (id, command)
                removal.issue = error.localizedDescription
                if case NexError.api(let status, _) = error, status == 404 || status == 409 {
                    pages.invalidate()
                }
            }
        }
    }
}
