"""Clef decision-model adapter (Cloudflare Clef, Clef-Flash, clef-2).

Clef models answer a schema of typed questions (noul, choice, score) in one
forward pass and generate no text, so they serve as a decider, never as the
planner. The wire format is the SystemOne API: POST /v1/systemone with
`model`, `state`, `questions` and optional `images` as data URLs.

Talks to `FREEFALL_CLEF_BASE_URL` / `[base_urls] clef` (default: a Clef server
on this Mac, http://127.0.0.1:8012/v1). No API key is sent. Loopback URLs
ignore proxy settings from the environment so a local model needs no NO_PROXY.
"""

from __future__ import annotations

from time import perf_counter

import httpx

from ..config import _is_loopback
from .structured import answers, levels, validate

DEFAULT_BASE_URL = "http://127.0.0.1:8012/v1"
DEFAULT_MODEL = "clef-2"


class ClefDecider:
    def __init__(self, model=DEFAULT_MODEL, *, base_url=DEFAULT_BASE_URL):
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.name = f"clef:{model}"

    async def decide(self, questions, *, text="", images=(), state=None):
        if not questions:
            return []
        validate(questions)
        start = perf_counter()
        items = {}
        for q in questions:
            item = {"instructions": q.instructions, "type": q.kind}
            if q.kind == "predicate":
                item["type"] = "noul"
            elif q.kind == "choice":
                item["criteria"] = {option: option for option in q.options}
            else:
                item["criteria"] = levels(q)
            items[q.name] = item
        body = {
            "model": self.model,
            "state": {"text": text, "context": state or {}},
            "questions": items,
        }
        if images:
            body["images"] = [frame.data_url() for frame in images]
        trust_env = not _is_loopback(httpx.URL(self.base_url).host)
        async with httpx.AsyncClient(timeout=30, trust_env=trust_env) as client:
            response = await client.post(f"{self.base_url}/systemone", json=body)
            response.raise_for_status()
            rows = []
            for name, row in response.json()["answers"].items():
                if row["type"] == "noul":
                    row = {"type": "predicate", "probability": row["noul"]}
                rows.append(dict(row, name=name))
            return answers(questions, rows, self.name, start)


def create(model, config):
    return ClefDecider(model or DEFAULT_MODEL, base_url=config.base_url("clef") or DEFAULT_BASE_URL)
