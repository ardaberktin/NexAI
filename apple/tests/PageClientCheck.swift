import Foundation

@main
struct PageClientCheck {
    static func main() throws {
        try checkDirectory()
        try checkWireAndRetries()
        try checkRemovalOptions()
        try checkSnapshots()
        checkEditor()
        print("Page client checks passed.")
    }

    static func checkRemovalOptions() throws {
        for (revision, draftRevision, expected) in [
            (0, 1, [PageRemovalKind.draft]),
            (1, 0, [.page]),
            (1, 2, [.draft, .page])
        ] {
            let page = PageSummary(id: "1", title: "Books", icon: "book", revision: revision,
                                   draftRevision: draftRevision, updated: "", version: 1)
            precondition(page.removalOptions == expected)
            for kind in expected {
                let command = PageChange(kind.operation, summary: page)
                let data = try PageWire.encode(command)
                let body = try JSONSerialization.jsonObject(with: data) as! [String: Any]
                precondition(body["operation"] as? String == (kind == .draft ? "discard" : "delete"))
                precondition(body["revision"] as? Int == revision && body["draft_revision"] as? Int == draftRevision)
                precondition(kind.removesEntry(page) == (revision == 0 || kind == .page))
            }
        }
    }

    static func summary(_ index: Int) -> PageSummary {
        PageSummary(id: String(index), title: "Page \(index)", icon: "star", revision: 3,
                    draftRevision: 5, updated: "2026-12-11T00:00:00Z", version: 9)
    }

