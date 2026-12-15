"""App names on this Mac, for the instant `focus <app>` / `switch to <app>`.

The name the user said is resolved in two steps: an exact (case-insensitive)
match against the app folders needs no model; anything else is one typed
`choice` question to the decider (the fast decision model) over a short list
of near names. The decider only answers when it is confident enough; otherwise
`resolve_focus` returns None and the caller lets the planner try.
"""

from __future__ import annotations

import asyncio
import difflib
import os

from .decide.base import Question

# The same folders the client's OpenTarget looks in (OpenTarget.swift).
APP_DIRS = (
    "/Applications",
    "/Applications/Utilities",
    "/System/Applications",
    "/System/Applications/Utilities",
    "~/Applications",
)
SHORTLIST = 8  # candidate names one choice question carries
MIN_RATIO = 0.3  # difflib cutoff for a near name
FOCUS_CONFIDENCE = 0.7  # the decider's choice confidence must reach this
ASK_TIMEOUT_S = 3.0


def app_names(dirs=None) -> list[str]:
    """App names (.app removed) in the usual application folders, sorted.

    Case-insensitive duplicates keep the first folder's spelling; hidden
    entries (".Something.app") are skipped.
    """
    seen: dict[str, str] = {}
    for directory in APP_DIRS if dirs is None else dirs:
        try:
            entries = os.listdir(os.path.expanduser(directory))
        except OSError:
            continue
        for entry in entries:
            if entry.startswith(".") or not entry.lower().endswith(".app"):
                continue
            name = entry[:-4]
            seen.setdefault(name.casefold(), name)
    return sorted(seen.values(), key=str.casefold)


def exact_app(name: str, names) -> str | None:
    """The app called just that (case-insensitive; ".app" accepted) or None."""
    low = name.strip().casefold()
    if low.endswith(".app"):
        low = low[:-4]
    for n in names:
        if n.casefold() == low:
            return n
    return None


def shortlist(name: str, names, limit: int = SHORTLIST) -> list[str]:
    """Near names for a misheard or partial app name, best first."""
    low = name.strip().casefold()
    if not low:
        return []
    by_low = {n.casefold(): n for n in names}
    picks = [by_low[m] for m in difflib.get_close_matches(low, list(by_low), n=limit, cutoff=MIN_RATIO)]
    for key, original in by_low.items():  # a name that contains what was said, or vice versa
        if len(picks) >= limit:
            break
        if original not in picks and len(key) >= 3 and (low in key or key in low):
            picks.append(original)
    return picks[:limit]


async def resolve_focus(name: str, decider, names=None, *, threshold: float = FOCUS_CONFIDENCE) -> str | None:
    """The app `name` means: an exact match at once, else one decider choice.

    None when nothing is near, the decider is missing or fails, or its choice
    is below `threshold` and the planner should try instead.
    """
    names = app_names() if names is None else list(names)
    hit = exact_app(name, names)
    if hit:
        return hit
    if decider is None:
        return None
    candidates = shortlist(name, names)
    if not candidates:
        return None
    question = Question(
        "app",
        "choice",
        f"The user asked to bring an app to the front and said {name!r}. Which app did they mean?",
        candidates,
    )
    evidence = f"User asked to focus the app {name!r}."
    try:
        answers = await asyncio.wait_for(decider.decide([question], text=evidence), ASK_TIMEOUT_S)
    except Exception:
        return None
    answer = answers[0] if answers else None
    if answer is None or answer.choice not in candidates:
        return None
    confidence = answer.confidence
    if confidence is None and answer.probabilities:
        confidence = answer.probabilities.get(answer.choice)
    if confidence is not None and confidence >= threshold:
        return answer.choice
    return None
