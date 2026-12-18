"""No-speech captures are explicitly labeled and scored without fake transcripts."""

import asyncio
import json

import pytest

from pytrain_mcp import speech_benchmark as bench
from pytrain_mcp import speech_final_validation as final
from pytrain_mcp import speech_vulkan as vulkan
from pytrain_mcp.speech_vulkan_compare import score
from pytrain_mcp.voice import _wav


@pytest.mark.parametrize("condition,kind", [("quiet", "silence"), ("layout-noise", "noise")])
def test_capture_and_load_explicit_non_speech(tmp_path, condition, kind):
    folder = tmp_path / "corpus"
    prompts = []

    async def read(prompt):
        prompts.append(prompt)
        return ""

    class Recorder:
        async def capture(self, stop):
            await stop()
            return _wav(b"\0\0" * 1600)

    assert asyncio.run(final.record(folder, condition, Recorder(), "fake", read))
    manifest = json.loads((folder / "manifest.json").read_text())
    assert len(manifest["samples"]) == 16
    assert manifest["samples"][-1]["kind"] == kind
    assert manifest["samples"][-1]["expected"] == final.MARKER
    assert sum("DO NOT SPEAK" in p for p in prompts) == 4
    samples = vulkan.load_study_corpus(folder)
    assert all(s["expected"] == "" for s in samples[12:])
    assert all(s["kind"] == kind for s in samples[12:])
    assert samples[0]["expected"] == "Sound the horn."
    # Existing generic corpora continue to reject empty expected transcripts.
    manifest.pop("study")
    manifest["samples"][-1]["expected"] = ""
    (folder / "manifest.json").write_text(json.dumps(manifest))
    with pytest.raises(bench.VoiceError):
        vulkan.load_study_corpus(folder)


def test_separate_speech_and_non_speech_metrics():
    report = dict(
        samples=[
            dict(file="1.wav", expected="Sound the horn.", kind="speech"),
            dict(file="2.wav", expected="", kind="noise"),
        ],
        trials=[
            dict(file="1.wav", text="Sound the horn."),
            dict(file="2.wav", text="Ring the bell."),
        ],
    )
    result = score(report)
    assert result["speech_match_fraction"] == 1
    assert result["non_speech_trials"] == 1
    assert result["non_speech_nonempty_trials"] == 1
    assert result["non_speech_outputs"] == [dict(file="2.wav", text="Ring the bell.")]
    report["trials"][-1]["text"] = ""
    assert score(report)["non_speech_nonempty_trials"] == 0


def test_resume_preserves_saved_files_and_scopes_silence_permission(tmp_path):
    folder = tmp_path / "corpus"
    observed = []

    class Recorder:
        allow_silence = False

        async def capture(self, stop):
            observed.append(self.allow_silence)
            if len(observed) == 14:
                raise bench.VoiceError("Simulated capture failure")
            await stop()
            return _wav(b"\0\0" * 1600)

    async def read(_):
        return ""

    recorder = Recorder()
    with pytest.raises(bench.VoiceError, match="Simulated"):
        asyncio.run(final.record(folder, "layout-noise", recorder, "fake", read))
    assert observed == [False] * 12 + [True, True]
    assert recorder.allow_silence is False
    before = {p.name: p.read_bytes() for p in folder.glob("*.wav")}
    assert len(before) == 13
    observed.clear()
    assert asyncio.run(final.record(folder, "layout-noise", recorder, "fake", read, resume=True))
    assert observed == [True] * 3
    assert recorder.allow_silence is False
    assert all((folder / name).read_bytes() == data for name, data in before.items())
    assert len(final.load_corpus(folder)) == 16
