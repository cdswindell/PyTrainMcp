#!/usr/bin/env bash
set -euo pipefail
kit_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
cd "$kit_dir"
condition="${1:-layout-noise}"
if [[ "$condition" != quiet && "$condition" != layout-noise ]]; then
    echo "Usage: bash record-vulkan-validation.sh [quiet|layout-noise]" >&2
    exit 2
fi
.venv/bin/python bundle-check.py verify
stamp="$(date -u +%Y%m%dT%H%M%SZ)"
corpus="corpora/deck-vocabulary-${condition}-${stamp}"
echo "Use the Deck microphone locally, at normal distance and the reduced input gain."
echo "Speak only after Recording appears; press Enter to start and stop each capture."
echo "Keep normal layout noise present for layout-noise; recordings never send controls."
.venv/bin/python record-vulkan-validation.py --corpus "$corpus" --condition "$condition"
echo "Recording complete. Comparing beam 5 without/with vocabulary on these fresh files."
bash run-vulkan-hints.sh "$corpus"
