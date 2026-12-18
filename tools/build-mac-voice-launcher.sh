#!/usr/bin/env bash
set -euo pipefail
[[ "$(uname -s)" == Darwin ]] || { echo 'This launcher requires macOS.' >&2; exit 2; }
tools_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
app="${1:?destination .app path required}"
mkdir -p "$app/Contents/MacOS"
clang -Wall -Wextra -Werror -O2 "$tools_dir/mac-voice-launcher.c" -o "$app/Contents/MacOS/PyCabVoice"
python3 - "$app/Contents/Info.plist" <<'PY'
from pathlib import Path
import plistlib
import sys
info = dict(CFBundleExecutable="PyCabVoice", CFBundleIdentifier="org.pytrain.PyCabVoicePilot",
            CFBundleName="PyCab Voice Pilot", CFBundlePackageType="APPL", CFBundleVersion="1",
            NSMicrophoneUsageDescription="Record only while you hold PyCab push-to-talk to issue train commands.",
            NSHighResolutionCapable=True)
Path(sys.argv[1]).write_bytes(plistlib.dumps(info))
PY
codesign --force --sign - "$app"
