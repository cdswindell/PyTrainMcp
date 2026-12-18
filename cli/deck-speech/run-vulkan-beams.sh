#!/usr/bin/env bash
set -euo pipefail
kit_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
cd "$kit_dir"
if [[ "$#" != 2 ]]; then
    echo "Usage: bash run-vulkan-beams.sh corpora/QUIET_FOLDER corpora/NOISY_FOLDER" >&2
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
.venv/bin/python speech-vulkan-study.py check
.venv/bin/python speech-vulkan-study.py prepare
stamp="$(date -u +%Y%m%dT%H%M%SZ)"
output="results/vulkan-beams-${stamp}"
mkdir -p "$output"
reports=()
for config in reference-start:1 candidate:3 candidate:5 reference-end:1; do
    label="${config%:*}"
    beam="${config#*:}"
    folder="$output/${label}-b${beam}"
    .venv/bin/python speech-vulkan-study.py run --backend vulkan --beam-size "$beam" \
        --case "$label" --repeats 3 --output "$folder" "$@"
    reports+=("$folder/vulkan-1.json" "$folder/vulkan-2.json")
done
.venv/bin/python speech-vulkan-study.py compare --output "$output/comparison.json" \
    "${reports[@]}"
archive="results/vulkan-beam-study-${stamp}.tar.gz"
tar -czf "$archive" -- "$@" "$output" whisper-vulkan/build-info.json vulkan-beam-reference
printf '\nCopy this archive back to the Mac: %s/%s\n' "$kit_dir" "$archive"
