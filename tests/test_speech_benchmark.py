"""Replay/record verification uses synthetic audio and fake recognizers only."""

import asyncio
import json
import stat
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from pytrain_mcp import speech_benchmark as bench
from pytrain_mcp.voice import VoiceError, _wav


def audio():
    return _wav(b"\xe8\x03" * 8000)


def corpus(folder, entries=None):
    folder.mkdir()
    (folder / "01.wav").write_bytes(audio())
    (folder / "manifest.json").write_text(
        json.dumps(
            {
                "version": 1,
                "samples": entries or [{"file": "01.wav", "expected": "Ring the bell once."}],
            }
        )
    )
    return folder


def args(folder, output, backend="openai"):
    return SimpleNamespace(
        corpus=folder,
        output=output,
        backend=backend,
        repeats=2,
        threads=4,
        whisper_model="base.en",
        vosk_model=Path("vosk-model-small-en-us-0.15"),
        openai_model="fake-transcription",
        timeout=45,
        env_file=folder / ".env",
    )


def test_record_keeps_private_reusable_audio_and_never_transcribes(tmp_path, monkeypatch):
    create = Mock(side_effect=AssertionError("Recording must not create a transcriber"))
    monkeypatch.setattr(bench, "create_transcriber", create)
    recorder = SimpleNamespace(capture=AsyncMock(return_value=audio()))
    folder = tmp_path / "corpus"
    entries = asyncio.run(
        bench.record_corpus(
            folder,
            phrases=("Ring the bell once.", "Stop."),
            recorder=recorder,
            read_line=AsyncMock(side_effect=["", "q"]),
        )
    )
    assert len(entries) == 1 and (folder / "01.wav").read_bytes() == audio()
    assert bench.load_corpus(folder)[0]["expected"] == "Ring the bell once."
    assert stat.S_IMODE((folder / "01.wav").stat().st_mode) == 0o600
    assert stat.S_IMODE((folder / "manifest.json").stat().st_mode) == 0o600
    assert stat.S_IMODE(folder.stat().st_mode) == 0o700
    create.assert_not_called()
    with pytest.raises(FileExistsError):
        asyncio.run(bench.record_corpus(folder, recorder=recorder))


def test_capture_failure_retains_previous_samples(tmp_path):
    recorder = SimpleNamespace(capture=AsyncMock(side_effect=[audio(), VoiceError("cancelled")]))
    folder = tmp_path / "corpus"
    with pytest.raises(VoiceError):
        asyncio.run(
            bench.record_corpus(
                folder,
                phrases=("First.", "Second."),
                recorder=recorder,
                read_line=AsyncMock(return_value=""),
            )
        )
    assert len(bench.load_corpus(folder)) == 1


@pytest.mark.parametrize("filename", ["../outside.wav", "/tmp/outside.wav", "escape.wav"])
def test_corpus_cannot_send_files_outside_its_directory(tmp_path, filename):
    folder = corpus(tmp_path / "corpus", [{"file": filename, "expected": "Stop."}])
    outside = tmp_path / "outside.wav"
    outside.write_bytes(audio())
    (folder / "escape.wav").symlink_to(outside)
    with pytest.raises(VoiceError, match="inside"):
        bench.load_corpus(folder)


def test_all_audio_is_validated_before_any_cloud_client_is_created(tmp_path, monkeypatch):
    folder = corpus(
        tmp_path / "corpus",
        [{"file": "01.wav", "expected": "Stop."}, {"file": "02.wav", "expected": "Reset."}],
    )
    (folder / "02.wav").write_bytes(b"invalid audio")
    create = Mock()
    monkeypatch.setattr(bench, "create_transcriber", create)
    with pytest.raises(VoiceError):
        asyncio.run(bench.run_benchmark(args(folder, tmp_path / "report.json")))
    create.assert_not_called()


@pytest.mark.parametrize("manifest", [[], {}, {"version": 1, "samples": []}])
def test_invalid_manifest_is_rejected(tmp_path, manifest):
    (tmp_path / "manifest.json").write_text(json.dumps(manifest))
    with pytest.raises(VoiceError):
        bench.load_corpus(tmp_path)


