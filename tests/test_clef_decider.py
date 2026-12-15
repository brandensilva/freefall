import json
from unittest import IsolatedAsyncioTestCase
from unittest.mock import patch

import httpx

from freefall.cli import _key_vendor, _vendor_has_key
from freefall.config import Config
from freefall.decide import get_decider
from freefall.decide.base import Question
from freefall.types import Frame

FRAME = Frame(b"abc", 2, 1, 0)
QUESTIONS = [
    Question("done", "predicate", "Open?"),
    Question("target", "choice", "Which?", ["a", "b"]),
    Question("risk", "score", "Risk?", levels=3),
]

ANSWERS = {
    "answers": {
        "done": {"type": "noul", "noul": 0.9},
        "target": {"type": "choice", "choice": "a", "confidence": 0.8, "probabilities": {"a": 0.8, "b": 0.2}},
        "risk": {
            "type": "score",
            "score": 1.5,
            "confidence": 0.7,
            "legend": {"0": "Level 0", "1": "Level 1", "2": "Level 2"},
            "probabilities": {"0": 0.1, "1": 0.3, "2": 0.6},
        },
    }
}


class ClefDeciderTests(IsolatedAsyncioTestCase):
    def test_spec_defaults(self):
        d = get_decider("clef:clef-flash", Config())
        self.assertEqual(d.name, "clef:clef-flash")
        self.assertEqual(d.model, "clef-flash")
        self.assertEqual(d.base_url, "http://127.0.0.1:8012/v1")
        self.assertEqual(get_decider("clef", Config()).model, "clef-2")
        self.assertEqual(Config().base_url("clef"), "http://127.0.0.1:8012/v1")

    def test_spec_needs_no_key(self):
        self.assertIsNone(_key_vendor("clef:clef-2"))
        self.assertTrue(_vendor_has_key(Config(), "clef:clef-2"))

    def test_base_url_override(self):
        cfg = Config()
        cfg.base_urls["clef"] = "http://127.0.0.1:9000/v1"
        self.assertEqual(get_decider("clef:clef-2", cfg).base_url, "http://127.0.0.1:9000/v1")

    async def test_empty_questions_make_no_request(self):
        with patch("httpx.AsyncClient") as client:
            self.assertEqual(await get_decider("clef", Config()).decide([]), [])
        client.assert_not_called()

    async def test_decide_posts_systemone_request(self):
        seen = {}
        trust = []
        real_client = httpx.AsyncClient

        def handle(request):
            seen["url"] = str(request.url)
            seen["auth"] = request.headers.get("authorization")
            seen["body"] = json.loads(request.content)
            return httpx.Response(200, json=ANSWERS)

        class Client(real_client):
            def __init__(self, *args, **kwargs):
                trust.append(kwargs.get("trust_env", True))
                kwargs["transport"] = httpx.MockTransport(handle)
                super().__init__(*args, **kwargs)

        with patch("httpx.AsyncClient", Client):
            result = await get_decider("clef:clef-2", Config()).decide(
                QUESTIONS, text="hi", state={"n": 1}, images=[FRAME]
            )

        self.assertEqual(seen["url"], "http://127.0.0.1:8012/v1/systemone")
        self.assertIsNone(seen["auth"])
        self.assertEqual(trust, [False])  # loopback: proxy settings from the env are ignored
        body = seen["body"]
        self.assertEqual(body["model"], "clef-2")
        self.assertEqual(body["state"], {"text": "hi", "context": {"n": 1}})
        self.assertEqual(body["questions"]["done"], {"type": "noul", "instructions": "Open?"})
        self.assertEqual(
            body["questions"]["target"],
            {"type": "choice", "instructions": "Which?", "criteria": {"a": "a", "b": "b"}},
        )
        self.assertEqual(body["questions"]["risk"]["type"], "score")
        self.assertEqual(len(body["questions"]["risk"]["criteria"]), 3)
        self.assertEqual(body["images"], ["data:image/jpeg;base64,YWJj"])

        self.assertEqual(result[0].probability, 0.9)
        self.assertEqual(result[1].choice, "a")
        self.assertEqual(result[1].probabilities, {"a": 0.8, "b": 0.2})
        self.assertEqual(result[1].confidence, 0.8)
        self.assertEqual(result[2].score, 1.5)
        self.assertEqual(result[0].backend, "clef:clef-2")

    async def test_decide_without_images_omits_the_field(self):
        seen = {}

        def handle(request):
            seen["body"] = json.loads(request.content)
            return httpx.Response(200, json={"answers": {"done": {"type": "noul", "noul": 0.7}}})

        client = httpx.AsyncClient(transport=httpx.MockTransport(handle))
        with patch("httpx.AsyncClient", return_value=client):
            result = await get_decider("clef:clef-2", Config()).decide(QUESTIONS[:1], text="hi")
        self.assertNotIn("images", seen["body"])
        self.assertEqual(result[0].probability, 0.7)
