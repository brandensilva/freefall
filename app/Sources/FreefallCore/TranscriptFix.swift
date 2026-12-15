import Foundation

/// One word fix for speech transcripts: "passio" -> "Paseo". An empty `to`
/// drops the word (a filler such as "um"). Settings > Voice edits these and
/// they reach the brain as `--transcript-fix=FROM=TO` arguments.
public struct TranscriptFix: Codable, Equatable, Identifiable, Sendable {
    public var id: UUID
    public var from: String
    public var to: String

    public init(id: UUID = UUID(), from: String = "", to: String = "") {
        self.id = id
        self.from = from
        self.to = to
    }
}

extension BrainLaunch {
    /// `--transcript-fix=FROM=TO` arguments for the brain. The brain refuses a
    /// FROM over 120 chars, a TO over 200, or a newline — and a refused flag
    /// would stop it starting — so such rows are skipped here.
    public static func transcriptFixArguments(_ fixes: [TranscriptFix]) -> [String] {
        var out: [String] = []
        for fix in fixes {
            let from = fix.from.trimmingCharacters(in: .whitespacesAndNewlines)
            let to = fix.to.trimmingCharacters(in: .whitespacesAndNewlines)
            guard !from.isEmpty, from.count <= 120, to.count <= 200,
                  !from.contains("\n"), !to.contains("\n") else { continue }
            out.append("--transcript-fix=\(from)=\(to)")
        }
        return out
    }

    /// Persisted in UserDefaults as JSON.
    public static func encodeTranscriptFixes(_ fixes: [TranscriptFix]) -> Data {
        (try? JSONEncoder().encode(fixes)) ?? Data()
    }

    public static func decodeTranscriptFixes(_ data: Data?) -> [TranscriptFix] {
        guard let data, let fixes = try? JSONDecoder().decode([TranscriptFix].self, from: data) else { return [] }
        return fixes
    }
}
