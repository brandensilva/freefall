import asyncio

import httpx

from freefall.cli import _local_servers
from freefall.config import Config
from freefall.providers import get_provider
from freefall.providers.base import Message


def test_omlx_defaults_to_the_local_server_with_thinking_off():
    p = get_provider("omlx:Qwen4-35B-A3B-oQ6e-mtp", Config())
    assert p.name == "omlx:Qwen4-35B-A3B-oQ6e-mtp"
    assert p.base_url == "http://127.0.0.1:8010/v1"
    assert p.think_off is True
    body = p.payload([Message("user", "hi")], [], 600)
    assert body["model"] == "Qwen4-35B-A3B-oQ6e-mtp"
    assert body["reasoning_effort"] == "none"


def test_omlx_reads_its_key_from_omlx_api_key(monkeypatch):
    assert Config().key_envs["omlx"] == ["OMLX_API_KEY"]
    monkeypatch.setenv("OMLX_API_KEY", "omlx-test")
    p = get_provider("omlx:Qwen4-35B-A3B-oQ6e-mtp", Config())
    assert p.headers()["authorization"] == "Bearer omlx-test"


def test_omlx_base_url_can_be_overridden():
    cfg = Config()
    cfg.base_urls["omlx"] = "http://127.0.0.1:9999/v1"
    assert get_provider("omlx:m", cfg).base_url == "http://127.0.0.1:9999/v1"


def test_doctor_probes_omlx_with_its_key(monkeypatch):
    monkeypatch.setenv("OMLX_API_KEY", "omlx-test")
    seen = {}

    def handler(request):
        if request.url.port == 8010:
            seen["auth"] = request.headers.get("authorization")
            return httpx.Response(200, json={"object": "list", "data": [{"id": "Qwen4-35B-A3B-oQ6e-mtp"}]})
        return httpx.Response(503, text="Service Unavailable")

    status = dict(asyncio.run(_local_servers(Config(), transport=httpx.MockTransport(handler))))
    assert status["omlx"] == "reachable at http://127.0.0.1:8010/v1 (1 models)"
    assert seen["auth"] == "Bearer omlx-test"
