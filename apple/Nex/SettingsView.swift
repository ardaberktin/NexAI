import SwiftUI

struct SettingsView: View {
    #if os(iOS)
    @Environment(\.dismiss) private var dismiss
    @State private var path: [SettingsCategory]

    init(model: Controller, initialCategory: SettingsCategory? = nil) {
        self.model = model
        _path = State(initialValue: initialCategory.map { [$0] } ?? [])
    }
    #else
    @State private var selection: SettingsCategory?

    init(model: Controller) {
        self.model = model
        _selection = State(initialValue: model.serverProfile == nil ? .excalibur : .workspace)
    }
    #endif

    @ObservedObject var model: Controller
    @State private var query = ""

    private var matchingGroups: [SettingsGroup] {
        SettingsGroup.allCases.filter { !$0.categories(matching: query).isEmpty }
    }

    private var categories: some View {
        ForEach(matchingGroups, id: \.self) { group in
            Section(group.title) {
                ForEach(group.categories(matching: query), id: \.self) { category in
                    #if os(iOS)
                    NavigationLink(value: category) { category.label }
                    #else
                    category.label.tag(category)
                    #endif
                }
            }
        }
    }

    var body: some View {
        #if os(iOS)
        NavigationStack(path: $path) {
            List { categories }
            .listStyle(.insetGrouped)
            .searchable(text: $query, prompt: "Search settings")
            .overlay { if matchingGroups.isEmpty { ContentUnavailableView.search(text: query) } }
            .navigationTitle("Settings")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar { done }
            .navigationDestination(for: SettingsCategory.self) { category in
                SettingsPage(model: model, category: category)
                    .toolbar { done }
            }
        }
        #else
        NavigationSplitView {
            List(selection: $selection) { categories }
            .listStyle(.sidebar)
            .searchable(text: $query, prompt: "Search settings")
            .overlay { if matchingGroups.isEmpty { ContentUnavailableView.search(text: query) } }
            .navigationTitle("Settings")
            .navigationSplitViewColumnWidth(min: 190, ideal: 210)
        } detail: {
            if let selection {
                SettingsPage(model: model, category: selection)
                    .id(selection)
            } else {
                ContentUnavailableView("Select a Settings Category", systemImage: "gearshape")
            }
        }
        #endif
    }

    #if os(iOS)
    private var done: some ToolbarContent {
        ToolbarItem(placement: .confirmationAction) {
            Button("Done") { dismiss() }
        }
    }
    #endif
}

private enum SettingsGroup: String, CaseIterable {
    case preferences, connections, devices

    var title: LocalizedStringKey {
        switch self {
        case .preferences: "Preferences"
        case .connections: "Accounts & connections"
        case .devices: "Devices & models"
        }
    }

    func categories(matching query: String) -> [SettingsCategory] {
        SettingsCategory.allCases.filter {
            $0.group == self && $0.matches(query)
        }
    }
}

enum SettingsCategory: CaseIterable, Hashable {
    case workspace
    case avatar
    case speech
    case proactive
    case notifications
    case privacy
    case nexAccount
    case accounts
    case mcp
    case excalibur
    case models
    #if os(iOS)
    case watch
    #endif

    fileprivate func matches(_ query: String) -> Bool {
        if query.isEmpty || name.localizedStandardContains(query) { return true }
        if self == .speech {
            let topics = ["Face recognition", "Facial recognition", "Enroll your face", "Face profile", "Face enrollment",
                          "Voice recognition", "Enroll your voice", "Voice enrollment", "Camera and private video"]
            return topics.contains { $0.localizedStandardContains(query) }
        }
        guard self == .privacy else { return false }
        return ChatPrivacy.Setting.allCases.contains { $0.title.localizedStandardContains(query) }
    }

    fileprivate var group: SettingsGroup {
        switch self {
        case .workspace, .avatar, .speech, .proactive, .notifications, .privacy: .preferences
        case .accounts, .nexAccount, .mcp: .connections
        case .models, .excalibur: .devices
        #if os(iOS)
        case .watch: .devices
        #endif
        }
    }

    var title: LocalizedStringKey { LocalizedStringKey(name) }

    fileprivate var name: String {
        switch self {
        case .workspace: "Workspace"
        case .avatar: "Nex Avatar"
        case .speech: "Voice & Recording"
        case .proactive: "Proactive Assistance"
        case .notifications: "Notifications"
        case .privacy: "Privacy & Security"
        case .nexAccount: "Nex Account"
        case .accounts: "Connected Accounts"
        case .mcp: "MCP Servers"
        case .excalibur: "Excalibur"
        case .models: "Language Models"
        #if os(iOS)
        case .watch: "Apple Watch"
        #endif
        }
    }

    private var symbol: String {
        switch self {
        case .workspace: "rectangle.grid.2x2"
        case .avatar: "face.smiling"
        case .speech: "waveform"
        case .proactive: "bubble.left.and.sparkles"
        case .notifications: "bell"
        case .privacy: "lock.shield"
        case .nexAccount: "person.crop.circle"
        case .accounts: "link"
        case .mcp: "point.3.connected.trianglepath.dotted"
        case .excalibur: "externaldrive.connected.to.line.below"
        case .models: "cpu"
        #if os(iOS)
        case .watch: "applewatch"
        #endif
        }
    }

    var label: some View {
        Label(title, systemImage: symbol)
    }
}
