import SwiftUI

struct ArchiveFilters: Equatable {
    enum Kind: String, CaseIterable {
        case recording, note, question, answer, gap
    }

    var kind: Kind?
    var day: Date?
}

struct ArchiveFilterBar: View {
    @Binding var filters: ArchiveFilters

    var body: some View {
        ViewThatFits(in: .horizontal) {
            HStack(spacing: 12) { controls }.fixedSize()
            VStack(alignment: .leading, spacing: 8) { controls }
        }
    }

    @ViewBuilder private var controls: some View {
        Picker("Type", selection: $filters.kind) {
            Text("All types").tag(ArchiveFilters.Kind?.none)
            ForEach(ArchiveFilters.Kind.allCases, id: \.self) { kind in
                Text(kind.rawValue.capitalized).tag(Optional(kind))
            }
        }
        .pickerStyle(.menu)
        .fixedSize()

        if let day = Binding($filters.day) {
            DatePicker("Date", selection: day, displayedComponents: .date)
                .datePickerStyle(.compact)
                .fixedSize()
            Button("Any date") { filters.day = nil }
        } else {
            Button("Filter by date", systemImage: "calendar") { filters.day = .now }
        }
    }
}

struct ArchiveMatch: View {
    let item: MemoryItem
    let open: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text(NexDate.display(item.started) + " · " + item.kind.capitalized)
                .font(.headline)
            Text(preview).lineLimit(4)
            Button("Open", action: open)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    var preview: AttributedString {
        guard let spans = item.preview, !spans.isEmpty else { return AttributedString(item.text) }
        return spans.reduce(into: AttributedString()) { text, span in
            var part = AttributedString(span.text)
            if span.matched {
                part.backgroundColor = Color.yellow.opacity(0.38)
                part.inlinePresentationIntent = .stronglyEmphasized
            }
            text.append(part)
        }
    }
}
