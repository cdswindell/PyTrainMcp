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
    for name in ("run-accuracy.sh", "record-validation.sh"):
        shutil.copyfile(SCRIPTS / name, tmp_path / name)
    binary = tmp_path / ".venv" / "bin" / "python"
    binary.parent.mkdir(parents=True)
    binary.write_text(
        f"#!{sys.executable}\n"
        + """import json
import sys
from pathlib import Path
args = sys.argv[1:]
with Path("calls.jsonl").open("a") as stream:
    stream.write(json.dumps(args) + "\\n")
if "-output" in args:
    Path(args[args.index("-output") + 1]).write_text("{}")
"""
    )
    binary.chmod(0o700)
    folder = tmp_path / "corpora" / "noisy"
    folder.mkdir(parents=True)
    (folder / "01.wav").write_bytes(b"fixture")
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
