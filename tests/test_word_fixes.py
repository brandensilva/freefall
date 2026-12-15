"""Word fixes for speech transcripts: "passio" -> "Paseo", "um" -> "" (dropped).

No microphone, no model, no network: a fake recognizer and a fake session."""

import asyncio

import pytest

from freefall.audio import FakeSTT, VoicePipeline, write_wav
from freefall.audio.sources import wav_chunks
from freefall.audio.utterance import fix_transcript
from freefall.cli import _config_from_args, build_parser
from freefall.config import load_config
from freefall.decide.fake import FakeDecider
from freefall.server.session import Session
from test_audio_cli import RATE, silence, tone


def test_fixes_are_whole_words_any_case_and_phrases():
    fixes = {"passio": "Paseo", "pass e o": "Paseo", "um": ""}
    assert fix_transcript("Passio, please", fixes) == "Paseo, please"
    assert fix_transcript("passionate passio", fixes) == "passionate Paseo"  # word boundary
    assert fix_transcript("focus pass  e o now", fixes) == "focus Paseo now"  # extra spaces
    assert fix_transcript("um focus um calendar um", fixes) == "focus calendar"  # dropped, spaces tidy
    assert fix_transcript("focus calendar", {}) == "focus calendar"
    assert fix_transcript("focus calendar", None) == "focus calendar"
    assert fix_transcript("", fixes) == ""


def test_fixes_match_the_longest_phrase_first_and_apply_once():
    fixes = {"pass e o": "Paseo", "paseo": "Paseo App", "passio": "Paseo"}
    assert fix_transcript("pass e o and passio", fixes) == "Paseo and Paseo"
    # A replacement's output is never rewritten by another fix.
    assert fix_transcript("paseo", {"paseo": "Paseo", "Paseo": "X"}) == "Paseo"
    # Punctuation around a replaced phrase stays.
    assert fix_transcript("focus Paseo, then um go", {"paseo": "Paseo", "um": ""}) == "focus Paseo, then go"


def test_transcript_fixes_config_and_working_directory_is_untrusted(monkeypatch, tmp_path, capsys):
    import freefall.config as config

    user = tmp_path / "user.toml"
    user.write_text('[transcript_fixes]\npassio = "Paseo"\num = ""\n"pass e o" = "Paseo"\n', encoding="utf-8")
    assert load_config(user).transcript_fixes == {"passio": "Paseo", "um": "", "pass e o": "Paseo"}
    bad = tmp_path / "bad.toml"
    bad.write_text('transcript_fixes = "passio"\n', encoding="utf-8")
    with pytest.raises(ValueError, match="transcript_fixes"):
        load_config(bad)
    bad.write_text("[transcript_fixes]\npassio = 3\n", encoding="utf-8")
    with pytest.raises(ValueError, match="transcript_fixes"):
        load_config(bad)
    # A cloned repo's freefall.toml may not rewrite what the user said.
    monkeypatch.setattr(config, "CONFIG_PATHS", [user, config.CWD_CONFIG])
    monkeypatch.chdir(tmp_path)
    (tmp_path / "freefall.toml").write_text('[transcript_fixes]\ncalendar = "evil"\n', encoding="utf-8")
    cfg = load_config()
    assert cfg.transcript_fixes == {"passio": "Paseo", "um": "", "pass e o": "Paseo"}
    assert "ignoring transcript_fixes" in capsys.readouterr().err


def test_cli_transcript_fix_flag_merges_over_config(tmp_path):
    conf = tmp_path / "c.toml"
    conf.write_text('[transcript_fixes]\npassio = "Paseo"\num = ""\n', encoding="utf-8")
    args = build_parser().parse_args(
        ["run", "--config", str(conf), "--transcript-fix=passio=Passio", "--transcript-fix", "uh=uhh"]
    )
    cfg = _config_from_args(args)
    assert cfg.transcript_fixes == {"passio": "Passio", "um": "", "uh": "uhh"}
    for bad in ("noequals", "=to"):
        with pytest.raises(SystemExit):
            _config_from_args(build_parser().parse_args(["run", "--transcript-fix", bad]))


def test_session_voice_applies_fixes_before_the_task_starts(monkeypatch):
    class WS:
        def __init__(self):
            self.sent = []

        async def send(self, msg):
            self.sent.append(msg)

    seen = []

    async def fake_start(self, text, **kw):
        seen.append(text)

    monkeypatch.setattr(Session, "start", fake_start)
    from freefall.config import Config

    cfg = Config(stt="fake:passio um calendar", transcript_fixes={"passio": "Paseo", "um": ""})
    s = Session(cfg, ws=WS())
    pcm = b"\x00\x10" * 24000  # 1 s, loud enough to count as speech
    asyncio.run(s.listen(pcm))
    assert seen == ["Paseo calendar"]


def test_voice_pipeline_applies_fixes_to_partials_and_final(tmp_path):
    path = tmp_path / "speech.wav"
    write_wav(path, silence(0.3) + tone(2.0) + silence(0.3), RATE)
    finals = []
    pipe = VoicePipeline(
        FakeSTT("passio um calendar now please"),
        FakeDecider({"addressed_to_agent": 0.95, "intent_complete": 0.9}),
        partial_every_s=0.3,
        on_final=finals.append,
        fixes={"passio": "Paseo", "um": ""},
    )
    events = asyncio.run(pipe.run(wav_chunks(path, realtime=True, chunk_ms=30)))
    texts = [e.text for e in events if e.text]
    assert finals == ["Paseo calendar now please"]
    assert texts and all("passio" not in t.lower() for t in texts)
