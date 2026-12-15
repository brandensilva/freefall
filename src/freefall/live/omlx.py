"""oMLX local realtime backend (Qwen3-Omni, LFM3-Omni on this Mac).

oMLX serves the OpenAI Realtime event model at ws://127.0.0.1:8010/v1/realtime
for its voice models (qwen3_omni_moe, lfm3_omni, lfm3_audio), with three
differences from OpenAI handled here:

- no server turn detection: the client commits every turn with
  `input_audio_buffer.commit` + `response.create`. An EnergyVAD runs on the
  same 24 kHz audio: speech start cancels a reply in flight (barge-in), speech
  end commits the utterance and asks for the reply.
- only two conversation items can be added: user image messages
  (`input_image` data URLs) and `function_call_output`. Text notes are skipped.
- old images cannot be deleted (`conversation.item.delete` is unsupported),
  so frames are sent as separate image messages and stay in the context.

Everything else (streamed audio + transcript, function calls, the loopback key
in the Authorization header) is shared with OpenAIRealtimeBackend.
"""

from __future__ import annotations

import asyncio
import base64
import json
from typing import AsyncIterator, Sequence
from urllib.parse import urlencode

from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed

from ..audio.vad import EnergyVAD
from ..types import Frame, ToolSpec
from .base import LiveEvent, resample_pcm16
from .openai import OpenAIRealtimeBackend, usage_from

DEFAULT_MODEL = "Qwen3-Omni-30B-A3B-Instruct-4bit"
SAMPLE_RATE = 24_000


