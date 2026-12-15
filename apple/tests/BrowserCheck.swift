import Foundation

@main
enum BrowserCheck {
    static func activity(_ fields: String) throws -> StudioActivity {
        let packet = """
            {"cursor":"turn-7","kind":"browser","id":"turn","frame":"AQID",\(fields)}
            """
        let decoder = JSONDecoder()
        decoder.keyDecodingStrategy = .convertFromSnakeCase
        return try decoder.decode(StudioActivity.self, from: Data(packet.utf8))
    }

    static func main() throws {
        let watching = try activity(#""controlled":false,"mine":false,"interactive":true,"phase":"reading""#)
        precondition(watching.phase == "reading" && watching.frame == Data([1, 2, 3]))
        precondition(watching.command(.take)?.id == "turn" && watching.command(.stop) != nil)
        precondition(watching.command(.tap(CGPoint(x: 1.1, y: 0.1))) == nil)
        precondition(watching.command(.scroll(-3))?.delta == -2)
        precondition(watching.command(.resume) == nil && watching.command(.renew) == nil)
        precondition(watching.command(.type("query")) == nil && watching.command(.enter) == nil)

        let owner = try activity(#""controlled":true,"mine":true,"interactive":true,"input_error":"Try another field""#)
        precondition(owner.renewsControl && owner.inputError == "Try another field")
        precondition(owner.command(.renew)?.action == "renew" && owner.command(.resume)?.action == "resume")
        precondition(owner.command(.enter)?.action == "enter" && owner.command(.take) == nil)
        let query = String(repeating: "ü", count: 200)
        let packet = try JSONEncoder().encode(owner.command(.type(query)))
        let decoded = try JSONDecoder().decode([String: String].self, from: packet)
        precondition(decoded == ["id": "turn", "action": "type", "text": query])
        for rejected in ["", "  ", "first\nsecond", query + "X"] {
            precondition(owner.command(.type(rejected)) == nil)
        }

        let legacy = try activity(#""mine":true,"controlled":true"#)
        precondition(legacy.command(.back) != nil && legacy.command(.resume) != nil)
        precondition(!legacy.renewsControl && legacy.command(.type("query")) == nil && legacy.command(.stop) == nil)
        for state in [#""controlled":true,"mine":false"#, #""finished":true,"mine":true"#] {
            let blocked = try activity(state + #","interactive":true"#)
            for action in [BrowserAction.take, .tap(CGPoint(x: 0, y: 0)), .enter, .renew, .resume, .type("test"), .stop] {
                precondition(blocked.command(action) == nil)
            }
        }
        print("Live browser checks passed.")
    }
}