@pytest.mark.parametrize(
    "reference,actual,errors,words",
    [
        ("Ring the bell once.", "ring THE bell once!", 0, 4),
        ("start Biden", "stop Biden", 1, 2),
        ("speed ten", "speed 10", 1, 2),
        ("stop", "", 1, 1),
        ("stop", "stop all engines", 2, 1),
    ],
)
def test_word_errors_preserve_action_and_numeric_differences(reference, actual, errors, words):
    assert bench.word_errors(reference, actual) == (errors, words)


def test_timing_excludes_load_and_warmup_and_replays_identical_bytes(tmp_path):
    samples = bench.load_corpus(corpus(tmp_path / "corpus"))
    transcriber = SimpleNamespace(
        transcribe=AsyncMock(side_effect=["warmup", "Ring the bell once!", "ring bell once"])
    )
    clock = iter([0, 2, 3, 3.25, 4, 4.75])
    result = asyncio.run(bench.measure(samples, transcriber, repeats=2, clock=lambda: next(clock)))
    assert result["warmup"]["seconds"] == 2
    assert result["summary"] == {
        "count": 2,
        "median_seconds": 0.5,
        "p95_seconds": 0.75,
        "exact_match_fraction": 0.5,
        "word_error_rate": 0.125,
    }
    assert all(call.args == (audio(),) for call in transcriber.transcribe.await_args_list)


def test_run_report_is_private_and_preserves_hashes_without_credentials(tmp_path, monkeypatch):
    folder = corpus(tmp_path / "corpus")
    output = tmp_path / "report.json"
    transcriber = SimpleNamespace(
        transcribe=AsyncMock(return_value="Ring the bell once."), aclose=AsyncMock()
    )
    create = Mock(return_value=transcriber)
    monkeypatch.setattr(bench, "create_transcriber", create)
    monkeypatch.setenv("OPENAI_API_KEY", "private-api-secret")
    result = asyncio.run(bench.run_benchmark(args(folder, output)))
    assert result["summary"]["count"] == 2
    assert result["corpus"][0]["sha256"] == bench.hashlib.sha256(audio()).hexdigest()
    text = output.read_text()
    assert "private-api-secret" not in text and '"audio"' not in text
    assert stat.S_IMODE(output.stat().st_mode) == 0o600
    transcriber.aclose.assert_awaited_once()
    with pytest.raises(VoiceError, match="already exists"):
        asyncio.run(bench.run_benchmark(args(folder, output)))
    create.assert_called_once()


def test_failed_run_closes_provider_and_does_not_claim_results(tmp_path, monkeypatch):
    folder = corpus(tmp_path / "corpus")
    output = tmp_path / "report.json"
    transcriber = SimpleNamespace(
        transcribe=AsyncMock(side_effect=VoiceError("Unavailable")), aclose=AsyncMock()
    )
    monkeypatch.setattr(bench, "create_transcriber", lambda _: transcriber)
    with pytest.raises(VoiceError):
        asyncio.run(bench.run_benchmark(args(folder, output)))
    transcriber.aclose.assert_awaited_once()
    assert not output.exists()


def test_whisper_consumes_lazy_segments_with_explicit_cpu_settings(monkeypatch, tmp_path):
    consumed = []

    def segments():
        consumed.append(True)
        yield SimpleNamespace(text=" Ring the bell. ")

    model = SimpleNamespace(transcribe=Mock(side_effect=lambda *a, **kw: (segments(), None)))
    factory = Mock(return_value=model)
    monkeypatch.setitem(sys.modules, "faster_whisper", SimpleNamespace(WhisperModel=factory))
    transcriber = bench.create_transcriber(args(tmp_path, tmp_path / "report", "faster-whisper"))
    assert asyncio.run(transcriber.transcribe(audio())) == "Ring the bell."
    assert consumed == [True]
    factory.assert_called_once_with("base.en", device="cpu", compute_type="int8", cpu_threads=4)
    assert model.transcribe.call_args.kwargs["condition_on_previous_text"] is False


