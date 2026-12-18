#!/usr/bin/env bash
set -euo pipefail
upstream="${1:?whisper.cpp source path required}"
destination="${2:?artifact directory required}"
revision="$(git -C "$upstream" rev-parse HEAD)"
expected="96ec4d9823e9d0211944172da35f9f29134af990"
[[ "$revision" == "$expected" ]]
# Log the selected device description for a verifiable hardware-GPU result.
python3 - "$upstream/src/whisper.cpp" <<'PATCH'
import sys
from pathlib import Path
p = Path(sys.argv[1])
s = p.read_text()
needle = '    ggml_backend_t result = ggml_backend_dev_init(dev, nullptr);'
assert s.count(needle) == 1
s = s.replace(needle, '    WHISPER_LOG_INFO("benchmark GPU: %s\\n", '
              'ggml_backend_dev_description(dev));\n' + needle)
p.write_text(s)
PATCH
cmake -S "$upstream" -B "$upstream/build-vulkan" -G Ninja \
  -DCMAKE_BUILD_TYPE=Release -DBUILD_SHARED_LIBS=OFF \
  -DCMAKE_EXE_LINKER_FLAGS="-static-libgcc -static-libstdc++" \
  -DGGML_VULKAN=ON -DGGML_NATIVE=OFF -DGGML_AVX2=ON \
  -DGGML_AVX512=OFF -DGGML_FMA=ON -DGGML_F16C=ON -DGGML_OPENMP=OFF \
  -DWHISPER_BUILD_TESTS=OFF -DWHISPER_BUILD_EXAMPLES=ON \
  -DWHISPER_BUILD_SERVER=ON -DWHISPER_BUILD_IS_DEV=OFF
cmake --build "$upstream/build-vulkan" --target whisper-server --parallel 2
mkdir -p "$destination/bin"
cp "$upstream/build-vulkan/bin/whisper-server" "$destination/bin/"
cp "$upstream/LICENSE" "$destination/WHISPER-LICENSE"
ldd "$destination/bin/whisper-server" > "$destination/linked-libraries.txt"
"$destination/bin/whisper-server" --help > "$destination/server-help.txt" 2>&1
python3 - "$destination" "$revision" <<'PY'
import hashlib
import json
import platform
import sys
from pathlib import Path
folder = Path(sys.argv[1])
info = dict(project="ggml-org/whisper.cpp", revision=sys.argv[2], version="1.9.6",
            harness_patch="log selected GPU description",
            system=platform.platform(), gpu_backend="Vulkan", cpu_isa="AVX2",
            binary_sha256=hashlib.sha256((folder / "bin/whisper-server").read_bytes()).hexdigest())
(folder / "build-info.json").write_text(json.dumps(info, indent=2) + "\n")
PY
