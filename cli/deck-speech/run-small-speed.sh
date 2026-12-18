#!/usr/bin/env bash
# Fixed small.en/beam-1 accuracy baseline, with CPU thread-count profiling.
set -euo pipefail
kit_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
cd "$kit_dir"
if [[ "$#" == 0 ]]; then
    echo "Usage: bash run-small-speed.sh corpora/QUIET_FOLDER corpora/NOISY_FOLDER" >&2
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
source="results/speed-model-source-${stamp}.json"
.venv/bin/python speech-speed-study.py prepare -model-dir models/small.en -metadata "$source"
reports=()
json_reports=()
for config in reference-start:4 candidate:2 candidate:3 candidate:8 reference-end:4; do
    label="${config%:*}"
    threads="${config#*:}"
    index=0
    for corpus in "$@"; do
        index=$((index + 1))
        output="results/speed-${label}-t${threads}-${index}-${stamp}.json"
        CT2_VERBOSE=1 .venv/bin/python speech-speed-study.py run \
          -corpus "$corpus" -model-dir models/small.en -threads "$threads" -repeats 2 \
          -case "$label" -output "$output" 2>&1 | tee "${output%.json}.log"
        reports+=("$output" "${output%.json}.log")
        json_reports+=("$output")
    done
done
comparison="results/speed-comparison-${stamp}.json"
.venv/bin/python speech-speed-study.py compare -output "$comparison" "${json_reports[@]}"
archive="results/speed-study-${stamp}.tar.gz"
tar -czf "$archive" -- "$@" "${reports[@]}" "$source" "$comparison"
printf '\nCopy this archive back to the Mac: %s/%s\n' "$kit_dir" "$archive"
printf '%s\n' "Review transcript changes before choosing a faster configuration."
