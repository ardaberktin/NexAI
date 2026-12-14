import SwiftUI

private struct HabitSubmission: Encodable {
    let id: String
    let started: String
    let title: String
    let detail: String
    let food: Int?
    let grams: Double?
    let zone = NexDate.timeZone
    let confirmed = true
}

private struct LocalFood: Decodable, Identifiable {
    let id: Int
    let title: String
    let kcal: Double
}

struct HabitEditor: View {
    let model: Controller
    let suggestion: String?
    @Environment(\.dismiss) private var dismiss
    @State private var id = nexID()
    @State private var title = ""
    @State private var detail = ""
    @State private var date = Date.now
    @State private var food: LocalFood?
    @State private var grams: Double?
    @State private var saving = false
    @State private var issue: String?
    private let choices = ["Meal", "Hydration", "Sleep", "Rest", "Break", "Exercise"]

    var body: some View {
        WorkspaceSheet(title: "Review habit") {
            Form {
                Section {
                    Menu("Choose a habit") {
                        ForEach(choices, id: \.self) { choice in Button(choice) { title = choice } }
                    }
                    TextField("Habit name", text: $title)
                    DatePicker("When", selection: $date, in: ...Date.now)
                    TextField("Details or amount", text: $detail, axis: .vertical)
                } footer: {
                    Text("Use any name for a custom habit. Only entries you confirm are saved.")
                }
                Section("Optional nutrition estimate") {
                    if let food {
                        Text(food.title)
                        TextField("Portion in grams", value: $grams, format: .number)
                            #if os(iOS)
                            .keyboardType(.decimalPad)
                            #endif
                        if let grams, grams > 0 {
                            let kcal = (food.kcal * grams / 100).formatted(.number.precision(.fractionLength(0...1)))
                            Text("About \(kcal) kcal").font(.headline)
                        }
                        Button("Remove food") { self.food = nil; grams = nil }
                    } else {
                        LocalFoodSearch(model: model, selection: $food)
                    }
                }
                Section {
                    if let issue { Text(issue).foregroundStyle(.red) }
                    Button("Confirm and save") { Task { await save() } }
                        .buttonStyle(.borderedProminent)
                        .disabled(title.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty ||
                                  (food != nil && (!((grams ?? 0) > 0) || (grams ?? 0) > 10_000)))
                }
            }
            .formStyle(.grouped)
            .disabled(saving)
        }
        .onAppear { if title.isEmpty, let suggestion { title = suggestion } }
    }

    private func save() async {
        saving = true
        defer { saving = false }
        let body = HabitSubmission(id: id, started: NexDate.wire(date), title: title, detail: detail,
                                   food: food?.id, grams: grams)
        do {
            let _: [String: Bool] = try await model.connection().send("/v1/workspace/activity-habits", body: body)
            dismiss()
        } catch { issue = error.localizedDescription }
    }
}

private struct LocalFoodSearch: View {
    struct Result: Decodable {
        let available: Bool
        let items: [LocalFood]
    }

    let model: Controller
    @Binding var selection: LocalFood?
    @State private var query = ""
    @State private var items: [LocalFood] = []
    @State private var status: String?

    var body: some View {
        TextField("Search local USDA foods", text: $query)
            .onSubmit { Task { await search() } }
            .onChange(of: query) { items = []; status = nil }
        Button("Find foods") { Task { await search() } }
            .disabled(query.trimmingCharacters(in: .whitespacesAndNewlines).count < 2)
        if let status { Text(status).font(.caption).foregroundStyle(.secondary) }
        ForEach(items) { item in
            Button { selection = item } label: {
                VStack(alignment: .leading) {
                    Text(item.title)
                    Text("\(item.kcal.formatted()) kcal per 100 g").font(.caption).foregroundStyle(.secondary)
                }
            }
        }
    }

    private func search() async {
        let requested = query
        do {
            let response: Result = try await model.connection().get(
                "/v1/workspace/activity-foods", query: [.init(name: "q", value: requested)])
            guard query == requested else { return }
            items = response.items
            status = items.isEmpty ? "No local matches." : nil
            if !response.available { status = "Stage FoodData Central on this Nex server to use nutrition estimates." }
        } catch { status = error.localizedDescription }
    }
}
