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
    hint = "Railway vocabulary: locomotive, horn, whistle, bell, train brake."
    for index, (beam_size, initial_prompt) in enumerate(((1, ""), (3, ""), (5, ""), (5, hint))):
        with Server(
            binary,
            model,
            "cpu",
            folder / f"native-{index}.log",
            folder,
            beam_size=beam_size,
            initial_prompt=initial_prompt,
        ) as server:
            for _ in range(2):
                text = server.request(_wav(b"\0\0" * 16000))
                assert isinstance(text, str)
            print(f"Native beam {beam_size} inference succeeded twice with one loaded model.")
        assert server.process.poll() is not None
    print("GPU performance is not measured by this CPU smoke test.")
