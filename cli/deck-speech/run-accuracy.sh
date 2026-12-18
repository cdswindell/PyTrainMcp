#!/usr/bin/env bash
# Compare baseline greedy decoding with beam 3 on exactly the same audio.
set -euo pipefail
kit_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
cd "$kit_dir"
corpus="${1:-quiet}"
if [[ "$corpus" == /* || "$corpus" == *..* || ! -d "$corpus" ]]; then
    echo "Choose a corpus inside this kit, e.g. quiet or corpora/deck-layout-noise-TIMESTAMP." >&2
    exit 2
fi
if [[ ! -x .venv/bin/python ]]; then
    echo "First set up this kit with: bash run-deck.sh" >&2
    exit 1
fi
.venv/bin/python bundle-check.py verify
mkdir -p results
umask 077
stamp="$(date -u +%Y%m%dT%H%M%SZ)"
base="results/beam1-${stamp}.json"
accuracy="results/beam3-${stamp}.json"
for beam in 1 3; do
    output="$base"
    if [[ "$beam" == 3 ]]; then output="$accuracy"; fi
    .venv/bin/python PyTrainMcp/cli/benchmark-speech.py run \
      -corpus "$corpus" -backend faster-whisper -whisper-model models/base.en \
      -threads 4 -repeats 3 -whisper-beam-size "$beam" -output "$output"
done
archive="results/accuracy-study-${stamp}.tar.gz"
tar -czf "$archive" -- "$corpus" "$base" "$accuracy"
printf '\nCopy this archive back to the Mac for comparison: %s/%s\n' "$kit_dir" "$archive"
