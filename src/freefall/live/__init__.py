"""Live mode: one always-on realtime session (voice + screen) that acts
through Freefall line commands. See the Live mode section of the README."""

from __future__ import annotations

import importlib

import httpx

from ..config import _is_loopback, split_spec
from .agent import LIVE_PROMPT, TOOLS, LiveAgent
from .base import PRICES, LiveBackend, LiveEvent, Usage
from .resolve import Found, ProviderGrounder, Resolver, match_ax

__all__ = [
    "LIVE_PROMPT",
    "TOOLS",
    "LiveAgent",
    "LiveBackend",
    "LiveEvent",
    "Usage",
    "PRICES",
    "Found",
    "ProviderGrounder",
    "Resolver",
    "match_ax",
    "make_backend",
    "DEFAULT_LIVE",
    "live_is_local",
    "provider_is_local",
]

DEFAULT_LIVE = "gemini-live:gemini-4-live"
LIVE_VENDORS = {
    "gemini-live": "gemini",
    "gemini": "gemini",
    "openai-realtime": "openai",
    "realtime": "openai",
    "openai": "openai",
    "qwen": "qwen",
    "qwen-omni": "qwen",
    "dashscope": "qwen",
    "omlx": "omlx",
    "omlx-live": "omlx",
    "fake": "fake",
}


def live_is_local(spec: str | None, config) -> bool:
    """True when the Live model runs on this Mac: the scripted fake, or oMLX at
    a loopback base URL. Such a session may run while voice stays local."""
    vendor, _ = split_spec(spec or DEFAULT_LIVE)
    if vendor == "fake":
        return True
    if vendor not in {"omlx", "omlx-live"}:
        return False
    try:
        return _is_loopback(httpx.URL(config.base_url("omlx") or "").host)
    except Exception:
        return False


def provider_is_local(spec: str | None, config) -> bool:
    """True when a provider spec points at this Mac: the fake, or a local server
    vendor at a loopback base URL."""
    vendor, _ = split_spec(spec or "")
    if vendor == "fake":
        return True
    if vendor not in {"omlx", "ollama", "lmstudio", "vllm", "openai-compatible"}:
        return False
    try:
        return _is_loopback(httpx.URL(config.base_url(vendor) or "").host)
    except Exception:
        return False


def make_backend(spec: str | None, config, **kw) -> LiveBackend:
    vendor, model = split_spec(spec or DEFAULT_LIVE)
    mod = LIVE_VENDORS.get(vendor)
    if mod is None:
        raise ValueError(f"unknown live provider {vendor!r}; known: {', '.join(sorted(LIVE_VENDORS))}")
    module = importlib.import_module(f"{__name__}.{mod}")
    return module.create(model, config, **kw)