def test_vosk_retains_completed_segments_and_final_result(monkeypatch, tmp_path):
    model_path = tmp_path / "vosk-model-small-en-us-0.15"
    model_path.mkdir()
    recognizer = SimpleNamespace(
        AcceptWaveform=Mock(side_effect=[True, False]),
        Result=Mock(return_value='{"text": "ring the"}'),
        FinalResult=Mock(return_value='{"text": "bell once"}'),
    )
    factory = Mock(return_value=recognizer)
    model = Mock()
    monkeypatch.setitem(
        sys.modules,
        "vosk",
        SimpleNamespace(
            Model=Mock(return_value=model), SetLogLevel=Mock(), KaldiRecognizer=factory
        ),
    )
    options = args(tmp_path, tmp_path / "report", "vosk")
    options.vosk_model = model_path
    transcriber = bench.create_transcriber(options)
    assert asyncio.run(transcriber.transcribe(audio())) == "ring the bell once"
    factory.assert_called_once_with(model, 16000)


def test_benchmark_launcher_help_works_without_optional_recognizers(tmp_path):
    launcher = Path(__file__).resolve().parents[1] / "cli" / "benchmark-speech.py"
    result = subprocess.run(
        [sys.executable, "-I", str(launcher), "--help"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert result.returncode == 0, result.stderr
    assert "record" in result.stdout and "run" in result.stdout


@pytest.mark.parametrize("beam", [1, 3, 5])
def test_beam_choice_is_explicit_and_does_not_repair_output(monkeypatch, tmp_path, beam):
    model = SimpleNamespace(
        transcribe=Mock(return_value=(iter([SimpleNamespace(text="Apply the train break.")]), None))
    )
    monkeypatch.setitem(
        sys.modules, "faster_whisper", SimpleNamespace(WhisperModel=Mock(return_value=model))
    )
    options = args(tmp_path, tmp_path / "result", "faster-whisper")
    options.whisper_beam_size = beam
    transcriber = bench.create_transcriber(options)
    assert asyncio.run(transcriber.transcribe(audio())) == "Apply the train break."
    keywords = model.transcribe.call_args.kwargs
    assert keywords["beam_size"] == beam
    assert "hotwords" not in keywords and "initial_prompt" not in keywords


def test_record_metadata_is_retained_and_beam_size_is_reported(tmp_path, monkeypatch):
    folder = tmp_path / "corpus"
    recorder = SimpleNamespace(capture=AsyncMock(return_value=audio()))
    metadata = dict(
        condition="layout-noise",
        recorder="pipewire",
        input_device="default",
        phrase_set="validation",
        unrelated="not propagated",
    )
    asyncio.run(
        bench.record_corpus(
            folder,
            phrases=("Apply the train brake.",),
            recorder=recorder,
            read_line=AsyncMock(return_value=""),
            metadata=metadata,
        )
    )
    fake = SimpleNamespace(
        transcribe=AsyncMock(return_value="Apply the train brake."), aclose=AsyncMock()
    )
    monkeypatch.setattr(bench, "create_transcriber", lambda _: fake)
    options = args(folder, tmp_path / "result.json", "faster-whisper")
    options.whisper_beam_size = 3
    report = asyncio.run(bench.run_benchmark(options))
    assert report["settings"]["whisper_beam_size"] == 3
    assert report["capture"] == {
        key: value for key, value in metadata.items() if key != "unrelated"
    }


def test_validation_set_includes_horn_brake_and_noncontrol_utterances():
    assert "Blow the horn twice." in bench.VALIDATION_PHRASES
    assert "Apply the train brake." in bench.VALIDATION_PHRASES
    assert any(text.startswith("Do not ") for text in bench.VALIDATION_PHRASES)
    assert any(text.endswith("?") for text in bench.VALIDATION_PHRASES)
