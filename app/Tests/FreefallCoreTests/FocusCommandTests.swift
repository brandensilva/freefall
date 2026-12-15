import Foundation
import Testing
@testable import FreefallCore

/// `focus "Name"`: the line instant "focus Safari" or "switch to Safari"
/// sends (src/freefall/instant.py). Distinct from `focus #N` (element).
@Suite struct FocusCommandTests {
    @Test func parses() throws {
        #expect(CommandParser.parse(#"focus "Safari""#)?.command == .focusApp(target: "Safari"))
        #expect(CommandParser.parse("focus  Safari")?.command == .focusApp(target: "Safari"))
        #expect(CommandParser.parse(#"focus """#)?.command == nil)
        #expect(CommandParser.parse("focus #1")?.command == .focusElement(n: 1))
        #expect(CommandParser.parse("focus 3")?.command == nil)  // a slip for the element form, not an app
        let c = Command.focusApp(target: "Safari")
        #expect(c.verb == "focus" && c.isMutating && !c.isGuideSafe && c.point == nil)
        var held = HeldState()
        #expect(try EventPlanner.plan(c, mapping: nil, held: &held).isEmpty)  // no input events
    }
}
