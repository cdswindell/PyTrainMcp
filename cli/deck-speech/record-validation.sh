#!/usr/bin/env bash
# Copy into the extracted PyTrainSpeechDeck kit; never sends layout controls.
set -euo pipefail
kit_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
cd "$kit_dir"
condition="${1:-layout-noise}"
if [[ "$condition" != quiet && "$condition" != layout-noise ]]; then
    echo "Usage: bash record-validation.sh [quiet|layout-noise]" >&2
    exit 2
fi
if [[ ! -x .venv/bin/python ]]; then
    echo "First set up this kit with: bash run-deck.sh" >&2
    exit 1
fi
.venv/bin/python bundle-check.py verify
stamp="$(date -u +%Y%m%dT%H%M%SZ)"
corpus="corpora/deck-${condition}-${stamp}"
printf '%s\n' "Use the built-in microphone as the default input in Desktop Audio settings."
printf '%s\n' "Keep the normal holding distance and speak naturally after Recording appears."
printf '%s\n' "The phrases are recordings only, including stop and shutdown."
.venv/bin/python PyTrainMcp/cli/benchmark-speech.py record \
  -corpus "$corpus" -phrase-set validation -condition "$condition" -recorder auto
printf '\nNext, replay this corpus with:\n  bash run-accuracy.sh "%s"\n' "$corpus"
