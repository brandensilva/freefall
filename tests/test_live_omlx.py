"""oMLX local realtime backend: Qwen3-Omni / LFM3-Omni on this Mac over
ws://127.0.0.1:8010/v1/realtime. No network: the WebSocket is a stub."""

import asyncio
import base64
import json
from unittest.mock import AsyncMock

import pytest

from freefall.config import Config
from freefall.live import TOOLS, live_is_local, make_backend, provider_is_local
from freefall.live.fake import FakeLiveBackend
from freefall.live.omlx import OmlxRealtimeBackend
from freefall.providers.base import ProviderError
from freefall.server.session import Session
from freefall.types import Frame
from test_live import FIXTURE, jpeg, silence, tone

CHUNK = 480  # 10 ms at 24 kHz


async def feed(backend, pcm):
    for i in range(0, len(pcm), CHUNK):
        await backend.send_audio(pcm[i : i + CHUNK], 24000)


def sent_messages(backend):
    return [json.loads(call.args[0]) for call in backend._ws.send.await_args_list]


def test_omlx_backend_url_and_session_update():
    b = OmlxRealtimeBackend("Qwen3-Omni-30B-A3B-Instruct-4bit", api_key="k", base_url="http://127.0.0.1:8010/v1")
    assert b.name == "omlx:Qwen3-Omni-30B-A3B-Instruct-4bit"
    assert b.url() == "ws://127.0.0.1:8010/v1/realtime?model=Qwen3-Omni-30B-A3B-Instruct-4bit"
    session = b.session_update("sys", TOOLS)["session"]
    assert session["instructions"] == "sys"
    assert session["turn_detection"] is None  # oMLX refuses server_vad: the client commits turns
    assert "audio" not in session
    assert {t["name"] for t in session["tools"]} == {"act", "find", "check", "say", "task", "draw"}
    assert b.prefers_crops is False and b.max_fps <= 1
    # A TLS URL still becomes wss.
    assert OmlxRealtimeBackend("m", api_key="k", base_url="https://box.lan:8010/v1").url().startswith("wss://box.lan")


def test_omlx_live_vendor_and_key(monkeypatch):
    monkeypatch.setenv("OMLX_API_KEY", "omlx-test-key")
    b = make_backend("omlx:Qwen3-Omni-30B-A3B-Instruct-4bit", Config(), silence_ms=250)
    assert b.name == "omlx:Qwen3-Omni-30B-A3B-Instruct-4bit"
    assert b.url().startswith("ws://127.0.0.1:8010/v1/realtime?model=")
    monkeypatch.delenv("OMLX_API_KEY", raising=False)
    with pytest.raises(ProviderError, match="omlx"):
        make_backend("omlx:Qwen3-Omni-30B-A3B-Instruct-4bit", Config())


def test_omlx_client_vad_commits_and_creates_the_reply():
    async def run():
        b = OmlxRealtimeBackend(api_key="k")
        b._ws = AsyncMock()
        await feed(b, tone(0.2))
        assert not any(m["type"] == "input_audio_buffer.commit" for m in sent_messages(b))
        await feed(b, silence(1.0))
        msgs = sent_messages(b)
        kinds = [m["type"] for m in msgs]
        assert "input_audio_buffer.commit" in kinds and "response.create" in kinds
        i = kinds.index("input_audio_buffer.commit")
        assert kinds[i + 1] == "response.create"
        assert kinds.count("input_audio_buffer.commit") == 1
        assert kinds.count("input_audio_buffer.append") >= len(tone(0.2)) // CHUNK
        assert b._active_reply is True
        events = []
        while not b._queue.empty():
            events.append(b._queue.get_nowait())
        assert [(e.kind, e.active) for e in events[:2]] == [("activity", True), ("activity", False)]

    asyncio.run(run())


def test_omlx_barge_in_cancels_and_truncates_the_reply():
    async def run():
        b = OmlxRealtimeBackend(api_key="k")
        b._ws = AsyncMock()
        b._active_reply = True
        b._reply_item = "item_reply"
        b._reply_audio_ms = 640.0
        await feed(b, tone(0.2))
        msgs = sent_messages(b)
        kinds = [m["type"] for m in msgs]
        assert "response.cancel" in kinds
        i = kinds.index("response.cancel")
        assert kinds[i + 1] == "conversation.item.truncate"
        tr = msgs[i + 1]
        assert tr["item_id"] == "item_reply" and tr["content_index"] == 0 and tr["audio_end_ms"] == 640
        assert b._active_reply is False
        # No commit while the user is still speaking.
        assert "input_audio_buffer.commit" not in kinds

    asyncio.run(run())


class StubWS:
    def __init__(self, events):
        self.q = asyncio.Queue()
        for e in events:
            self.q.put_nowait(json.dumps(e))
        self.sent = []

    async def recv(self):
        return await self.q.get()

    async def send(self, raw):
        self.sent.append(json.loads(raw))


