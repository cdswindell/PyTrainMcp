"""Deck helper scripts are exercised with an inert Python stub, never a microphone."""

import json
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "cli" / "deck-speech"


@pytest.fixture
def kit(tmp_path):
    for name in (
        "run-accuracy.sh",
        "record-validation.sh",
        "run-model-comparison.sh",
        "run-small-speed.sh",
    ):
        shutil.copyfile(SCRIPTS / name, tmp_path / name)
    binary = tmp_path / ".venv" / "bin" / "python"
    binary.parent.mkdir(parents=True)
    binary.write_text(
        f"#!{sys.executable}\n"
        + """import json
import sys
import types
import os
from pathlib import Path
args = sys.argv[1:]
with Path("calls.jsonl").open("a") as stream:
    stream.write(json.dumps(args) + "\\n")
if args and args[0] == "-":
    def fetch(**kwargs):
        serializable = dict(kwargs, local_dir=str(kwargs["local_dir"]))
        Path("download.json").write_text(json.dumps(serializable))
        folder = Path(kwargs["local_dir"])
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "model.bin").write_bytes(b"fixture-model")
    sys.modules["huggingface_hub"] = types.SimpleNamespace(snapshot_download=fetch)
    sys.argv = args
    exec(compile(sys.stdin.read(), "download-helper", "exec"), {"__name__": "__main__"})
if args and args[0] == "speech-speed-study.py" and args[1] == "prepare":
    Path(args[args.index("-metadata") + 1]).write_text("{}")
if "-output" in args:
    if os.environ.get("PYTRAIN_TEST_FAIL_MODEL") and "models/small.en" in args:
        raise SystemExit(1)
    Path(args[args.index("-output") + 1]).write_text("{}")
"""
    )
    binary.chmod(0o700)
    folder = tmp_path / "corpora" / "noisy"
    folder.mkdir(parents=True)
    (folder / "01.wav").write_bytes(b"fixture")
    (folder / "manifest.json").write_text('{"version": 1}')
    return tmp_path


def run(kit, script, *args):
    result = subprocess.run(
        ["bash", str(kit / script), *args], capture_output=True, text=True, cwd=kit, timeout=10
    )
    calls = kit / "calls.jsonl"
    logs = [json.loads(line) for line in calls.read_text().splitlines()] if calls.exists() else []
    return result, logs


def test_paired_replay_uses_identical_corpus_and_separate_reports(kit):
    result, calls = run(kit, "run-accuracy.sh", "corpora/noisy")
    assert result.returncode == 0, result.stderr
    assert calls[0] == ["bundle-check.py", "verify"]
    baseline, accuracy = calls[1:]
    for args, beam in ((baseline, "1"), (accuracy, "3")):
        assert args[0] == "PyTrainMcp/cli/benchmark-speech.py" and args[1] == "run"
        assert args[args.index("-corpus") + 1] == "corpora/noisy"
        assert args[args.index("-whisper-beam-size") + 1] == beam
        assert args[args.index("-backend") + 1] == "faster-whisper"
    assert baseline[baseline.index("-output") + 1] != accuracy[accuracy.index("-output") + 1]
    archives = list((kit / "results").glob("*.tar.gz"))
    assert len(archives) == 1
    with tarfile.open(archives[0]) as archive:
        assert "corpora/noisy/01.wav" in archive.getnames()
        # macOS tar may add AppleDouble metadata entries; inspect actual reports.
        for args in (baseline, accuracy):
            name = args[args.index("-output") + 1]
            assert archive.getmember(name).isfile()


@pytest.mark.parametrize("condition", ["quiet", "layout-noise"])
def test_recording_is_explicit_and_labels_new_dataset(kit, condition):
    result, calls = run(kit, "record-validation.sh", condition)
    assert result.returncode == 0, result.stderr
    assert len(calls) == 2
    args = calls[-1]
    assert args[1] == "record"
    assert args[args.index("-phrase-set") + 1] == "validation"
    assert args[args.index("-condition") + 1] == condition
    assert args[args.index("-corpus") + 1].startswith(f"corpora/deck-{condition}-")
    assert "openai" not in args


