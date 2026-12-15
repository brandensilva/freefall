import asyncio

from freefall.apps import app_names, exact_app, resolve_focus, shortlist
from freefall.decide.base import Answer


class Pick:
    """A decider that answers one choice question and records it."""

    name = "clef:fake"

    def __init__(self, choice="Paseo", confidence=0.93, error=None):
        self.choice, self.confidence, self.error = choice, confidence, error
        self.calls = []

    async def decide(self, questions, *, text="", images=(), state=None):
        self.calls.append((questions, text))
        if self.error:
            raise self.error
        return [Answer(questions[0].name, "choice", choice=self.choice, confidence=self.confidence, backend=self.name)]


def test_app_names_scans_app_folders(tmp_path):
    (tmp_path / "Safari.app").mkdir()
    (tmp_path / "Some File.txt").write_text("x")
    (tmp_path / ".Hidden.app").mkdir()
    (tmp_path / "Calendar.app").mkdir()
    other = tmp_path / "other"
    other.mkdir()
    (other / "paseo.app").mkdir()
    assert app_names(dirs=[str(tmp_path), str(tmp_path / "missing"), str(other)]) == [
        "Calendar",
        "paseo",
        "Safari",
    ]


def test_exact_match_is_case_insensitive_and_accepts_the_app_suffix():
    names = ["Calendar", "Paseo"]
    assert exact_app("calendar", names) == "Calendar"
    assert exact_app("PASEO.APP", names) == "Paseo"
    assert exact_app("passio", names) is None


def test_shortlist_finds_near_names():
    names = ["Calendar", "Paseo", "Passwords", "1Password", "Miro", "Terminal"]
    picks = shortlist("passio", names)
    assert "Paseo" in picks and "Passwords" in picks and "Terminal" not in picks
    assert shortlist("zzzzz", names) == []


def test_resolve_focus_exact_needs_no_model():
    d = Pick()
    assert asyncio.run(resolve_focus("calendar", d, names=["Calendar", "Paseo"])) == "Calendar"
    assert d.calls == []


def test_resolve_focus_asks_the_decider_when_the_name_is_off():
    d = Pick(choice="Paseo", confidence=0.93)
    out = asyncio.run(resolve_focus("passio", d, names=["Calendar", "Paseo", "Passwords"]))
    assert out == "Paseo"
    (questions, text) = d.calls[0]
    assert questions[0].kind == "choice" and "Paseo" in questions[0].options
    assert "passio" in questions[0].instructions and "passio" in text


def test_resolve_focus_refuses_a_low_confidence_pick():
    d = Pick(choice="1Password", confidence=0.5)
    assert asyncio.run(resolve_focus("passio", d, names=["Paseo", "1Password", "Passwords"])) is None


def test_resolve_focus_falls_through_when_the_decider_fails_or_has_no_candidates():
    d = Pick(error=RuntimeError("down"))
    assert asyncio.run(resolve_focus("passio", d, names=["Paseo"])) is None
    d = Pick()
    assert asyncio.run(resolve_focus("zzzzz", d, names=["Paseo"])) is None
    assert d.calls == []
    assert asyncio.run(resolve_focus("passio", None, names=["Paseo"])) is None
