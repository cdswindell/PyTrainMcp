#!/usr/bin/env bash
set -euo pipefail
kit_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
cd "$kit_dir"
if [[ "$#" -lt 1 || "$#" -gt 2 ]]; then
    echo "Usage: bash run-vulkan-hints.sh CORPUS [SECOND_CORPUS]" >&2
    exit 2
fi
for corpus in "$@"; do
    if [[ "$corpus" == /* || "$corpus" == *..* || ! -f "$corpus/manifest.json" ]]; then
        printf 'Corpus missing or outside this kit: %s\n' "$corpus" >&2
        exit 2
    fi
done
.venv/bin/python bundle-check.py verify
umask 077
.venv/bin/python speech-vulkan-study.py check --prompt-file railway-vocabulary.txt
.venv/bin/python speech-vulkan-study.py prepare
stamp="$(date -u +%Y%m%dT%H%M%SZ)"
output="results/vulkan-hints-${stamp}"
mkdir -p "$output"
# Snapshot the editable vocabulary before the first run, so mid-study edits cannot affect it.
cp railway-vocabulary.txt "$output/railway-vocabulary.txt"
reports=()
for label in reference-start candidate reference-end; do
    folder="$output/$label"
    prompt=()
    if [[ "$label" == candidate ]]; then
        prompt=(--prompt-file "$output/railway-vocabulary.txt")
    fi
    .venv/bin/python speech-vulkan-study.py run --backend vulkan --beam-size 5 \
        --case "$label" --repeats 3 --output "$folder" "${prompt[@]}" "$@"
    index=0
    for corpus in "$@"; do
        index=$((index + 1))
        reports+=("$folder/vulkan-${index}.json")
    done
done
.venv/bin/python speech-vulkan-study.py compare --study hint --without-history \
    --output "$output/comparison.json" "${reports[@]}"
archive="results/vulkan-hint-study-${stamp}.tar.gz"
tar -czf "$archive" -- "$@" "$output" whisper-vulkan/build-info.json
printf '\nCopy this archive back to the Mac: %s/%s\n' "$kit_dir" "$archive"
