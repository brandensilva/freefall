import Foundation

/// One model the oMLX server lists in GET /v1/models.
public struct OmlxModel: Equatable, Sendable {
    public var id: String
    /// "vlm", "llm", "audio_stt", ...
    public var type: String

    public init(id: String, type: String) {
        self.id = id
        self.type = type
    }
}

/// Reading the oMLX server's model list, so the app offers pickers instead
/// of model names typed by hand.
public enum OmlxCatalog {
    /// The models in a /v1/models body ({"data": [{"id": ..., "model_type": ...}]});
    /// nil when the body is not that shape.
    public static func parse(_ data: Data) -> [OmlxModel]? {
        guard let root = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
              let rows = root["data"] as? [[String: Any]] else { return nil }
        var out: [OmlxModel] = []
        for row in rows {
            guard let id = row["id"] as? String, !id.isEmpty else { continue }
            out.append(OmlxModel(id: id, type: (row["model_type"] as? String) ?? ""))
        }
        return out
    }

    /// Speech-to-text models (oMLX `model_type: audio_stt`).
    public static func speechModels(_ models: [OmlxModel]) -> [String] {
        models.filter { $0.type == "audio_stt" }.map(\.id)
    }

    /// Planner candidates: models that see images (oMLX `model_type: vlm`).
    public static func plannerModels(_ models: [OmlxModel]) -> [String] {
        models.filter { $0.type == "vlm" }.map(\.id)
    }
}