class OmlxRealtimeBackend(OpenAIRealtimeBackend):
    vendor = "omlx"
    max_fps = 0.5  # every image is a separate item billed on each reply
    audio_rate = SAMPLE_RATE
    prefers_crops = False

    def __init__(
        self, model: str = DEFAULT_MODEL, *, api_key: str | None, base_url: str = "http://127.0.0.1:8010/v1", **kw
    ):
        super().__init__(model, api_key=api_key, base_url=base_url, **kw)
        self.name = f"omlx:{model}"
        self._vad: EnergyVAD | None = None
        self._queue: asyncio.Queue[LiveEvent] = asyncio.Queue()
        self._active_reply = False
        self._reply_item = ""
        self._reply_audio_ms = 0.0

    def url(self) -> str:
        base = self.base_url
        if base.startswith("https://"):
            base = "wss://" + base[len("https://") :]
        elif base.startswith("http://"):
            base = "ws://" + base[len("http://") :]
        return base + "/realtime?" + urlencode({"model": self.model})

    def session_update(self, system: str, tools: Sequence[ToolSpec]) -> dict:
        # oMLX refuses turn_detection (server VAD): this backend commits turns itself.
        return {
            "type": "session.update",
            "session": {
                "type": "realtime",
                "instructions": system,
                "turn_detection": None,
                "tools": [
                    {"type": "function", "name": t.name, "description": t.description, "parameters": t.parameters}
                    for t in tools
                ],
                "tool_choice": "auto",
            },
        }

    async def connect(self, system: str, tools: Sequence[ToolSpec]) -> None:
        self._cm = connect(
            self.url(),
            additional_headers={"Authorization": f"Bearer {self._key}"},
            max_size=16 << 20,
        )
        self._ws = await self._cm.__aenter__()
        await self._send(self.session_update(system, tools))
        self._vad = None
        self._active_reply = False
        self._reply_item = ""
        self._reply_audio_ms = 0.0

    async def send_audio(self, pcm: bytes, rate: int) -> None:
        data = resample_pcm16(pcm, rate, SAMPLE_RATE)
        await self._send({"type": "input_audio_buffer.append", "audio": base64.b64encode(data).decode()})
        await self._turn_detect(data)

    async def _turn_detect(self, pcm: bytes) -> None:
        if self._vad is None:
            self._vad = EnergyVAD(rate=SAMPLE_RATE)
        for ev in self._vad.feed(pcm):
            if ev.kind == "start":
                self._queue.put_nowait(LiveEvent("activity", active=True))
                if self._active_reply:
                    await self._cancel_reply()
            elif ev.kind == "end":
                self._queue.put_nowait(LiveEvent("activity", active=False))
                if self._active_reply:
                    await self._cancel_reply()
                await self._send({"type": "input_audio_buffer.commit"})
                await self._start_reply()

    async def _cancel_reply(self) -> None:
        self._active_reply = False
        await self._send({"type": "response.cancel"})
        if self._reply_item and self._reply_audio_ms > 0:
            await self._send(
                {
                    "type": "conversation.item.truncate",
                    "item_id": self._reply_item,
                    "content_index": 0,
                    "audio_end_ms": int(self._reply_audio_ms),
                }
            )

    async def _start_reply(self) -> None:
        self._active_reply = True
        self._reply_item = ""
        self._reply_audio_ms = 0.0
        await self._send({"type": "response.create"})

    async def send_frame(self, frame: Frame, note: str = "") -> bool:
        # oMLX takes a user message made only of input_image parts: no text note.
        self._seq += 1
        await self._send(
            {
                "type": "conversation.item.create",
                "item": {
                    "id": f"img_{self._seq:06d}",
                    "type": "message",
                    "role": "user",
                    "content": [self.image_content(frame)],
                },
            }
        )
        self.frames_sent += 1
        return True

    async def send_text(self, text: str) -> None:
        """oMLX accepts only image messages and function_call_output; text notes are skipped."""
        return None

    async def send_tool_result(self, call_id: str, name: str, result: dict) -> None:
        await super().send_tool_result(call_id, name, result)
        self._active_reply = True
        self._reply_item = ""
        self._reply_audio_ms = 0.0

    async def _next_ws_event(self) -> dict | None:
        try:
            return json.loads(await self._ws.recv())
        except ConnectionClosed as exc:
            await self._queue.put(LiveEvent("error", text=f"closed ({exc.code})"))
            return None

    def _translate(self, ev: dict) -> list[LiveEvent]:
        kind = ev.get("type", "")
        out: list[LiveEvent] = []
        if kind == "response.created":
            self._active_reply = True
        elif kind in ("response.output_text.delta", "response.output_audio_transcript.delta"):
            if ev.get("item_id"):
                self._reply_item = ev["item_id"]
            out.append(LiveEvent("transcript_out", text=ev.get("delta", "")))
        elif kind == "response.output_audio.delta":
            if ev.get("item_id"):
                self._reply_item = ev["item_id"]
            audio = base64.b64decode(ev.get("delta", ""))
            self._reply_audio_ms += len(audio) / 2 / 24.0  # PCM16 24 kHz mono: bytes / 2 / 24 = ms
            out.append(LiveEvent("audio_out", audio=audio))
        elif kind == "response.function_call_arguments.done":
            try:
                args = json.loads(ev.get("arguments") or "{}")
            except ValueError:
                args = {"_raw": ev.get("arguments")}
            out.append(LiveEvent("tool_call", call_id=ev.get("call_id", ""), name=ev.get("name", ""), args=args))
        elif kind == "response.done":
            self._active_reply = False
            resp = ev.get("response") or {}
            if resp.get("status") == "cancelled":
                out.append(LiveEvent("interrupted"))
            if resp.get("usage"):
                out.append(LiveEvent("usage", usage=usage_from(resp["usage"])))
            out.append(LiveEvent("turn_complete"))
        elif kind == "error":
            err = ev.get("error") or {}
            out.append(LiveEvent("error", text=str(err.get("code") or err.get("message") or "error")))
        return out

    async def events(self) -> AsyncIterator[LiveEvent]:
        recv_task: asyncio.Task | None = asyncio.create_task(self._next_ws_event())
        queue_task: asyncio.Task | None = asyncio.create_task(self._queue.get())
        try:
            while True:
                done, _ = await asyncio.wait({recv_task, queue_task}, return_when=asyncio.FIRST_COMPLETED)
                if queue_task in done:
                    yield queue_task.result()
                    queue_task = asyncio.create_task(self._queue.get())
                if recv_task in done:
                    ev = recv_task.result()
                    if ev is None:
                        yield LiveEvent("closed")
                        return
                    for out in self._translate(ev):
                        yield out
                    recv_task = asyncio.create_task(self._next_ws_event())
        finally:
            for task in (recv_task, queue_task):
                if task is not None:
                    task.cancel()


def create(model: str, config, **kw) -> OmlxRealtimeBackend:
    key = config.api_key("omlx")
    if not key:
        from ..providers.base import ProviderError

        raise ProviderError("no omlx API key (OMLX_API_KEY)")
    return OmlxRealtimeBackend(
        model or DEFAULT_MODEL,
        api_key=key,
        base_url=config.base_url("omlx") or "http://127.0.0.1:8010/v1",
        **kw,
    )
