"""Pinned speech-model files with verified, network-free cache hits."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path


class ModelCacheError(RuntimeError):
    pass


@dataclass(frozen=True)
class ModelSpec:
    repo: str
    revision: str
    files: tuple[tuple[str, str], ...]

    weights_file: str = "model.bin"

    def provenance(self):
        return dict(
            repo=self.repo,
            revision=self.revision,
            files=dict(self.files),
            weights_sha256=dict(self.files)[self.weights_file],
        )


SMALL_EN = ModelSpec(
    "Systran/faster-whisper-small.en",
    "d1d751a5f8271d482d14ca55d9e2deeebbae577f",
    (
        ("model.bin", "62b2a45b05ee59acb4a5341b33ee35e041395d378d418a18acfe4c9e768ee37a"),
        ("config.json", "666a9605530ac1f61fa8177f3702b4dacec9966749e42610839fcc32661d5fae"),
        ("tokenizer.json", "929c5252409436dce1b38a75d1abbcb5e132d170d8e324e4e04ed915fa2d22df"),
        ("vocabulary.txt", "ff77588746d3a2595d32ab5b69ffd7b95ce2441ac57533cb66fc3eb575a115cf"),
    ),
)


def invalid_files(spec: ModelSpec, folder: Path):
    invalid = []
    for name, expected in spec.files:
        digest = hashlib.sha256()
        try:
            with (Path(folder) / name).open("rb") as stream:
                while chunk := stream.read(1024 * 1024):
                    digest.update(chunk)
        except OSError:
            invalid.append(name)
            continue
        if digest.hexdigest() != expected:
            invalid.append(name)
    return invalid


def ensure_model(spec: ModelSpec, folder: Path, *, fetch=None):
    """Fetch only missing/corrupt files; a complete matching cache needs no SDK/network."""
    folder = Path(folder)
    missing = invalid_files(spec, folder)
    if not missing:
        return False
    if fetch is None:
        from huggingface_hub import snapshot_download

        fetch = snapshot_download
    folder.mkdir(parents=True, exist_ok=True)
    try:
        fetch(
            repo_id=spec.repo,
            revision=spec.revision,
            local_dir=folder,
            token=False,
            allow_patterns=missing,
            force_download=True,
        )
    except Exception as exc:
        raise ModelCacheError(f"Model download failed ({type(exc).__name__}).") from None
    remaining = invalid_files(spec, folder)
    if remaining:
        raise ModelCacheError("Downloaded model failed verification: " + ", ".join(remaining))
    return True


GGML_SMALL_EN = ModelSpec(
    "ggerganov/whisper.cpp",
    "5359861c739e955e79d9a303bcbc70fb988958b1",
    (("ggml-small.en.bin", "c6138d6d58ecc8322097e0f987c32f1be8bb0a18532a3f88f734d1bbf9c41e5d"),),
    weights_file="ggml-small.en.bin",
)
