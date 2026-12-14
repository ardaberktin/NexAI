import SwiftUI

private struct ActivityInsightsSnapshot: Decodable {
    let coverage: Int
    let previous: Int
    let totals: [Total]
    let habits: [Habit]

    struct Total: Decodable, Identifiable {
        let title: String
        let seconds: Int
        let previous: Int
        var id: String { title }
    }

    struct Habit: Decodable, Identifiable {
        let id: String
        let title: String
        let started: String
        let detail: String
        let food: String?
        let grams: Double?
        let kcal: Double?
    }
}

struct ActivityInsights: View {
    let model: Controller
    let day: DaybookContext
    let change: String
    @State private var result: ActivityInsightsSnapshot?
    @State private var days = 1
    @State private var showingAll = false
    @State private var add = false
    @State private var deletion: ActivityInsightsSnapshot.Habit?
    @State private var issue: String?
    @State private var revision = 0

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            Picker("Breakdown", selection: $days) {
                Text("Day").tag(1)
                Text("Last 7 days").tag(7)
            }
            .pickerStyle(.segmented)
            if let issue { WorkspaceIssue(message: issue) { await load() } }
            if let result {
                header(result)
                ForEach(result.totals.prefix(showingAll ? result.totals.count : 4)) { total in
                    comparison(total, coverage: result.coverage)
                }
                if result.totals.count > 4 {
                    Button(showingAll ? "Show fewer" : "All activity types") { showingAll.toggle() }
                }
                Divider()
                HStack {
                    Text("Confirmed habits").font(.headline)
                    Spacer()
                    Button("Add", systemImage: "plus") { add = true }
                }
                if result.habits.isEmpty {
                    Text("No entries for this period.").font(.caption).foregroundStyle(.secondary)
                }
                ForEach(result.habits) { item in habit(item) }
            }
        }
        .task(id: "\(day.id)-\(days)-\(revision)-\(change)") {
            await load()
        }
        .onChange(of: day) { result = nil }
        .onChange(of: days) { result = nil }
        .sheet(isPresented: $add, onDismiss: { revision += 1 }) { HabitEditor(model: model, suggestion: nil) }
        .confirmationDialog("Delete this confirmed entry?", isPresented: Binding(
            get: { deletion != nil }, set: { if !$0 { deletion = nil } }), presenting: deletion
        ) { item in
            Button("Delete entry", role: .destructive) { Task { await remove(item) } }
        }
    }

    private func header(_ result: ActivityInsightsSnapshot) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            Label("\(duration(result.coverage)) observed across all devices", systemImage: "clock")
                .font(.headline)
            Text("Compared with \(duration(result.previous)) in the previous period. Different activities can overlap. Each activity counts overlapping recordings once.")
                .font(.caption).foregroundStyle(.secondary)
        }
    }

    private func comparison(_ total: ActivityInsightsSnapshot.Total, coverage: Int) -> some View {
        VStack(alignment: .leading, spacing: 3) {
            HStack(alignment: .firstTextBaseline) {
                Text(total.title).font(.subheadline.weight(.medium))
                Spacer()
                Text(duration(total.seconds)).monospacedDigit()
            }
            ProgressView(value: Double(total.seconds), total: Double(max(coverage, 1)))
            Text("Previously \(duration(total.previous))").font(.caption).foregroundStyle(.secondary)
        }
    }

    private func habit(_ item: ActivityInsightsSnapshot.Habit) -> some View {
        HStack(spacing: 10) {
            VStack(alignment: .leading, spacing: 3) {
                Text(item.title).font(.subheadline.weight(.medium))
                Text(NexDate.display(item.started)).font(.caption).foregroundStyle(.secondary)
                if !item.detail.isEmpty { Text(item.detail) }
                if let food = item.food, let grams = item.grams, let kcal = item.kcal {
                    Text("\(food) · \(grams.formatted()) g · ~\(kcal.formatted()) kcal").font(.caption)
                }
            }
            Spacer()
            Button("Delete entry", systemImage: "trash", role: .destructive) { deletion = item }
                .labelStyle(.iconOnly).buttonStyle(.borderless)
        }
    }

    private func duration(_ seconds: Int) -> String {
        Duration.seconds(seconds).formatted(.units(allowed: [.hours, .minutes, .seconds], maximumUnitCount: 2))
    }

    private func remove(_ item: ActivityInsightsSnapshot.Habit) async {
        do {
            let _: [String: Bool] = try await model.connection().send(
                "/v1/workspace/activity-habits", body: ["action": "delete", "id": item.id])
            revision += 1
        } catch { issue = error.localizedDescription }
    }

    private func load() async {
        do {
            let response: ActivityInsightsSnapshot = try await model.connection().get(
                "/v1/workspace/activity-insights", query: day.query + [.init(name: "days", value: String(days))])
            guard !Task.isCancelled else { return }
            result = response
            issue = nil
        } catch NexError.api(404, _) {
            // Earlier archive versions still provide the original timeline.
        } catch {
            if !Task.isCancelled { issue = error.localizedDescription }
        }
    }
}
