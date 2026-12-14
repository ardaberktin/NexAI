import SwiftUI

struct ComputerPanel: View {
    let model: Controller
    let status: StudioActivity
    let image: Image
    @State private var error: String?
    @State private var expanded = false
    @State private var submitting = false

    private struct Command: Encodable {
        let id: String
        let action: String
        let x: Double?
        let y: Double?
        let delta: Double?
    }

    private var mine: Bool { status.mine == true }
    private var occupied: Bool { status.controlled == true && !mine }
    private var label: String {
        if occupied { return "Controlled on another device" }
        if mine { return "You’re in control" }
        return "Nex’s computer"
    }

    var body: some View {
        VStack(spacing: 6) {
            HStack {
                Image(systemName: "desktopcomputer").foregroundStyle(WorkspaceStyle.accent)
                VStack(alignment: .leading, spacing: 1) {
                    Text(label).font(.caption.weight(.semibold))
                    Text(status.host ?? "").lineLimit(1).truncationMode(.middle)
                        .font(.caption2).foregroundStyle(.secondary)
                }
                Spacer(minLength: 2)
                Button(expanded ? "Shrink" : "Expand", systemImage: expanded ?
                       "arrow.down.right.and.arrow.up.left" : "arrow.up.left.and.arrow.down.right") {
                    expanded.toggle()
                }
                .labelStyle(.iconOnly)
                .frame(minWidth: 30, minHeight: 32)
                if !occupied {
                    Button(mine ? "Resume" : "Take over") { send(mine ? "resume" : "take") }
                        .font(.caption.weight(.semibold)).buttonStyle(.borderedProminent)
                        .buttonBorderShape(.capsule)
                }
            }
            viewport
            if mine {
                HStack {
                    Button("Back", systemImage: "chevron.left") { send("back") }
                    Spacer()
                    Text("Nex resumes after 12s idle").foregroundStyle(.secondary)
                }
                .font(.caption)
            }
            if let error {
                Text(error).font(.caption).foregroundStyle(.secondary)
            }
        }
        .disabled(status.finished == true || submitting)
        .padding(10)
        .frame(maxWidth: expanded ? 660 : 450)
        .background(.regularMaterial, in: RoundedRectangle(cornerRadius: 20))
        .overlay(RoundedRectangle(cornerRadius: 20).strokeBorder(.primary.opacity(0.1)))
        .shadow(color: .black.opacity(0.06), radius: 10, y: 3)
    }

    private var viewport: some View {
        image.resizable().aspectRatio(1.6, contentMode: .fit)
            .clipShape(RoundedRectangle(cornerRadius: 12))
            .overlay {
                GeometryReader { geometry in
                    Color.clear.contentShape(Rectangle())
                        .gesture(DragGesture(minimumDistance: 0).onEnded { value in
                            let size = geometry.size
                            guard size.width > 0, size.height > 0 else { return }
                            if abs(value.translation.height) > 6 {
                                send("scroll", delta: min(2, max(-2, -value.translation.height / size.height)))
                            } else if abs(value.translation.width) < 7 {
                                send("tap", x: value.startLocation.x / size.width, y: value.startLocation.y / size.height)
                            }
                        })
                }
            }
            .allowsHitTesting(!occupied)
            .accessibilityElement()
            .accessibilityLabel("Live browser on \(status.host ?? "Excalibur")")
            .accessibilityHint("Tap a link or swipe to take control")
            .accessibilityAction(named: "Scroll down") { send("scroll", delta: 0.75) }
            .accessibilityAction(named: "Scroll up") { send("scroll", delta: -0.75) }
            .frame(maxHeight: expanded ? 350 : 135)
    }

    private func send(_ action: String, x: Double? = nil, y: Double? = nil, delta: Double? = nil) {
        guard let id = status.id, !submitting, !occupied else { return }
        let command = Command(id: id, action: action, x: x, y: y, delta: delta)
        submitting = true
        Task {
            defer { submitting = false }
            do {
                let _: [String: Bool] = try await model.connection().send("/v1/workspace/studio/activity", body: command)
                error = nil
            } catch { self.error = error.localizedDescription }
        }
    }
}
