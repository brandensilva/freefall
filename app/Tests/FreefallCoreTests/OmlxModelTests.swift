import Foundation
import Testing
@testable import FreefallCore

/// The oMLX server's /v1/models answer, split into the speech models
/// (Settings > Voice) and the vision planners (Settings > Models).
@Suite struct OmlxModelTests {
    @Test func parsesTheModelsEndpointAndSplitsSpeechFromPlanner() {
        let body = Data(
            """
            {"object":"list","data":[
              {"id":"Qwen4-35B-A3B-oQ6e-mtp","object":"model","owned_by":"omlx","model_type":"vlm"},
              {"id":"parakeet-tdt-0.6b-v3","object":"model","owned_by":"omlx","model_type":"audio_stt"},
              {"id":"mlx-community--parakeet-tdt-0.6b-v3","object":"model","owned_by":"omlx","model_type":"audio_stt"},
              {"id":"Qwen4-35B-A3B-Dflash2","object":"model","owned_by":"omlx","model_type":"llm"}
            ]}
            """.utf8
        )
        let models = OmlxCatalog.parse(body) ?? []
        #expect(models.count == 4)
        #expect(OmlxCatalog.speechModels(models) == ["parakeet-tdt-0.6b-v3", "mlx-community--parakeet-tdt-0.6b-v3"])
        #expect(OmlxCatalog.plannerModels(models) == ["Qwen4-35B-A3B-oQ6e-mtp"])
        #expect(OmlxCatalog.parse(Data("not json".utf8)) == nil)
        #expect(OmlxCatalog.parse(Data(#"{"data": []}"#.utf8)) == [])
        #expect(OmlxCatalog.parse(Data(#"{"object": "list"}"#.utf8)) == nil)
    }
}
