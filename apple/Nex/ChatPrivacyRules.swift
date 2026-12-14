import SwiftUI

enum ChatPrivacyGroup: CaseIterable {
    case messages, tools, projects, personal

    var rules: [ChatPrivacy.Setting] {
        switch self {
        case .messages: [.photos, .general, .main, .side, .recall]
        case .tools: [.web, .browser, .python, .weather, .nexHelp]
        case .projects: [.code, .math, .images, .writing, .work, .education]
        case .personal: [.health, .fitness, .finances, .legal, .identity, .credentials,
                         .location, .relationships, .feelings, .beliefs]
        }
    }

    var title: LocalizedStringKey {
        switch self {
        case .messages: "Messages & photos"
        case .tools: "Web, Python & other tools"
        case .projects: "Code, images & projects"
        case .personal: "Personal topics"
        }
    }

    var icon: String {
        switch self {
        case .messages: "photo.on.rectangle"
        case .tools: "globe"
        case .projects: "chevron.left.forwardslash.chevron.right"
        case .personal: "person.crop.circle"
        }
    }

    var detail: LocalizedStringKey {
        switch self {
        case .messages: "Attached photos include screenshots. General messages use no tools. A history lookup retrieves older exchanges from this chat."
        case .tools: "These rules apply when Nex plans to use a tool. Python covers calculations and code execution. Use Code & debugging for programming questions that need no tool."
        case .projects, .personal: "Nex checks the message text, even without tools. This adds a model check. Uncertain matches stay private. The attached photo rule covers every image you send."
        }
    }
}

extension ChatPrivacy.Setting {
    var title: String {
        switch self {
        case .enabled: String(localized: "Enable Private Chat")
        case .all: String(localized: "Keep all new messages private")
        case .main: String(localized: "Main chat")
        case .side: String(localized: "Side chats")
        case .general: String(localized: "General messages")
        case .photos: String(localized: "Attached photos & screenshots")
        case .recall: String(localized: "Chat history lookups")
        case .web: String(localized: "Web searches & news")
        case .browser: String(localized: "Browsing web pages")
        case .python: String(localized: "Python calculations & code")
        case .weather: String(localized: "Weather lookups")
        case .nexHelp: String(localized: "Nex help")
        case .code: String(localized: "Code & debugging")
        case .math: String(localized: "Math & data analysis")
        case .images: String(localized: "Photos, design & image prompts")
        case .writing: String(localized: "Writing & translation")
        case .work: String(localized: "Work & business")
        case .education: String(localized: "School & exams")
        case .health: String(localized: "Physical & mental health")
        case .fitness: String(localized: "Fitness & nutrition")
        case .finances: String(localized: "Money & taxes")
        case .legal: String(localized: "Legal matters & immigration")
        case .identity: String(localized: "Identity & contact details")
        case .credentials: String(localized: "Passwords & access codes")
        case .location: String(localized: "Locations & travel")
        case .relationships: String(localized: "Family & relationships")
        case .feelings: String(localized: "Feelings & personal reflections")
        case .beliefs: String(localized: "Religion & politics")
        }
    }
}
