import Foundation
import Testing
@testable import FreefallCore

/// Word fixes from Settings > Voice: passed to the brain as repeated
/// `--transcript-fix=FROM=TO` arguments (TO may be empty: drop the word).
@Suite struct TranscriptFixTests {
    @Test func argumentsSkipEmptyRowsAndKeepAnEmptyReplacement() {
        let fixes = [
            TranscriptFix(from: "passio", to: "Paseo"),
            TranscriptFix(from: "   ", to: "ignored"),
            TranscriptFix(from: "um", to: ""),
            TranscriptFix(from: "pass e o", to: "Paseo"),
        ]
        #expect(BrainLaunch.transcriptFixArguments(fixes) == [
            "--transcript-fix=passio=Paseo",
            "--transcript-fix=um=",
            "--transcript-fix=pass e o=Paseo",
        ])
        #expect(BrainLaunch.transcriptFixArguments([]) == [])
    }

    @Test func argumentsTrimAndSkipWhatTheBrainWouldRefuse() {
        let long = String(repeating: "x", count: 121)
        let fixes = [
            TranscriptFix(from: "  passio  ", to: "  Paseo "),
            TranscriptFix(from: long, to: "y"),
            TranscriptFix(from: "two\nlines", to: "z"),
            TranscriptFix(from: "fine", to: String(repeating: "y", count: 201)),
        ]
        #expect(BrainLaunch.transcriptFixArguments(fixes) == ["--transcript-fix=passio=Paseo"])
    }

    @Test func fixesRoundTripThroughDefaultsData() {
        let fixes = [TranscriptFix(from: "passio", to: "Paseo"), TranscriptFix(from: "um", to: "")]
        #expect(BrainLaunch.decodeTranscriptFixes(BrainLaunch.encodeTranscriptFixes(fixes)) == fixes)
        #expect(BrainLaunch.decodeTranscriptFixes(nil) == [])
        #expect(BrainLaunch.decodeTranscriptFixes(Data("junk".utf8)) == [])
    }
}
