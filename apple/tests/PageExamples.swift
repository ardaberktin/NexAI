import Foundation

/// Client-only synthetic examples. Each assertion reads the DOM through the public
/// state API, so the exercises use the same initialization and limits as a saved Page.
@MainActor
enum PageExamples {
    static func run() async throws {
        try await daybook()
        try await bookshelf()
        try await email()
        try await research()
    }

    static func daybook() async throws {
        let fixture = Fixture(script: #"""
        const list = document.querySelector("ol");
        let total = 0;
        for (const entry of nex.data.day.items) {
          const row = document.createElement("li");
          row.textContent = entry.preview;
          list.append(row);
          total += entry.count;
        }
        document.querySelector("output").textContent = total;
        nex.saveState([list.firstChild.textContent, list.lastChild.textContent,
                       document.querySelector("output").textContent]);
        """#, html: "<ol></ol><output></output>", data: #"""
        {"day":{"items":[{"started":1,"preview":"Walk","count":3},{"started":2,"preview":"Read","count":4}],
                "complete":true,"total":2}}
        """#)
        defer { fixture.session.close() }
        try await fixture.wait { fixture.states == [#"["Walk","Read","7"]"#] }
    }

    static func bookshelf() async throws {
        let html = #"<input><button>Rate</button><output></output>"#
        let script = #"""
        const result = document.querySelector("output");
        if (nex.state.book) {
          result.textContent = nex.state.book.title + ": " + nex.state.book.rating;
          nex.saveState({rendered: result.textContent});
        } else {
          const field = document.querySelector("input");
          const button = document.querySelector("button");
          button.onclick = () => nex.saveState({book:{title: field.value, rating: 4}});
          field.value = "A Tale";
          button.click();
        }
        """#
        let original = Fixture(script: script, html: html, data: "{}", state: "{}")
        defer { original.session.close() }
        try await original.wait { original.states.count == 1 }
        original.session.close()
        let reopened = Fixture(script: script, html: html, data: "{}", state: original.states[0])
        defer { reopened.session.close() }
        try await reopened.wait { reopened.states == [#"{"rendered":"A Tale: 4"}"#] }
    }

    static func email() async throws {
        let fixture = Fixture(script: #"""
        const selected = document.querySelector("article");
        for (const mail of nex.data.important.items) {
          const button = document.createElement("button");
          button.textContent = mail.subject;
          button.onclick = () => { selected.textContent = mail.sender + ": " + mail.body; };
          document.body.append(button);
        }
        const first = document.querySelector("button");
        first.click();
        nex.saveState([first.textContent, selected.textContent, selected.childElementCount]);
        """#, html: "<article></article>", data: #"""
        {"important":{"status":"ok","items":[{"subject":"Travel","sender":"Alex","body":"<b>Tomorrow</b>"}]}}
        """#)
        defer { fixture.session.close() }
        try await fixture.wait { fixture.states == [#"["Travel","Alex: <b>Tomorrow</b>",0]"#] }
        precondition(fixture.actions == 0)
    }

    static func research() async throws {
        let fixture = Fixture(script: #"""
        const dataset = nex.data.research;
        document.querySelector("aside").textContent = dataset.status;
        const citations = dataset.items.map(item => {
          const cite = document.createElement("cite");
          cite.textContent = "[" + item.number + "] " + item.title + " " + item.url;
          document.querySelector("footer").append(cite);
          return cite.textContent;
        });
        nex.saveState([document.querySelector("aside").textContent, ...citations]);
        """#, html: "<aside></aside><footer></footer>", data: #"""
        {"research":{"status":"stale","items":[{"number":1,"title":"Biodiversity","url":"https://example.invalid/a"}]}}
        """#)
        defer { fixture.session.close() }
        try await fixture.wait { fixture.states == [#"["stale","[1] Biodiversity https://example.invalid/a"]"#] }
    }
}
