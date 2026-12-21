#!/usr/bin/env bash
# Temporary source-pilot launcher; does not modify the installed Flatpak.
set -euo pipefail
umask 077
# Prevent a source checkout from shadowing the isolated pilot wheels.
unset PYTHONPATH
pilot_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
cd "$pilot_dir"
benchmark_dir="${PYCAB_SPEECH_KIT:-$HOME/Downloads/PyTrainSpeechDeck}"
if [[ ! -x "$benchmark_dir/.venv/bin/python" ]]; then
    echo "Set PYCAB_SPEECH_KIT to your existing PyTrainSpeechDeck folder." >&2
    exit 2
fi
if [[ "$#" -gt 1 ]]; then
    echo "Usage: bash run-pycab-voice-pilot.sh [PATH_TO_EXISTING_ENV_FILE]" >&2
    exit 2
fi
"$benchmark_dir/.venv/bin/python" - "$pilot_dir" "$benchmark_dir" "${1:-}" <<'PY'
import hashlib
import json
import sys
from pathlib import Path
root, kit = Path(sys.argv[1]), Path(sys.argv[2])
receipt = json.loads((root / "pilot-build.json").read_text())
for name, expected in receipt["files"].items():
    path = root / name
    if not path.resolve().is_relative_to(root.resolve()):
        raise SystemExit("Invalid pilot asset path.")
    if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
        raise SystemExit("Pilot file verification failed: " + name)
config = root / "voice.json"
if config.exists():
    values = json.loads(config.read_text())
else:
    values = dict(enabled=True, native_dir=str(kit / "whisper-vulkan"),
                  model_dir=str(kit / "models/ggml-small.en"),
                  vocabulary_file=str(kit / "railway-vocabulary.txt"),
                  roster_vocabulary=True, cloud_env_file=str(root / ".env"))
if sys.argv[3]:
    env_file = Path(sys.argv[3]).expanduser().resolve()
    if not env_file.is_file():
        raise SystemExit("The supplied .env file does not exist.")
    values["cloud_env_file"] = str(env_file)
temporary = root / ".voice-config.tmp"
temporary.write_text(json.dumps(values, indent=2) + "\n")
temporary.replace(config)
print("Verified local pilot wheels; no PyPI publication is needed.")
PY
if [[ ! -x .venv/bin/python ]]; then
    "$benchmark_dir/.venv/bin/python" -m venv .venv
fi
cab_wheel="$("$benchmark_dir/.venv/bin/python" -c 'import json; print(json.load(open("pilot-build.json"))["pycab_wheel"])')"
# Accept the supplied package version, including older private pilot bundles.
mcp_wheels=(wheels/pytrain_mcp-*-py3-none-any.whl)
if [[ "${#mcp_wheels[@]}" -ne 1 || ! -f "${mcp_wheels[0]}" ]]; then
    echo "Expected exactly one bundled pytrain-mcp wheel." >&2
    exit 2
fi
mcp_wheel="${mcp_wheels[0]}"
# Resolve runtime dependencies once, using only the no-GPIO PyTrain distribution.
.venv/bin/python -m pip install --disable-pip-version-check -c pilot-constraints.txt \
    "${mcp_wheel}[openai]" \
    "$cab_wheel" wheels/pytrain_ogr_nogpio-2.20.2-*.whl
# Refresh the supplied code even when a private build reuses a version.
.venv/bin/python -m pip install --disable-pip-version-check --force-reinstall --no-deps \
    "$mcp_wheel" "$cab_wheel"
.venv/bin/python -m pip check
echo "Starting the source pilot. The installed Flatpak has not been changed."
echo "L4/R4: hold to record, release to send. L5/R5 retain chatter."
exec .venv/bin/pycab-qt -deck -windowed -client -voice-config "$pilot_dir/voice.json"
