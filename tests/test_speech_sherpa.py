"""Benchmark-only Sherpa tests requiring no model, microphone or native package."""

import io
import struct
import wave

import pytest

from pytrain_mcp.speech_models import ModelCacheError
from pytrain_mcp.speech_sherpa import RATE, SherpaRecognizer, pcm_samples


def wav(samples, *, rate=RATE, channels=1):
    output = io.BytesIO()
    with wave.open(output, "wb") as file:
        file.setnchannels(channels)
        file.setsampwidth(2)
        file.setframerate(rate)
        file.writeframes(struct.pack(f"<{len(samples)}h", *samples))
    return output.getvalue()


class Clock:
    value = 0.0

    def __call__(self):
        return self.value

    def sleep(self, duration):
        assert duration >= 0
        self.value += duration


class Stream:
    def __init__(self):
        self.chunks = []
        self.finished = False
        self.pending = 0

    def accept_waveform(self, rate, waveform):
        assert rate == RATE
        assert not self.finished
        self.chunks.append(waveform)
        self.pending += 1

    def input_finished(self):
        assert not self.finished
        self.finished = True
        self.pending += 1


class Recognizer:
    def __init__(self, clock):
        self.clock = clock
        self.streams = []

    def create_stream(self):
        stream = Stream()
        self.streams.append(stream)
        return stream

    def is_ready(self, stream):
        return stream.pending > 0

    def decode_stream(self, stream):
        stream.pending -= 1
        self.clock.value += 0.005

    def get_result(self, stream):
        assert stream.finished
        assert not stream.pending
        return "ENGINE SEVEN THREE SEVEN"


def fake(clock, tail_ms=300):
    recognizer = SherpaRecognizer.__new__(SherpaRecognizer)
    recognizer.recognizer = Recognizer(clock)
    recognizer.chunk_ms = 40
    recognizer.tail_ms = tail_ms
    return recognizer


def test_pcm_validation():
    assert list(pcm_samples(wav([-32768, 0, 32767]))) == [-32768, 0, 32767]
    for bad in (b"", wav([1], rate=8000), wav([1, 2], channels=2), wav([1, 2])[:-1]):
        with pytest.raises(ValueError):
            pcm_samples(bad)


def test_paced_replay_waits_for_frames_and_does_not_sleep_for_tail():
    clock = Clock()
    r = fake(clock)
    result = r.recognize(wav([-32768, 32767] * 640), paced=True, clock=clock, sleep=clock.sleep)
    stream = r.recognizer.streams[0]
    assert result.audio_seconds == 0.08
    # 5 ms last-frame decode, 5 ms synthetic tail and 5 ms final drain.
    assert result.release_seconds == pytest.approx(0.015)
    assert result.max_frame_lag_seconds == pytest.approx(0.0)
    assert result.seconds == pytest.approx(0.095)
    assert [len(c) for c in stream.chunks] == [640, 640, 4800]
    assert stream.chunks[0][:2] == [-1.0, 32767 / 32768]
    assert stream.chunks[-1] == [0.0] * 4800
    assert result.text == "ENGINE SEVEN THREE SEVEN"


def test_unpaced_runs_have_isolated_streams_and_no_release_metric():
    clock = Clock()
    r = fake(clock, tail_ms=0)
    audio = wav([0] * 700)
    first = r.recognize(audio, clock=clock, sleep=clock.sleep)
    second = r.recognize(audio, clock=clock, sleep=clock.sleep)
    assert first.release_seconds is None and second.max_frame_lag_seconds is None
    assert first.seconds == pytest.approx(second.seconds)
    assert len(r.recognizer.streams) == 2
    assert [len(c) for c in r.recognizer.streams[0].chunks] == [640, 60]


def test_model_validation_before_import(tmp_path):
    with pytest.raises(ModelCacheError, match="missing or corrupt"):
        SherpaRecognizer(tmp_path)
    with pytest.raises(ValueError, match="Threads"):
        SherpaRecognizer(tmp_path, threads=0)
    hotwords = tmp_path / "words.txt"
    hotwords.write_text("AMTRAK\n")
    with pytest.raises(ValueError, match="modified beam"):
        SherpaRecognizer(tmp_path, hotwords_file=hotwords)


def test_report_preserves_audio_hash_and_separate_nonspeech_count(tmp_path, monkeypatch):
    import hashlib
    import json

    from pytrain_mcp import speech_sherpa_benchmark as benchmark
    from pytrain_mcp.speech_sherpa import Recognition

    audio = wav([0] * 640)
    (tmp_path / "silence.wav").write_bytes(audio)
    (tmp_path / "manifest.json").write_text(
        json.dumps(
            dict(
                version=1,
                study="final-horn-v1",
                samples=[dict(file="silence.wav", expected="[no speech]", kind="silence")],
            )
        )
    )

    class Fake:
        hotwords_sha256 = None

        def __init__(self, *args, **kwargs):
            pass

        def recognize(self, audio, *, paced=False):
            return Recognition("NOISE", 0.05, 0.04, 0.01 if paced else None, 0.0 if paced else None)

    monkeypatch.setattr(benchmark, "SherpaRecognizer", Fake)
    monkeypatch.setattr(benchmark, "version", lambda _: "test")
    output = tmp_path / "report.json"
    args = [
        "run",
        "--corpus",
        str(tmp_path),
        "--model-dir",
        str(tmp_path),
        "--output",
        str(output),
        "--mode",
        "paced",
        "--repeats",
        "1",
        "--final-validation",
    ]
    assert benchmark.main(args) == 0
    report = json.loads(output.read_text())
    assert report["corpus"][0]["sha256"] == hashlib.sha256(audio).hexdigest()
    assert report["summary"]["nonspeech_nonempty"] == 1
    assert report["summary"]["speech_exact_fraction"] is None
    assert report["summary"]["median_seconds"] == 0.01
    assert report["summary"]["latency_type"] == "release-to-final"
    assert benchmark.main(args) == 1
    assert json.loads(output.read_text()) == report