def test_omlx_events_map_transcript_audio_tool_calls_and_done():
    async def run():
        b = OmlxRealtimeBackend(api_key="k")
        audio = b"\x01\x00" * 2400  # 100 ms at 24 kHz
        b._ws = StubWS(
            [
                {"type": "response.created", "response": {"status": "in_progress"}},
                {"type": "response.output_audio_transcript.delta", "item_id": "item_r", "delta": "Hi "},
                {"type": "response.output_audio.delta", "item_id": "item_r", "delta": base64.b64encode(audio).decode()},
                {
                    "type": "response.function_call_arguments.done",
                    "call_id": "c1",
                    "name": "act",
                    "arguments": '{"lines": ["press return"]}',
                },
                {"type": "response.done", "response": {"status": "completed"}},
                {"type": "response.done", "response": {"status": "cancelled"}},
            ]
        )
        gen = b.events()
        out = [await asyncio.wait_for(gen.__anext__(), 2) for _ in range(6)]
        await gen.aclose()
        assert [e.kind for e in out] == [
            "transcript_out",
            "audio_out",
            "tool_call",
            "turn_complete",
            "interrupted",
            "turn_complete",
        ]
        assert out[0].text == "Hi " and out[1].audio == audio
        assert out[2].call_id == "c1" and out[2].name == "act" and out[2].args == {"lines": ["press return"]}
        assert b._active_reply is False
        assert b._reply_item == "item_r" and b._reply_audio_ms == 100.0

    asyncio.run(run())


def test_omlx_frames_are_input_image_messages_only_and_text_is_skipped():
    async def run():
        b = OmlxRealtimeBackend(api_key="k")
        b._ws = AsyncMock()
        frame = Frame(jpeg(320, 200), 320, 200, 0)
        assert await b.send_frame(frame, "Screen update: note") is True
        (call,) = b._ws.send.await_args_list
        msg = json.loads(call.args[0])
        assert msg["type"] == "conversation.item.create"
        item = msg["item"]
        assert item["type"] == "message" and item["role"] == "user"
        assert [part["type"] for part in item["content"]] == ["input_image"]  # oMLX refuses text parts
        assert item["content"][0]["image_url"] == frame.data_url()
        await b.send_text("note")  # no-op: oMLX takes only images and function_call_output
        assert b._ws.send.await_count == 1

    asyncio.run(run())


def test_omlx_tool_result_creates_a_reply():
    async def run():
        b = OmlxRealtimeBackend(api_key="k")
        b._ws = AsyncMock()
        await b.send_tool_result("c1", "act", {"ok": True})
        msgs = sent_messages(b)
        assert msgs[0]["type"] == "conversation.item.create" and msgs[0]["item"]["type"] == "function_call_output"
        assert msgs[0]["item"]["call_id"] == "c1"
        assert msgs[1]["type"] == "response.create" and b._active_reply is True

    asyncio.run(run())


def local_live_session(cfg):
    s = Session(cfg)
    s.capabilities = {"ax.query"}
    s.ring.push(Frame(jpeg(), 1280, 831, s.clock.now()))
    seen = []

    async def ax_query():
        seen.append(1)
        return FIXTURE

    s.ax_query = ax_query
    return s


def test_local_live_needs_no_cloud_grounder_and_is_allowed_while_voice_stays_local(monkeypatch):
    def fake_backend(spec, cfg, **kw):
        return FakeLiveBackend("fixture", **kw)

    monkeypatch.setattr("freefall.live.make_backend", fake_backend)

    async def run():
        cfg = Config(
            provider="fake:scripted",
            decider="local",
            stt="whisper-local",
            live_provider="omlx:Qwen3-Omni-30B-A3B-Instruct-4bit",
            grounder="gemini-computer-use:gemini-3.5-flash-lite",
        )
        s = local_live_session(cfg)
        await s.live_start()
        assert s.live is not None
        assert s.live.resolver.grounder is None  # a local live session never calls the cloud grounder
        await s.live_stop()

    asyncio.run(run())


def test_cloud_live_is_still_refused_while_voice_stays_local():
    async def run():
        cfg = Config(
            provider="fake:scripted",
            decider="local",
            stt="whisper-local",
            live_provider="gemini-live:gemini-4-live",
        )
        s = local_live_session(cfg)
        with pytest.raises(ValueError, match="voice stays on this Mac"):
            await s.live_start()

    asyncio.run(run())


def test_local_spec_classification():
    cfg = Config()
    assert live_is_local("fake:fixture", cfg)
    assert live_is_local("omlx:Qwen3-Omni-30B-A3B-Instruct-4bit", cfg)
    assert not live_is_local("gemini-live:gemini-4-live", cfg)
    assert not live_is_local("openai-realtime:gpt-realtime-2.1", cfg)
    cfg.base_urls["omlx"] = "https://gpu-box.lan:8010/v1"
    assert not live_is_local("omlx:Qwen3-Omni-30B-A3B-Instruct-4bit", cfg)
    assert provider_is_local("fake:demo", cfg)
    assert provider_is_local("omlx:Qwen4-35B-A3B-oQ6e-mtp", Config())
    assert not provider_is_local("gemini-computer-use:gemini-3.5-flash-lite", Config())
    assert not provider_is_local("openrouter:google/gemini-3.1-flash-lite", Config())
