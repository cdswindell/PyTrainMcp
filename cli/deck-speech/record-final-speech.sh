#!/usr/bin/env bash
set -euo pipefail
kit_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
cd "$kit_dir"
condition="${1:-quiet}"
if [[ "$condition" != quiet && "$condition" != layout-noise ]]; then
    echo "Usage: bash record-final-speech.sh quiet|layout-noise" >&2
    exit 2
fi
if [[ -f final-speech-fix-files/hashes.json ]]; then
    .venv/bin/python apply-final-speech-fix.py
fi
.venv/bin/python bundle-check.py verify
stamp="$(date -u +%Y%m%dT%H%M%SZ)"
corpus="${2:-corpora/deck-final-${condition}-${stamp}}"
resume=()
if [[ "$#" -ge 2 ]]; then
    if [[ "$corpus" == /* || "$corpus" == *..* || ! -f "$corpus/manifest.json" ]]; then
        echo "Resume requires an existing corpus path inside this kit." >&2
        exit 2
    fi
    resume=(--resume)
fi
echo "Use the same reduced microphone gain and normal holding distance."
echo "For quiet, stop layout sounds; for layout-noise, keep normal layout sounds running."
echo "Read the first 12 phrases; DO NOT SPEAK during the last four captures."
echo "Enter starts/stops capture. Completing all 16 automatically runs the comparison."
.venv/bin/python record-final-speech.py --corpus "$corpus" --condition "$condition" "${resume[@]}"
bash run-vulkan-hints.sh "$corpus"
