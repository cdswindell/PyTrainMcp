"""Recorder patch preserves existing kit integrity metadata and detects edits."""

import hashlib
import importlib.util
import json
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location(
    "speech_patch", Path(__file__).parents[1] / "cli/deck-speech/apply-final-speech-fix.py"
)
patch = importlib.util.module_from_spec(spec)
spec.loader.exec_module(patch)


def kit(root):
    payload = root / "final-speech-fix-files"
    payload.mkdir()
    old_hashes, new_hashes = {"other-file": "leave-alone"}, {}
    for name in patch.TARGETS:
        target = root / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"original")
        (payload / Path(name).name).write_bytes(b"updated")
        old_hashes[name] = hashlib.sha256(b"original").hexdigest()
        new_hashes[name] = hashlib.sha256(b"updated").hexdigest()
    (root / "asset-hashes.json").write_text(json.dumps(old_hashes))
    (payload / "hashes.json").write_text(json.dumps(new_hashes))


def test_patch_is_idempotent_and_preserves_other_checksums(tmp_path):
    kit(tmp_path)
    patch.apply(tmp_path)
    patch.apply(tmp_path)
    hashes = json.loads((tmp_path / "asset-hashes.json").read_text())
    assert hashes["other-file"] == "leave-alone"
    for name in patch.TARGETS:
        assert (tmp_path / name).read_bytes() == b"updated"
        assert hashes[name] == hashlib.sha256(b"updated").hexdigest()


def test_patch_refuses_unexpected_source_edits_before_any_write(tmp_path):
    kit(tmp_path)
    (tmp_path / patch.TARGETS[-1]).write_bytes(b"local edit")
    before = (tmp_path / "asset-hashes.json").read_bytes()
    with pytest.raises(ValueError, match="checksum"):
        patch.apply(tmp_path)
    assert (tmp_path / patch.TARGETS[0]).read_bytes() == b"original"
    assert (tmp_path / "asset-hashes.json").read_bytes() == before
