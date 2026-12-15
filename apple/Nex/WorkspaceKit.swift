import SwiftUI

enum WorkspaceStyle {
    static let readable: CGFloat = 680
    #if os(macOS)
    static let pageWidth: CGFloat = 1440
    static let conversationWidth: CGFloat = 840
    static let inset: CGFloat = 28
    #else
    static let pageWidth = readable
    static let conversationWidth = readable
    static let inset: CGFloat = 20
    #endif
    static let accent = Color.accentColor

    static func background(_ scheme: ColorScheme) -> Color {
        scheme == .dark ? Color(red: 0.055, green: 0.078, blue: 0.08) :
            Color(red: 0.964, green: 0.971, blue: 0.958)
    }
}

extension View {
    @ViewBuilder func chatGlass(radius: CGFloat = 100, interactive: Bool = true) -> some View {
        let shape = RoundedRectangle(cornerRadius: radius, style: .circular)
        if #available(iOS 26, macOS 26, *) {
            glassEffect(.regular.interactive(interactive), in: shape)
        } else {
            background(.regularMaterial, in: shape)
                .overlay { shape.strokeBorder(.primary.opacity(0.1)).allowsHitTesting(false) }
        }
    }
}

struct ChatHeaderFade: View {
    var body: some View {
        Rectangle()
            .fill(.regularMaterial)
            .mask(LinearGradient(colors: [.black, .black, .clear], startPoint: .top, endPoint: .bottom))
            .ignoresSafeArea(edges: .top)
            .allowsHitTesting(false)
            .accessibilityHidden(true)
    }
}

struct NexMark: View {
    let size: CGFloat

    var body: some View {
        Image(systemName: "waveform")
            .font(.system(size: size * 0.5, weight: .bold))
            .foregroundStyle(Color(red: 0.60, green: 0.92, blue: 0.81))
            .frame(width: size, height: size)
            .background(
                LinearGradient(colors: [Color(red: 0.12, green: 0.34, blue: 0.31),
                                        Color(red: 0.04, green: 0.12, blue: 0.16)],
                               startPoint: .topLeading, endPoint: .bottomTrailing), in: Circle())
            .accessibilityHidden(true)
    }
}

struct WorkspacePage<Actions: View, Content: View>: View {
    let title: LocalizedStringKey
    let subtitle: String
    var fullWidthTitle = false
    @ViewBuilder var actions: () -> Actions
    @ViewBuilder var content: () -> Content

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 22) {
                #if os(macOS)
                if fullWidthTitle { heading }
                #else
                if fullWidthTitle {
                    VStack(alignment: .leading, spacing: 14) {
                        HStack(spacing: 10) { actions() }
                        heading
                    }
                } else {
                    HStack(alignment: .center, spacing: 10) {
                        heading
                        Spacer(minLength: 0)
                        actions()
                    }
                }
                #endif
                content()
            }
            .frame(maxWidth: WorkspaceStyle.pageWidth, alignment: .leading)
            .padding(.horizontal, WorkspaceStyle.inset)
            .padding(.top, 20)
            .padding(.bottom, 22)
            .frame(maxWidth: .infinity)
        }
        #if os(macOS)
        .navigationSubtitle(fullWidthTitle ? "" : subtitle)
        .toolbar { ToolbarItemGroup(placement: .primaryAction) { actions() } }
        #else
        .scrollIndicators(.hidden)
        #endif
    }

    private var heading: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(title)
                .font(.system(.largeTitle, design: .rounded, weight: .bold))
                .accessibilityAddTraits(.isHeader)
            if !subtitle.isEmpty {
                Text(subtitle).font(.subheadline).foregroundStyle(.secondary)
            }
        }
    }
}

struct WorkspaceIcon: View {
    let symbol: String
    var tint: Color = WorkspaceStyle.accent
    var body: some View {
        Image(systemName: symbol)
            .font(.system(size: 19, weight: .semibold))
            .foregroundStyle(tint)
            .frame(width: 42, height: 42)
            .background(tint.opacity(0.12), in: RoundedRectangle(cornerRadius: 14))
            .accessibilityHidden(true)
    }
}

struct WorkspaceEmpty: View {
    let title: LocalizedStringKey
    let symbol: String
    let detail: LocalizedStringKey
    var detailFont: Font = .subheadline

    var body: some View {
        VStack(spacing: 12) {
            WorkspaceIcon(symbol: symbol)
                .padding(9)
                .background(WorkspaceStyle.accent.opacity(0.045), in: RoundedRectangle(cornerRadius: 20))
            Text(title).font(.system(.title3, design: .rounded, weight: .semibold))
            Text(detail).font(detailFont).foregroundStyle(.secondary).lineSpacing(3).frame(maxWidth: 360)
        }
        .multilineTextAlignment(.center)
        .frame(maxWidth: .infinity)
        .padding(.vertical, 32)
        .padding(.horizontal, 24)
    }
}

struct WorkspaceIssue: View {
    let message: String
    var retry: (() async -> Void)?

    var body: some View {
        HStack(alignment: .top, spacing: 9) {
            Image(systemName: "exclamationmark.circle").foregroundStyle(.orange)
            Text(message).frame(maxWidth: .infinity, alignment: .leading)
            if let retry {
                Button("Retry") { Task { await retry() } }
            }
        }
        .font(.subheadline)
        .padding(12)
        .background(.regularMaterial, in: RoundedRectangle(cornerRadius: 15))
        .overlay(RoundedRectangle(cornerRadius: 15).stroke(.orange.opacity(0.18)).allowsHitTesting(false))
        .accessibilityElement(children: .contain)
    }
}

struct WorkspaceSheet<Content: View>: View {
    @Environment(\.dismiss) private var dismiss
    let title: LocalizedStringKey
    @ViewBuilder var content: () -> Content

    var body: some View {
        NavigationStack {
            content()
                .navigationTitle(title)
                #if os(iOS)
                .navigationBarTitleDisplayMode(.inline)
                #endif
                .toolbar {
                    ToolbarItem(placement: .cancellationAction) {
                        Button("Done") { dismiss() }
                    }
                }
        }
        #if os(macOS)
        .frame(minWidth: 460, minHeight: 420)
        #endif
    }
}