    static func checkDirectory() throws {
        var results = PageResults()
        let first = PageListing(version: 7, items: (0..<40).map(summary), nextCursor: "c1", unchanged: nil)
        precondition(results.apply(first, after: nil))
        let conditional = try PageWire.decode(PageListing.self, from: Data(#"{"version":7,"unchanged":true,"items":[]}"#.utf8))
        precondition(results.apply(conditional, after: nil))
        precondition(results.items.count == 40 && results.next == "c1")
        for batch in 1...30 {
            let start = batch * 40
            let next = PageListing(version: 7, items: (start - 1..<start + 40).map(summary),
                                   nextCursor: "c\(batch + 1)", unchanged: nil)
            precondition(results.apply(next, after: "c\(batch)"))
        }
        precondition(results.items.count == 1_240 && results.next == "c31")
        let changed = PageListing(version: 8, items: [summary(1)], nextCursor: nil, unchanged: nil)
        precondition(!results.apply(changed, after: "c31"))
        precondition(results.apply(changed, after: nil))
        precondition(!results.apply(first, after: nil))
        precondition(results.items == [summary(1)] && results.next == nil)
    }

    static func checkWireAndRetries() throws {
        var doc = PageDocument(title: "Read", html: "<main></main>", timeZone: "America/Vancouver")
        doc.bindingsJson = #"[{"id":"today","source":"daybook","date":"today"}]"#
        doc.actionsJson = #"[{"id":"file_task","tool":"create_task"}]"#
        let page = summary(1)
        let ask = PageChange(.ask, summary: page, document: doc, question: "Display all items in a table.")
        let request = try PageWire.encode(ask)
        let body = try JSONSerialization.jsonObject(with: request) as! [String: Any]
        let sent = body["document"] as! [String: Any]
        precondition(body["draft_revision"] as? Int == 5 && body["revision"] as? Int == 3)
        precondition(body["request_id"] as? String == ask.requestId)
        precondition(sent["bindings_json"] as? String == doc.bindingsJson)
        precondition(sent["actions_json"] as? String == doc.actionsJson)
        precondition(sent["time_zone"] as? String == doc.timeZone)
        let retry = PageChange(.ask, summary: page, document: doc, question: ask.question, retrying: ask)
        precondition(retry.requestId == ask.requestId)
        let save = PageChange(.save, summary: page, document: doc, retrying: ask)
        precondition(save.requestId != ask.requestId)
        doc.html += "!"
        let edit = PageChange(.save, summary: page, document: doc, retrying: save)
        precondition(save.requestId != edit.requestId)
        let description = "A page for favorite book tracking."
        let create = PageChange(.draft, summary: nil, document: doc, pendingPrompt: description)
        precondition(create.revision == 0 && create.draftRevision == 0)
        let kept = try JSONSerialization.jsonObject(with: PageWire.encode(create)) as! [String: Any]
        precondition(kept["pending_prompt"] as? String == description && kept["question"] == nil)
        let changed = PageChange(.draft, summary: nil, document: doc, pendingPrompt: "", retrying: create)
        precondition(changed.requestId != create.requestId)
        precondition(PageChange(.save, summary: page, document: doc, pendingPrompt: description).pendingPrompt == nil)
    }

    static func checkSnapshots() throws {
        let data = Data(#"""
        {"summary":{"id":"1","revision":3,"draft_revision":5,"version":9,"title":"Page","icon":"star","updated":"2026-12-11"},
         "document":{"title":"Page","icon":"star","html":"<main></main>","css":"","javascript":"","bindings_json":"[]",
                     "actions_json":"[]","frequency_minutes":0,"time_zone":"UTC"},
         "data_json":"{\"today\":{\"items\":[],\"has_more\":false}}","state_json":"{\"rating_value\":5}",
         "state_revision":2,"data_revision":7,"refreshing":true,"can_restore":true,"issues":["mail · stale"],
         "conversation":[{"role":"user","text":"Change the title"}]}
        """#.utf8)
        let update = try PageWire.decode(PageUpdate.self, from: data)
        guard let item = update.detail else { preconditionFailure() }
        precondition(item.pendingPrompt == nil)
        var kept = try JSONSerialization.jsonObject(with: data) as! [String: Any]
        kept["pending_prompt"] = "Continue here"
        let reopened = try PageWire.decode(PageDetail.self, from: JSONSerialization.data(withJSONObject: kept))
        precondition(reopened.pendingPrompt == "Continue here")
        precondition(item.summary.hasDraft && !item.summary.draftOnly && item.canRestore)
        precondition(item.dataJson.contains("has_more") && item.stateJson.contains("rating_value"))
        precondition(item.issues.count == 1 && item.conversation.count == 1)
        var newer = item
        newer.stateRevision += 1
        precondition(!item.canReplace(newer) && newer.canReplace(item))
        let unchanged = try PageWire.decode(PageUpdate.self, from: Data(#"{"unchanged":true,"version":9}"#.utf8))
        precondition(unchanged.detail == nil)
        let action = try PageWire.decode(PageAction.self, from: Data(#"""
        {"id":"a","tool_name":"send_email","server_name":"mail","arguments_json":"{\"to\":\"a@example.org\"}",
         "status":"pending"}
        """#.utf8))
        precondition(action.toolName == "send_email" && action.argumentsJson.contains("a@example.org"))
    }

    static func checkEditor() {
        var doc = PageDocument(timeZone: "UTC")
        precondition(!doc.canSave && !doc.readsData && !doc.requestsActions)
        doc.title = "My books"
        doc.javascript = "document.body.textContent = nex.state.title"
        precondition(doc.canSave)
        doc.actionsJson = #"[{"id":"bad-id","tool":"send_email"}]"#
        precondition(!doc.canSave && doc.validationIssue != nil)
        doc.actionsJson = #"[{"id":"send","tool":"send_email"}]"#
        doc.bindingsJson = #"[{"id":"mail","source":"gmail"}]"#
        precondition(doc.canSave && doc.readsData && doc.requestsActions)
        doc.bindingsJson = #"[{"id":"mail","source":"gmail"},{"id":"mail","source":"gmail"}]"#
        precondition(!doc.canSave)
        doc.bindingsJson = "[]"
        doc.html = String(repeating: "🌱", count: 32 * 1024)
        precondition(doc.canSave)
        doc.html += "x"
        precondition(!doc.canSave)
    }
}
