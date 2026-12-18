#!/usr/bin/env python3
"""Install two verified recorder updates without disabling kit integrity checks."""

import hashlib
import json
from pathlib import Path

TARGETS = (
    "PyTrainMcp/src/pytrain_mcp/voice.py",
    "PyTrainMcp/src/pytrain_mcp/benchmark_recording.py",
)


def apply(root):
    root = root.resolve()
    manifest_path = root / "asset-hashes.json"
    hashes = json.loads(manifest_path.read_text())
    expected = json.loads((root / "final-speech-fix-files/hashes.json").read_text())
    if set(expected) != set(TARGETS):
        raise ValueError("Unexpected recorder patch file list.")
    updates = []
    for name in TARGETS:
        target = root / name
        if not target.resolve().is_relative_to(root):
            raise ValueError("Recorder path is outside the kit.")
        data = (root / "final-speech-fix-files" / Path(name).name).read_bytes()
        digest = hashlib.sha256(data).hexdigest()
        current = hashlib.sha256(target.read_bytes()).hexdigest()
        if digest != expected[name] or current not in (hashes.get(name), digest):
            raise ValueError(f"Recorder checksum mismatch: {name}; no update applied.")
        updates.append((target, data))
    for target, data in updates:
        if target.read_bytes() != data:
            temporary = target.with_suffix(".final-fix.tmp")
            temporary.write_bytes(data)
            temporary.replace(target)
    hashes.update(expected)
    temporary = manifest_path.with_suffix(".final-fix.tmp")
    temporary.write_text(json.dumps(hashes, indent=2) + "\n")
    temporary.replace(manifest_path)
    print("Verified recorder fix installed; all other kit checksums preserved.")


if __name__ == "__main__":
    apply(Path(__file__).resolve().parent)
