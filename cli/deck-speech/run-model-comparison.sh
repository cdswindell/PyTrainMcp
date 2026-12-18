#!/usr/bin/env bash
# Compare base.en and small.en locally with identical beam-1 settings.
set -euo pipefail
kit_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
cd "$kit_dir"
if [[ "$#" == 0 ]]; then
    echo "Usage: bash run-model-comparison.sh corpora/QUIET_FOLDER corpora/NOISY_FOLDER" >&2
    exit 2
fi
for corpus in "$@"; do
    if [[ "$corpus" == /* || "$corpus" == *..* || ! -f "$corpus/manifest.json" ]]; then
        printf 'Corpus missing or outside this kit: %s\n' "$corpus" >&2
        exit 2
    fi
done
if [[ ! -x .venv/bin/python ]]; then
    echo "First set up this kit with: bash run-deck.sh" >&2
    exit 1
fi
.venv/bin/python bundle-check.py verify
umask 077
mkdir -p results
stamp="$(date -u +%Y%m%dT%H%M%SZ)"
provenance="results/small-en-source-${stamp}.json"
printf '%s\n' "Preparing small.en: the first download is about 465 MiB. No recordings are uploaded."
.venv/bin/python - models/small.en "$provenance" <<'PY'
import hashlib
import json
import sys
from pathlib import Path

from huggingface_hub import snapshot_download

repo = "Systran/faster-whisper-small.en"
revision = "d1d751a5f8271d482d14ca55d9e2deeebbae577f"
destination = Path(sys.argv[1])
snapshot_download(
    repo_id=repo, revision=revision, local_dir=destination, token=False,
    allow_patterns=["config.json", "model.bin", "tokenizer.json", "vocabulary.*"],
)
digest = hashlib.sha256()
with (destination / "model.bin").open("rb") as stream:
    while chunk := stream.read(1024 * 1024):
        digest.update(chunk)
source = dict(repo=repo, revision=revision, model_path=destination.as_posix(),
              weights_sha256=digest.hexdigest())
with Path(sys.argv[2]).open("x") as stream:
    json.dump(source, stream, indent=2)
print("Pinned small.en model is ready. Download time is excluded from inference timing.")
PY
reports=()
index=0
for corpus in "$@"; do
    index=$((index + 1))
    for model in base.en small.en; do
        output="results/model-${index}-${model}-beam1-${stamp}.json"
        .venv/bin/python PyTrainMcp/cli/benchmark-speech.py run \
          -corpus "$corpus" -backend faster-whisper -whisper-model "models/$model" \
          -threads 4 -repeats 3 -whisper-beam-size 1 -output "$output"
        reports+=("$output")
    done
done
archive="results/model-study-${stamp}.tar.gz"
tar -czf "$archive" -- "$@" "${reports[@]}" "$provenance"
printf '\nCopy this archive back to the Mac: %s/%s\n' "$kit_dir" "$archive"
