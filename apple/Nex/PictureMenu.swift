import SwiftUI

struct PictureAction {
    let title: LocalizedStringKey
    let symbol: String
    var role: ButtonRole?
    var disabled = false
    let perform: () -> Void
}

struct PictureMenu<Content: View>: View {
    let actions: [PictureAction]
    @ViewBuilder let label: () -> Content

    #if os(iOS)
    @State private var showing = false
    @State private var selection: PictureAction?

    var body: some View {
        // Keep the hit targets separate from the live portrait and the glass behind it.
        Button { showing = true } label: { label().contentShape(Rectangle()) }
            .popover(isPresented: $showing) {
                VStack(spacing: 0) {
                    ForEach(actions.indices, id: \.self) { index in
                        row(actions[index])
                    }
                }
                .padding(10)
                .frame(idealWidth: 270)
                .fixedSize(horizontal: false, vertical: true)
                .presentationCompactAdaptation(.popover)
                .onDisappear {
                    // Present pickers and the creator only once this popover has closed.
                    let action = selection
                    selection = nil
                    action?.perform()
                }
            }
    }

    private func row(_ action: PictureAction) -> some View {
        Button(role: action.role) {
            selection = action
            showing = false
        } label: {
            Label {
                Text(action.title)
                    .foregroundStyle(action.role == .destructive ? Color.red : .primary)
            } icon: {
                Image(systemName: action.symbol)
                    .foregroundStyle(action.role == .destructive ? Color.red : .accentColor)
            }
            .labelStyle(.titleAndIcon)
            .multilineTextAlignment(.leading)
            .padding(.horizontal, 14)
            .padding(.vertical, 8)
            .frame(maxWidth: .infinity, minHeight: 48, alignment: .leading)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .disabled(action.disabled)
    }
    #else
    var body: some View {
        Menu {
            ForEach(actions.indices, id: \.self) { index in
                let action = actions[index]
                Button(action.title, systemImage: action.symbol, role: action.role, action: action.perform)
                    .disabled(action.disabled)
            }
        } label: { label() }
        .menuOrder(.fixed)
        .menuIndicator(.hidden)
    }
    #endif
}
