"""Pinned GGML vocabulary counting and prompt packing without audio or downloads."""

import itertools
import struct

import pytest

from pytrain_mcp.ai import AIError
from pytrain_mcp.local_voice import LocalVoiceConfig, LocalWhisperTranscriber, roster_hint
from pytrain_mcp.whisper_prompt import WhisperPromptTokenizer


def model_file(tmp_path, extra=()):
    path = tmp_path / "model.bin"
    tokens = [bytes([i]) for i in range(256)] + list(extra)
    with path.open("wb") as stream:
        stream.write(struct.pack("<12i", 0x67676D6C, len(tokens), 1, 1, 1, 1, 448, 1, 1, 1, 1, 1))
        stream.write(struct.pack("<2ifI", 1, 1, 0.0, len(tokens)))
        for token in tokens:
            stream.write(struct.pack("<I", len(token)))
            stream.write(token)
        stream.write(b"tensor weights are not read")
    return path


def test_count_matches_native_greedy_word_boundaries(tmp_path):
    tokenizer = WhisperPromptTokenizer(
        model_file(tmp_path, [b" railway", b"rail", b"way", b"12", b"34", b"GP", b"'s"])
    )
    assert tokenizer.budget == 223
    assert tokenizer.count("railway railway") == 3
    assert tokenizer.count("GP1234") == 3
    assert tokenizer.count("engine's") == 7
    assert tokenizer.count("é雪") == 5  # Native splits/tokenizes UTF-8 bytes.
    assert tokenizer.count("0 9 9999") == 8
    assert tokenizer.count("\n ") == 2


def test_packing_includes_over_64_words_when_they_fit(tmp_path):
    words = [
        "".join(chars) for chars in itertools.islice(itertools.product("abcdef", repeat=3), 128)
    ]
    tokenizer = WhisperPromptTokenizer(model_file(tmp_path, [b" " + w.encode() for w in words]))
    base = "Railway: smoke horn switch."
    hint = roster_hint(base, words, tokenizer=tokenizer)
    assert hint.startswith(base)
    assert all(word in hint.split() for word in words)
    assert tokenizer.count(hint) <= tokenizer.budget


def test_packing_skips_expensive_words_and_preserves_base(tmp_path):
    tokenizer = WhisperPromptTokenizer(model_file(tmp_path, [b" short", b" z"]))
    base = "Railway. " + "x" * 190
    hint = roster_hint(base, ["a" * 300, "short", "z", "雪" * 100], tokenizer=tokenizer)
    assert hint.startswith(base)
    assert "short" in hint.split() and "z" in hint.split()
    assert "a" * 300 not in hint
    assert tokenizer.count(hint) <= 223
    assert len(hint.encode()) <= 2048


def test_base_vocabulary_is_never_silently_truncated(tmp_path):
    tokenizer = WhisperPromptTokenizer(model_file(tmp_path))
    with pytest.raises(AIError, match="Base railway vocabulary"):
        roster_hint("x" * 224, ["amtrak"], tokenizer=tokenizer)


@pytest.mark.parametrize("contents", [b"", b"x" * 48, struct.pack("<12i", *([0] * 12))])
def test_invalid_model_vocabulary_is_rejected(tmp_path, contents):
    path = tmp_path / "bad.bin"
    path.write_bytes(contents)
    with pytest.raises(ValueError):
        WhisperPromptTokenizer(path)


def test_worker_uses_token_budget_and_reuses_unchanged_packing(tmp_path, monkeypatch):
    words = {"amtrak", "switcher"}
    tokenizer = WhisperPromptTokenizer(model_file(tmp_path))
    worker = LocalWhisperTranscriber(
        LocalVoiceConfig(tmp_path, tmp_path, tmp_path), words_provider=lambda: words
    )
    worker._prompt_tokenizer = tokenizer
    worker._base_hint = "x" * 200
    first = worker._hint()
    assert tokenizer.count(first) <= 223
    assert "switcher" not in first  # No room after the base and roster prefix.
    monkeypatch.setattr(tokenizer, "count", lambda _: pytest.fail("Unchanged hint repacked"))
    assert worker._hint() == first


def test_worker_validates_base_even_when_roster_hints_are_disabled(tmp_path):
    worker = LocalWhisperTranscriber(
        LocalVoiceConfig(tmp_path, tmp_path, tmp_path, roster_vocabulary=False)
    )
    worker._prompt_tokenizer = WhisperPromptTokenizer(model_file(tmp_path))
    worker._base_hint = "x" * 224
    with pytest.raises(AIError, match="Base railway vocabulary"):
        worker._hint()


def test_hint_diagnostics_distinguish_words_and_tokens_and_list_omissions(tmp_path, caplog):
    tokenizer = WhisperPromptTokenizer(model_file(tmp_path))
    caplog.set_level("DEBUG", logger="pytrain_mcp.local_voice")
    base = "x" * 190
    hint = roster_hint(base, ["amtrak", "strasburg", "z" * 300], tokenizer=tokenizer)
    messages = [record.getMessage() for record in caplog.records]
    assert messages[0] == "Additional roster words available: amtrak, strasburg, " + "z" * 300
    assert messages[1] == "Additional roster words included: amtrak"
    assert messages[2] == "Additional roster words omitted: strasburg, " + "z" * 300
    assert messages[3] == (
        f"Roster speech hint shortened: 1 of 3 additional words included; "
        f"{tokenizer.count(hint)} of 223 Whisper tokens used by the complete hint."
    )
    caplog.clear()
    roster_hint(base, ["amtrak", "strasburg"], tokenizer=tokenizer, warn=False)
    assert not caplog.records


def test_frequency_priorities_apply_inside_native_token_budget(tmp_path):
    tokenizer = WhisperPromptTokenizer(model_file(tmp_path, [b" strasburg"]))
    words = {f"rarew{number}": 1 for number in range(100)}
    words["strasburg"] = 30
    hint = roster_hint("x" * 180, words, tokenizer=tokenizer)
    assert hint.startswith("x" * 180 + "\nRoster vocabulary: strasburg")
    assert tokenizer.count(hint) <= tokenizer.budget
    assert sum(word in hint.split() for word in words) < len(words)
