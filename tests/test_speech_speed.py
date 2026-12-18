"""Timing instrumentation preserves the audio, decoder parameters and returned text."""

import asyncio
import json
import sys
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from pytrain_mcp import speech_speed as speed
from pytrain_mcp.voice import _wav


def test_encoder_profile_does_not_change_inputs_or_lazy_transcripts(monkeypatch):
    encode = Mock(return_value="encoded")
    model = SimpleNamespace(encode=encode)

    def generate(audio, **kwargs):
        def segments():
            assert model.encode("features") == "encoded"
            yield SimpleNamespace(text="Do not apply the brake.")

        return segments(), None

    model.transcribe = Mock(side_effect=generate)
    constructor = Mock(return_value=model)
    monkeypatch.setitem(sys.modules, "faster_whisper", SimpleNamespace(WhisperModel=constructor))
    ticks = iter([0, 1, 3, 5])
    args = SimpleNamespace(
        backend="faster-whisper", whisper_model="models/small.en", threads=3, whisper_beam_size=1
    )
    transcriber = speed.ProfiledTranscriber(args, clock=lambda: next(ticks))
    data = _wav(b"\xe8\x03" * 1600)
    assert asyncio.run(transcriber.transcribe(data)) == "Do not apply the brake."
    assert model.transcribe.call_args.args[0].getvalue() == data
    assert model.transcribe.call_args.kwargs == dict(
        language="en",
        beam_size=1,
        condition_on_previous_text=False,
        vad_filter=False,
        temperature=0,
    )
    constructor.assert_called_once_with(
        "models/small.en", device="cpu", compute_type="int8", cpu_threads=3
    )
    assert transcriber.phases == [dict(encoder_seconds=2, other_seconds=3)]
    asyncio.run(transcriber.aclose())
    assert model.encode is encode and transcriber.model is None


def test_profile_report_preserves_original_trial_metrics(tmp_path, monkeypatch):
    corpus = tmp_path / "corpus"
    corpus.mkdir()
    audio = _wav(b"\xe8\x03" * 1600)
    (corpus / "01.wav").write_bytes(audio)
    (corpus / "manifest.json").write_text(
        json.dumps(
            dict(
                version=1,
                samples=[dict(file="01.wav", expected="Decrease the train brake.")],
                capture=dict(condition="layout-noise"),
            )
        )
    )
    monkeypatch.setattr(speed, "invalid_files", lambda *args: [])
    fake = SimpleNamespace(phases=[], aclose=AsyncMock())

    async def transcribe(_):
        fake.phases.append(dict(encoder_seconds=0.01, other_seconds=0.02))
        return "Decrease the train brake."

    fake.transcribe = transcribe
    monkeypatch.setattr(speed, "ProfiledTranscriber", lambda _: fake)
    args = SimpleNamespace(
        corpus=corpus,
        model_dir=tmp_path / "model",
        threads=2,
        repeats=2,
        case="candidate",
        output=tmp_path / "report.json",
    )
    report = asyncio.run(speed.run_profile(args))
    assert report["settings"]["threads"] == 2 and report["settings"]["whisper_beam_size"] == 1
    assert report["capture"] == dict(condition="layout-noise")
    assert report["warmup"]["encoder_seconds"] == 0.01
    assert all(row["text"] == "Decrease the train brake." for row in report["trials"])
    assert all(row["encoder_seconds"] == 0.01 for row in report["trials"])
    fake.aclose.assert_awaited_once()


def test_run_never_downloads_an_invalid_cache(tmp_path, monkeypatch):
    monkeypatch.setattr(speed.bench, "load_corpus", lambda _: [])
    monkeypatch.setattr(speed, "invalid_files", lambda *args: ["model.bin"])
    download = Mock(side_effect=AssertionError("A timed run must not download"))
    monkeypatch.setattr(speed, "ensure_model", download)
    args = SimpleNamespace(corpus=tmp_path, model_dir=tmp_path, output=tmp_path / "result")
    with pytest.raises(speed.ModelCacheError, match="prepare"):
        asyncio.run(speed.run_profile(args))
    download.assert_not_called()


def test_speed_comparison_flags_action_changes_even_with_better_score(tmp_path):
    paths = []
    for case, threads, text, elapsed in (
        ("reference-start", 4, "Decrease the train brake.", 1.8),
        ("candidate", 2, "Increase the train brake.", 1.3),
        ("reference-end", 4, "Decrease the train brake.", 1.9),
    ):
        r = dict(
            case=case,
            model_source=speed.SMALL_EN.provenance(),
            corpus=[dict(file="01.wav", sha256="same-audio", expected="Decrease the train brake.")],
            capture=dict(condition="layout-noise"),
            packages=dict(ctranslate2="same-version"),
            settings=dict(threads=threads, whisper_beam_size=1),
            trials=[dict(file="01.wav", text=text)],
            summary=dict(median_seconds=elapsed, p95_seconds=elapsed),
        )
        path = tmp_path / f"{case}.json"
        path.write_text(json.dumps(r))
        paths.append(path)
    result = speed.compare_profiles(paths)
    candidate = next(r for r in result["comparisons"] if r["case"] == "candidate")
    assert candidate["changed_files"] == ["01.wav"]
    assert result["reference_drift"][0]["change_fraction"] > 0
    r = json.loads(paths[1].read_text())
    r["settings"]["whisper_beam_size"] = 3
    paths[1].write_text(json.dumps(r))
    with pytest.raises(speed.ModelCacheError, match="other than thread"):
        speed.compare_profiles(paths)
