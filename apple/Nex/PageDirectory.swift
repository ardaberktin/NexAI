import SwiftUI

@MainActor
private final class PageDirectoryState: ObservableObject {
    @Published var results = PageResults()
    @Published var issue: String?
    @Published var cursor: String?
    @Published var loading = false

    func reset() {
        results = PageResults()
        issue = nil
        cursor = nil
        loading = false
    }
}

/// Observe the enclosing List once. Individual sidebar rows can be recycled as the user scrolls.
struct PageDirectorySync: ViewModifier {
    @Environment(\.scenePhase) private var scene
    @EnvironmentObject private var pages: WorkspacePages
    @StateObject private var directory = PageDirectoryState()
    @ObservedObject var model: Controller
    let search: String

    private struct Query: Equatable {
        let search: String
        let change: Int
        let session: UUID?
        let active: Bool
    }

    private var query: Query {
        let privacy = model.privacy
        let connected = privacy.unlocked && privacy.connected && model.workspaceFeatures?[.pages] == true
        return Query(search: String(search.trimmingCharacters(in: .whitespacesAndNewlines).prefix(100)),
                     change: pages.change, session: connected ? privacy.generation : nil, active: scene == .active)
    }

    func body(content: Content) -> some View {
        content
            .environmentObject(directory)
            .modifier(PageRemovalManagement(model: model))
            .task(id: query) { await observe(query) }
            .task(id: directory.cursor) {
                if let cursor = directory.cursor { await load(after: cursor, for: query) }
            }
    }

    private func observe(_ request: Query) async {
        guard request.session != nil else { directory.reset(); return }
        guard request.active else { return }
        directory.reset()
        directory.loading = true
        if !request.search.isEmpty {
            do { try await Task.sleep(for: .milliseconds(250)) } catch { return }
        }
        let api = PageAccess(model)
        while !Task.isCancelled {
            if directory.cursor == nil {
                do {
                    let result = try await api.directory(request.search, version: directory.results.version)
                    guard query == request else { return }
                    if directory.cursor == nil {
                        _ = directory.results.apply(result, after: nil)
                        directory.issue = nil
                    }
                } catch NexError.api(404, _) {
                    directory.issue = "Update the Excalibur service to use Pages."
                    directory.loading = false
                    return
                } catch {
                    if Task.isCancelled { return }
                    directory.issue = error.localizedDescription
                }
                directory.loading = false
            }
            do { try await Task.sleep(for: .seconds(12)) } catch { return }
        }
    }

    private func load(after next: String, for request: Query) async {
        defer { if directory.cursor == next { directory.cursor = nil } }
        do {
            let result = try await PageAccess(model).directory(request.search, cursor: next)
            guard query == request, directory.cursor == next else { return }
            if !directory.results.apply(result, after: next) { pages.invalidate() }
        } catch {
            if !Task.isCancelled { directory.issue = error.localizedDescription }
        }
    }
}

struct PageDirectory: View {
    @EnvironmentObject private var pages: WorkspacePages
    @EnvironmentObject private var directory: PageDirectoryState
    @Binding var search: String
    var close: () -> Void = {}

    var body: some View {
        Section("Pages") {
            #if os(macOS)
            TextField("Search Pages", text: $search)
                .textFieldStyle(.roundedBorder)
            #endif
            Button("New Page", systemImage: "plus") {
                close()
                pages.create()
            }
            .foregroundStyle(WorkspaceStyle.accent)
            .buttonStyle(.plain)
            .padding(.vertical, 4)
            ForEach(directory.results.items) { item in
                Button {
                    close()
                    pages.open(item.id, draft: item.draftOnly)
                } label: {
                    row(item)
                }
                .buttonStyle(.plain)
                .accessibilityAddTraits(pages.selection == item.id ? .isSelected : [])
                .modifier(PageRemovalActions(page: item))
            }
            if let issue = directory.issue {
                Text(issue).font(.caption).foregroundStyle(.secondary)
                Button("Retry") { pages.invalidate() }
            } else if directory.loading || directory.cursor != nil {
                ProgressView().controlSize(.small)
            } else if let next = directory.results.next {
                Button("More Pages") { directory.cursor = next }
            } else if !search.isEmpty && directory.results.items.isEmpty {
                Text("No matching Pages").font(.callout).foregroundStyle(.secondary)
            }
        }
        #if os(iOS)
        .listRowBackground(Color.clear)
        .listRowSeparator(.hidden)
        #endif
    }

    private func row(_ item: PageSummary) -> some View {
        let selected = pages.selection == item.id
        return HStack(spacing: 10) {
            Image(systemName: item.icon)
                .frame(width: 22)
                .foregroundStyle(WorkspaceStyle.accent)
            Text(verbatim: item.title).fontWeight(selected ? .semibold : .regular)
                .lineLimit(2)
                .multilineTextAlignment(.leading)
            Spacer(minLength: 0)
            if item.hasDraft {
                Image(systemName: "pencil").font(.caption).foregroundStyle(.secondary)
                    .accessibilityLabel("Draft")
            }
        }
        #if os(iOS)
        .frame(minHeight: 44)
        #endif
        .padding(.vertical, 4)
        .padding(.horizontal, 4)
        .background(selected ? WorkspaceStyle.accent.opacity(0.14) : .clear, in: RoundedRectangle(cornerRadius: 8))
        .contentShape(Rectangle())
    }
}
