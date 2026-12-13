import SwiftUI

struct ChatDay: Identifiable {
    let date: Date?
    var messages: [WorkspaceMessage]
    var id: String {
        if let date { return "day-\(date.timeIntervalSince1970)" }
        return "unknown-" + (messages.first?.id ?? "")
    }

    static func sections(_ messages: [WorkspaceMessage], calendar: Calendar = .current) -> [ChatDay] {
        var days = [ChatDay]()
        for message in messages {
            let day = WorkspaceDate.instant(message.date).map(calendar.startOfDay(for:))
            if days.isEmpty || days.last?.date != day { days.append(ChatDay(date: day, messages: [])) }
            days[days.count - 1].messages.append(message)
        }
        return days
    }
}

struct DaySeparator: View {
    let date: Date

    var body: some View {
        HStack(spacing: 12) {
            line
            Group {
                if Calendar.current.isDateInToday(date) {
                    Text("Today")
                } else if Calendar.current.isDateInYesterday(date) {
                    Text("Yesterday")
                } else {
                    Text(date, format: .dateTime.weekday(.abbreviated).month(.abbreviated).day().year())
                }
            }
            .font(.caption.weight(.medium)).foregroundStyle(.secondary)
            .fixedSize(horizontal: false, vertical: true)
            .padding(.vertical, 6).padding(.horizontal, 12)
            .background(.thinMaterial, in: Capsule())
            .accessibilityAddTraits(.isHeader)
            line
        }
    }

    private var line: some View {
        Rectangle().fill(.secondary.opacity(0.14)).frame(height: 1).accessibilityHidden(true)
    }
}
