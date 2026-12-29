"""Model cache tests use small synthetic files and an inert downloader."""

import hashlib
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

# Test dependencies are declared in the dev extra and requirements-dev.txt.
# noinspection PyPackageRequirements
import pytest

from pytrain_mcp.speech_models import ModelCacheError, ModelSpec, ensure_model, invalid_files


@pytest.fixture
def cache(tmp_path):
    values = {"model.bin": b"weights", "config.json": b"{}", "tokenizer.json": b"tokens"}
    spec = ModelSpec(
        "test/model",
        "revision-one",
        tuple((name, hashlib.sha256(content).hexdigest()) for name, content in values.items()),
    )
    for name, content in values.items():
        (tmp_path / name).write_bytes(content)
    return tmp_path, spec, values


def test_valid_cache_needs_no_hub_import_or_network(cache, monkeypatch):
    folder, spec, _ = cache
    # The exact SDK module name is required to block its lazy import.
    # noinspection SpellCheckingInspection
    monkeypatch.setitem(sys.modules, "huggingface_hub", None)
    assert ensure_model(spec, folder) is False
    fetch = Mock(side_effect=AssertionError("No network for a verified model"))
    assert ensure_model(spec, folder, fetch=fetch) is False
    fetch.assert_not_called()


def test_only_missing_or_corrupt_files_are_downloaded(cache):
    folder, spec, values = cache
    (folder / "config.json").unlink()
    (folder / "tokenizer.json").write_bytes(b"damaged")
    original_weights = (folder / "model.bin").stat().st_mtime_ns

    def fetch(**kwargs):
        assert kwargs["allow_patterns"] == ["config.json", "tokenizer.json"]
        assert kwargs["repo_id"] == spec.repo and kwargs["revision"] == spec.revision
        assert kwargs["force_download"] is True and kwargs["token"] is False
        for name in kwargs["allow_patterns"]:
            (Path(kwargs["local_dir"]) / name).write_bytes(values[name])

    assert ensure_model(spec, folder, fetch=fetch) is True
    assert not invalid_files(spec, folder)
    assert (folder / "model.bin").stat().st_mtime_ns == original_weights


def test_default_hub_downloader_repairs_missing_file_with_pinned_snapshot(cache, monkeypatch):
    folder, spec, values = cache
    (folder / "config.json").unlink()

    def fetch(*, repo_id, revision, local_dir, token, allow_patterns, force_download):
        assert repo_id == spec.repo and revision == spec.revision
        assert local_dir == folder
        assert token is False and force_download is True
        assert allow_patterns == ["config.json"]
        (local_dir / "config.json").write_bytes(values["config.json"])

    download = Mock(side_effect=fetch)
    # The exact SDK module name is required to intercept its lazy import.
    # noinspection SpellCheckingInspection
    monkeypatch.setitem(sys.modules, "huggingface_hub", SimpleNamespace(snapshot_download=download))
    assert ensure_model(spec, folder) is True
    download.assert_called_once_with(
        repo_id=spec.repo,
        revision=spec.revision,
        local_dir=folder,
        token=False,
        allow_patterns=["config.json"],
        force_download=True,
    )
    assert not invalid_files(spec, folder)


def test_changed_pinned_content_refreshes_only_changed_file(cache):
    folder, old, _ = cache
    new_weights = b"new-version"
    new = ModelSpec(
        old.repo,
        "revision-two",
        tuple(
            (name, hashlib.sha256(new_weights).hexdigest() if name == "model.bin" else digest)
            for name, digest in old.files
        ),
    )
    assert ensure_model(old, folder) is False

    def fetch(**kwargs):
        assert kwargs["revision"] == "revision-two"
        assert kwargs["allow_patterns"] == ["model.bin"]
        (folder / "model.bin").write_bytes(new_weights)

    assert ensure_model(new, folder, fetch=fetch) is True


def test_download_failure_does_not_expose_private_provider_text(cache):
    folder, spec, _ = cache
    (folder / "model.bin").unlink()
    fetch = Mock(side_effect=RuntimeError("private-api-secret"))
    with pytest.raises(ModelCacheError, match="RuntimeError") as exc:
        ensure_model(spec, folder, fetch=fetch)
    assert "private-api-secret" not in str(exc.value)
    assert "model.bin" in invalid_files(spec, folder)


def test_bad_download_is_rejected(cache):
    folder, spec, _ = cache
    (folder / "model.bin").write_bytes(b"bad")
    with pytest.raises(ModelCacheError, match="failed verification"):
        ensure_model(spec, folder, fetch=Mock())