def test_script_rejects_unintended_paths_before_running_backend(kit):
    result, calls = run(kit, "run-accuracy.sh", "/tmp")
    assert result.returncode == 2 and not calls


def test_model_comparison_preserves_settings_and_packages_every_report(kit):
    second = kit / "corpora" / "quiet"
    second.mkdir()
    (second / "manifest.json").write_text('{"version": 1}')
    result, calls = run(kit, "run-model-comparison.sh", "corpora/quiet", "corpora/noisy")
    assert result.returncode == 0, result.stderr
    assert calls[0] == ["bundle-check.py", "verify"]
    assert calls[1][0] == "-"
    benchmarks = calls[2:]
    assert len(benchmarks) == 4
    for index, corpus in enumerate(("corpora/quiet", "corpora/noisy")):
        for offset, model in enumerate(("models/base.en", "models/small.en")):
            args = benchmarks[index * 2 + offset]
            for flag, value in (
                ("-corpus", corpus),
                ("-whisper-model", model),
                ("-backend", "faster-whisper"),
                ("-threads", "4"),
                ("-repeats", "3"),
                ("-whisper-beam-size", "1"),
            ):
                assert args[args.index(flag) + 1] == value
    download = json.loads((kit / "download.json").read_text())
    assert download["repo_id"] == "Systran/faster-whisper-small.en"
    assert download["revision"] == "d1d751a5f8271d482d14ca55d9e2deeebbae577f"
    assert download["token"] is False
    provenance = list((kit / "results").glob("small-en-source-*.json"))
    assert len(provenance) == 1
    assert len(json.loads(provenance[0].read_text())["weights_sha256"]) == 64
    archives = list((kit / "results").glob("model-study-*.tar.gz"))
    assert len(archives) == 1
    with tarfile.open(archives[0]) as archive:
        for args in benchmarks:
            assert archive.getmember(args[args.index("-output") + 1]).isfile()
        assert archive.getmember("results/" + provenance[0].name).isfile()
        assert archive.getmember("corpora/noisy/01.wav").isfile()


def test_model_comparison_rejects_missing_inputs_before_download(kit):
    result, calls = run(kit, "run-model-comparison.sh", "corpora/not-found")
    assert result.returncode == 2 and not calls


def test_failed_model_run_does_not_package_a_success_archive(kit, monkeypatch):
    monkeypatch.setenv("PYTRAIN_TEST_FAIL_MODEL", "1")
    result, calls = run(kit, "run-model-comparison.sh", "corpora/noisy")
    assert result.returncode == 1
    assert not list((kit / "results").glob("model-study-*.tar.gz"))
    assert len(calls) == 4


def test_speed_study_changes_only_threads_and_checks_references(kit):
    result, calls = run(kit, "run-small-speed.sh", "corpora/noisy")
    assert result.returncode == 0, result.stderr
    assert calls[0] == ["bundle-check.py", "verify"]
    assert calls[1][:2] == ["speech-speed-study.py", "prepare"]
    runs = [args for args in calls if len(args) > 1 and args[1] == "run"]
    assert len(runs) == 5
    assert [args[args.index("-threads") + 1] for args in runs] == ["4", "2", "3", "8", "4"]
    assert runs[0][runs[0].index("-case") + 1] == "reference-start"
    assert runs[-1][runs[-1].index("-case") + 1] == "reference-end"
    for args in runs:
        assert args[args.index("-corpus") + 1] == "corpora/noisy"
        assert args[args.index("-model-dir") + 1] == "models/small.en"
        assert args[args.index("-repeats") + 1] == "2"
    archives = list((kit / "results").glob("speed-study-*.tar.gz"))
    assert len(archives) == 1
    with tarfile.open(archives[0]) as archive:
        for args in runs:
            assert archive.getmember(args[args.index("-output") + 1]).isfile()
