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
# The GUI remains a private test wheel; MCP is the exact published release.
cab_wheel="$(.venv/bin/python -c 'import json; print(json.load(open("pilot-build.json"))["pycab_wheel"])')"
.venv/bin/python -m pip install --disable-pip-version-check --index-url https://pypi.org/simple \
    -c pilot-constraints.txt "pytrain-mcp[openai,local-voice]==0.9.2" \
    "${cab_wheel}[voice]" wheels/pytrain_ogr_nogpio-2.20.1-*.whl
# Refresh private GUI builds even when a development version is reused.
.venv/bin/python -m pip install --disable-pip-version-check --force-reinstall --no-deps \
    "$cab_wheel"
.venv/bin/python -m pip check
.venv/bin/python - <<'PYCODE'
from importlib.metadata import version

from pytrain_mcp.version import get_version

expected = "0.9.2"
if version("pytrain-mcp") != expected or get_version() != expected:
    raise SystemExit("Expected installed pytrain-mcp 0.9.2; refusing to start the pilot.")
print("Using published pytrain-mcp " + expected)
PYCODE
prepare=(--root "$pilot_dir" --cache "${PYCAB_VOICE_CACHE:-$HOME/.cache/pytrain-voice}")
if [[ "$#" == 1 ]]; then prepare+=(--env-file "$1"); fi
.venv/bin/python -m pytrain_mcp.mac_voice "${prepare[@]}"
if [[ "${PYCAB_VOICE_PREPARE_ONLY:-0}" == 1 ]]; then
    echo 'Mac voice pilot prepared; GUI not started.'
    exit 0
fi
libpython="$(.venv/bin/python -c 'from pytrain_mcp.mac_voice import python_library; print(python_library())')"
echo 'Hold F8 or the on-screen button to talk. Allow microphone access if asked.'
exec "$pilot_dir/PyCabVoice.app/Contents/MacOS/PyCabVoice" "$libpython" \
    "$pilot_dir/.venv/bin/python" "$pilot_dir/.venv/bin/pycab-qt" \
    -windowed -client -voice-config "$pilot_dir/voice.json"
