#!/usr/bin/env bash
set -euo pipefail
kit_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
cd "$kit_dir"
if [[ "$#" != 2 ]]; then
    echo "Usage: bash run-vulkan-study.sh corpora/QUIET_FOLDER corpora/NOISY_FOLDER" >&2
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
mkdir -p results
stamp="$(date -u +%Y%m%dT%H%M%SZ)"
output="results/vulkan-${stamp}"
.venv/bin/python speech-vulkan-study.py prepare
.venv/bin/python speech-speed-study.py prepare -metadata "results/vulkan-ct2-source-${stamp}.json"
index=0
for corpus in "$@"; do
    index=$((index + 1))
    .venv/bin/python speech-speed-study.py run -corpus "$corpus" -threads 4 -repeats 3 \
      -output "results/vulkan-ct2-${index}-${stamp}.json"
done
.venv/bin/python speech-vulkan-study.py run --output "$output" "$@"
archive="results/vulkan-study-${stamp}.tar.gz"
tar -czf "$archive" -- "$@" "$output" whisper-vulkan/build-info.json \
    "results/vulkan-ct2-source-${stamp}.json" "results/vulkan-ct2-1-${stamp}.json" \
    "results/vulkan-ct2-2-${stamp}.json"
printf '\nCopy this archive back to the Mac: %s/%s\n' "$kit_dir" "$archive"
