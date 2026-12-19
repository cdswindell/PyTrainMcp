#!/usr/bin/env bash
# Private Mac voice pilot; isolated from the installed PyCab and Deck environments.
set -euo pipefail
umask 077
unset PYTHONPATH PYTHONHOME
[[ "$(uname -s)" == Darwin ]] || { echo 'Use the Deck launcher on Linux.' >&2; exit 2; }
pilot_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
cd "$pilot_dir"
if [[ "$#" -gt 1 ]]; then
    echo 'Usage: bash run-pycab-voice-pilot.sh [PATH_TO_EXISTING_ENV_FILE]' >&2
    exit 2
fi
python_bin="${PYCAB_PYTHON:-python3}"
"$python_bin" - "$pilot_dir" <<'PY'
import hashlib
import json
import sys
from pathlib import Path
if sys.version_info < (3, 11):
    raise SystemExit("Use Python 3.11 or newer; set PYCAB_PYTHON to its executable.")
root = Path(sys.argv[1]).resolve()
receipt = json.loads((root / "pilot-build.json").read_text())
for name, expected in receipt["files"].items():
    path = (root / name).resolve()
    if not path.is_relative_to(root) or hashlib.sha256(path.read_bytes()).hexdigest() != expected:
        raise SystemExit("Pilot file verification failed: " + name)
print("Verified private Mac pilot assets.")
PY
if [[ ! -x .venv/bin/python ]]; then
    "$python_bin" -m venv .venv
fi
# Accept the supplied package version, including older private pilot bundles.
mcp_wheels=(wheels/pytrain_mcp-*-py3-none-any.whl)
if [[ "${#mcp_wheels[@]}" -ne 1 || ! -f "${mcp_wheels[0]}" ]]; then
    echo "Expected exactly one bundled pytrain-mcp wheel." >&2
    exit 2
fi
mcp_wheel="${mcp_wheels[0]}"
cab_wheel="$(.venv/bin/python -c 'import json; print(json.load(open("pilot-build.json"))["pycab_wheel"])')"
.venv/bin/python -m pip install --disable-pip-version-check -c pilot-constraints.txt \
    "${mcp_wheel}[openai,local-voice]" \
    "$cab_wheel" wheels/pytrain_ogr_nogpio-2.20.1-*.whl
.venv/bin/python -m pip install --disable-pip-version-check --force-reinstall --no-deps \
    "$mcp_wheel" "$cab_wheel"
.venv/bin/python -m pip check
prepare=(--root "$pilot_dir" --cache "${PYCAB_VOICE_CACHE:-$HOME/.cache/pytrain-voice}")
if [[ "$#" == 1 ]]; then prepare+=(--env-file "$1"); fi
.venv/bin/python -m pytrain_mcp.mac_voice "${prepare[@]}"
libpython="$(.venv/bin/python -c 'from pytrain_mcp.mac_voice import python_library; print(python_library())')"
echo 'Hold F8 or the on-screen button to talk. Allow microphone access if asked.'
exec "$pilot_dir/PyCabVoice.app/Contents/MacOS/PyCabVoice" "$libpython" \
    "$pilot_dir/.venv/bin/python" "$pilot_dir/.venv/bin/pycab-qt" \
    -windowed -client -voice-config "$pilot_dir/voice.json"
