#!/usr/bin/env bash
# Build the pinned local Mac speech runtime with an embedded Metal library.
set -euo pipefail
[[ "$(uname -s)" == Darwin ]] || { echo 'Metal voice requires macOS.' >&2; exit 2; }
upstream="${1:?whisper.cpp source path required}"
destination="${2:?artifact directory required}"
revision="$(git -C "$upstream" rev-parse HEAD)"
[[ "$revision" == 96ec4d9823e9d0211944172da35f9f29134af990 ]]
python3 - "$upstream/src/whisper.cpp" <<'PY'
from pathlib import Path
import sys
p = Path(sys.argv[1])
s = p.read_text()
needle = '    ggml_backend_t result = ggml_backend_dev_init(dev, nullptr);'
patch = '    WHISPER_LOG_INFO("benchmark GPU: %s\\n", ggml_backend_dev_description(dev));\n'
assert s.count(needle) == 1
if patch not in s:
    p.write_text(s.replace(needle, patch + needle))
PY
cmake -S "$upstream" -B "$upstream/build-metal" \
    -DCMAKE_BUILD_TYPE=Release -DBUILD_SHARED_LIBS=OFF \
    -DGGML_METAL=ON -DGGML_METAL_EMBED_LIBRARY=ON -DGGML_VULKAN=OFF \
    -DGGML_OPENMP=OFF -DWHISPER_BUILD_TESTS=OFF -DWHISPER_BUILD_EXAMPLES=ON \
    -DWHISPER_BUILD_SERVER=ON -DWHISPER_BUILD_IS_DEV=OFF
cmake --build "$upstream/build-metal" --target whisper-server --parallel 4
mkdir -p "$destination/bin"
cp "$upstream/build-metal/bin/whisper-server" "$destination/bin/"
cp "$upstream/LICENSE" "$destination/WHISPER-LICENSE"
otool -L "$destination/bin/whisper-server" > "$destination/linked-libraries.txt"
"$destination/bin/whisper-server" --help > "$destination/server-help.txt" 2>&1
python3 - "$destination" "$revision" <<'PY'
import hashlib
import json
import platform
import sys
from pathlib import Path
folder = Path(sys.argv[1])
info = dict(project="ggml-org/whisper.cpp", revision=sys.argv[2], version="1.9.6",
            harness_patch="log selected GPU description", system=platform.platform(),
            architecture=platform.machine(), gpu_backend="Metal",
            binary_sha256=hashlib.sha256((folder / "bin/whisper-server").read_bytes()).hexdigest())
(folder / "build-info.json").write_text(json.dumps(info, indent=2) + "\n")
PY
