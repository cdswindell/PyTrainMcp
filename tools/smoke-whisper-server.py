"""Linux native HTTP smoke test using synthetic audio, without microphone/layout access."""

import hashlib
import tempfile
import urllib.request
from pathlib import Path

from pytrain_mcp.speech_models import GGML_SMALL_EN
from pytrain_mcp.speech_vulkan import Server, check_binary
from pytrain_mcp.voice import _wav

binary, build = check_binary(Path("whisper-vulkan"))
with tempfile.TemporaryDirectory() as directory:
    folder = Path(directory)
    model = folder / GGML_SMALL_EN.weights_file
    url = (
        f"https://huggingface.co/{GGML_SMALL_EN.repo}/resolve/"
        f"{GGML_SMALL_EN.revision}/{GGML_SMALL_EN.weights_file}"
    )
    urllib.request.urlretrieve(url, model)
    assert hashlib.sha256(model.read_bytes()).hexdigest() == dict(GGML_SMALL_EN.files)[model.name]
    with Server(binary, model, "cpu", folder / "native.log", folder) as server:
        for _ in range(2):
            text = server.request(_wav(b"\0\0" * 16000))
            assert isinstance(text, str)
        print("Native CPU inference succeeded twice with one loaded model.")
        print("GPU performance is not measured by this CPU smoke test.")
    assert server.process.poll() is not None
