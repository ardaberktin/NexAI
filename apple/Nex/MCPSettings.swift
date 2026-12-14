import SwiftUI

struct MCPSettings: View {
    @ObservedObject var model: Controller
    @ObservedObject private var privacy: AppPrivacy
    @State private var items: [MCPConnection] = []
    @State private var error: String?
    @State private var operation: UUID?
    @State private var adding = false
    @State private var removing: MCPConnection?

    init(model: Controller) {
        self.model = model
        privacy = model.privacy
    }

    private var busy: Bool { operation != nil }

    private var scope: String? {
        privacy.connected ? model.serverProfile?.account.deviceId : nil
    }

    var body: some View {
        Section {
            if scope != nil {
                ForEach(items) { item in
                    DisclosureGroup {
                        controls(item).disabled(busy)
                    } label: {
                        VStack(alignment: .leading, spacing: 3) {
                            Text(item.name)
                            HStack {
                                Text(item.connectionLabel)
                                Text("· \(item.tools.count) tools · \(item.host)")
                            }
                            .font(.caption)
                            .foregroundStyle(.secondary)
                        }
                    }
                }
                Button("Add MCP Server", systemImage: "plus") { adding = true }
                    .disabled(busy)
                if items.contains(where: \.enabled) {
                    Button("Refresh connection status", systemImage: "arrow.clockwise") {
                        Task { await load() }
                    }
                    .disabled(busy)
                }
                if busy { ProgressView("Contacting Nex…") }
                if let error {
                    Text(error).foregroundStyle(.red)
                    Button("Reload Connections") { Task { await load() } }.disabled(busy)
                }
            } else if model.serverProfile == nil {
                Text("Sign in to Nex to connect an MCP server.").foregroundStyle(.secondary)
            } else {
                Text("Unlock your workspace to manage MCP servers.").foregroundStyle(.secondary)
            }
        } header: {
            Text("MCP Servers")
        } footer: {
            Text("Choose which tools Nex can use. Tool inputs are sent to the connected server.")
        }
        .task(id: scope) { await load() }
        .onChange(of: scope) {
            items = []
            error = nil
            adding = false
            removing = nil
            operation = nil
        }
        .sheet(isPresented: $adding) {
            MCPConnectionEditor { draft in
                guard let scope else { throw CancellationError() }
                let generation = privacy.generation
                let item = try await model.addMCPConnection(draft)
                guard self.scope == scope, generation == privacy.generation else { throw CancellationError() }
                replace(item)
            }
        }
        .confirmationDialog("Remove MCP server?", isPresented: Binding(
            get: { removing != nil }, set: { if !$0 { removing = nil } }
        ), presenting: removing) { item in
            Button("Remove \(item.name)", role: .destructive) {
                Task {
                    await perform {
                        try await model.removeMCPConnection(item)
                        return items.filter { $0.id != item.id }
                    }
                }
            }
        } message: { _ in
            Text("Nex will lose access to these tools, including from goals that use them.")
        }
    }

    @ViewBuilder
    private func controls(_ item: MCPConnection) -> some View {
        LabeledContent("Transport") { Text(item.transport.title) }
        LabeledContent("Authentication") { Text(item.hasCredentials ? "Configured" : "None") }
        Toggle("Enabled", isOn: setting(item.enabled, item: item, key: "enabled"))
        Toggle("Allow read-only tools in goals", isOn: setting(item.allowGoals, item: item, key: "allow_goals"))
            .disabled(!item.enabled || (!item.hasReadTools && !item.allowGoals))
        if item.tools.contains(where: { $0.access == nil }) {
            Text("Update the Nex server to manage access for individual tools.")
                .foregroundStyle(.secondary)
        }
        ForEach(item.tools) { tool in
            if tool.access != nil {
                toolAccess(tool, on: item)
            } else {
                LabeledContent(tool.name) { Text(tool.readOnly ? "Read only" : "May make changes") }
            }
        }
        Button("Refresh Tools", systemImage: "arrow.clockwise") {
            Task { await perform { replacing(try await model.refreshMCPConnection(item)) } }
        }
        Button("Remove Server", role: .destructive) { removing = item }
    }

    private func toolAccess(_ tool: MCPConnection.Tool, on item: MCPConnection) -> some View {
        MCPToolAccessRow(tool: tool) { access in
            Task { await perform { replacing(try await model.updateMCPTool(item, tool: tool, access: access)) } }
        } setGoalWrites: { allowed in
            Task {
                await perform { replacing(try await model.updateMCPTool(item, tool: tool, allowGoalWrites: allowed)) }
            }
        }
    }

    private func setting(_ value: Bool, item: MCPConnection, key: String) -> Binding<Bool> {
        Binding(get: { value }, set: { next in
            Task {
                await perform {
                    let updated = try await model.updateMCPConnection(item, changes: [key: next])
                    if key == "enabled", next {
                        return replacing(try await model.checkMCPConnection(updated))
                    }
                    return replacing(updated)
                }
            }
        })
    }

    private func replacing(_ item: MCPConnection) -> [MCPConnection] {
        (items.filter { $0.id != item.id } + [item]).sorted {
            $0.name.localizedStandardCompare($1.name) == .orderedAscending
        }
    }

    private func replace(_ item: MCPConnection) {
        items = replacing(item)
    }

    private func load() async {
        await perform { try await model.checkMCPConnections() }
    }

    private func perform(_ action: () async throws -> [MCPConnection]) async {
        guard let scope, !busy else { return }
        let generation = privacy.generation
        let request = UUID()
        operation = request
        error = nil
        defer { if operation == request { operation = nil } }
        do {
            let updated = try await action()
            guard !Task.isCancelled, scope == self.scope, generation == privacy.generation else { return }
            items = updated
        } catch {
            guard !Task.isCancelled, scope == self.scope, generation == privacy.generation else { return }
            let cached = try? await model.mcpConnections()
            guard !Task.isCancelled, scope == self.scope, generation == privacy.generation else { return }
            items = cached ?? []
            self.error = error.localizedDescription
        }
    }
}

private struct MCPToolAccessRow: View {
    let tool: MCPConnection.Tool
    let setAccess: (MCPToolAccess) -> Void
    let setGoalWrites: (Bool) -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            Picker(selection: Binding(get: { tool.selectedAccess }, set: setAccess)) {
                ForEach(MCPToolAccess.allCases) { access in
                    Text(access.title).tag(access)
                }
            } label: {
                VStack(alignment: .leading, spacing: 3) {
                    Text(tool.name)
                    Text(capability).font(.caption).foregroundStyle(.secondary)
                }
            }
            if !tool.readOnly && tool.selectedAccess.allowsWrite {
                Toggle("Allow writes in goals", isOn: Binding(get: { tool.allowGoalWrites == true }, set: setGoalWrites))
                    .accessibilityLabel("Allow writes in goals for \(tool.name)")
            }
        }
    }

    private var capability: LocalizedStringKey {
        if tool.readOnly {
            return tool.selectedAccess == .write ? "Requires read access" : "Server marks this tool read-only"
        }
        return tool.selectedAccess == .read ? "Requires write access" : "Can change external data"
    }
}
