"""Native benchmark contracts without a GPU, model download or cloud request."""

import json
import subprocess
from pathlib import Path

import pytest

from pytrain_mcp import speech_vulkan as v
from pytrain_mcp.speech_models import GGML_SMALL_EN, ModelCacheError


def test_hardware_required():
    log = (
        "whisper_backend_init_gpu: using Vulkan0 backend\n"
        "benchmark GPU: AMD Custom GPU 0405 (RADV VANGOGH)\n"
    )
    assert v.verify_backend(log, "vulkan")["backend"] == "Vulkan0"
    for bad in (
        "",
        log.replace("AMD Custom GPU 0405 (RADV VANGOGH)", "llvmpipe"),
        log.replace("benchmark GPU:", "unknown:"),
    ):
        with pytest.raises(ModelCacheError):
            v.verify_backend(bad, "vulkan")
    assert v.verify_backend("whisper_backend_init_gpu: no GPU found", "cpu") == "CPU"
    with pytest.raises(ModelCacheError):
        v.verify_backend(log, "cpu")


def test_ggml_provenance():
    assert (
        GGML_SMALL_EN.provenance()["weights_sha256"]
        == dict(GGML_SMALL_EN.files)["ggml-small.en.bin"]
    )


def test_multipart_preserves_audio_and_fixed_decoding():
    audio = b"RIFF\x00\xffwave"
    boundary, body = v.multipart(audio)
    assert audio in body
    assert body.endswith(f"--{boundary}--\r\n".encode())
    for field in (b"temperature", b"temperature_inc", b"token_timestamps", b"json"):
        assert field in body


def test_request_is_loopback_and_validates_response(tmp_path):
    server = v.Server(Path("binary"), Path("model"), "cpu", tmp_path / "log", tmp_path)
    server.url = "http://127.0.0.1:12345"
    observed = []

    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

        def read(self, limit):
            return json.dumps({"text": " Stop. "}).encode()

    class HTTP:
        def open(self, request, timeout):
            observed.append((request, timeout))
            return Response()

    server.http = HTTP()
    assert server.request(b"wav") == "Stop."
    assert observed[0][0].full_url == "http://127.0.0.1:12345/inference"
    assert observed[0][1] == 120


def test_shutdown_kills_stuck_child(tmp_path):
    server = v.Server(Path("binary"), Path("model"), "cpu", tmp_path / "log", tmp_path)
    calls = []

    class Process:
        def poll(self):
            return None

        def terminate(self):
            calls.append("terminate")

        def kill(self):
            calls.append("kill")

        def wait(self, timeout):
            calls.append("wait")
            if "kill" not in calls:
                raise subprocess.TimeoutExpired("binary", timeout)

    server.process = Process()
    server.__exit__(None, None, None)
    assert calls == ["terminate", "wait", "kill", "wait"]


def test_build_patch_is_valid_cpp(tmp_path):
    # Exercise the embedded patch independently of Linux CMake/Vulkan.
    source = tmp_path / "src"
    source.mkdir()
    file = source / "whisper.cpp"
    file.write_text("    ggml_backend_t result = ggml_backend_dev_init(dev, nullptr);\n")
    script = (Path(__file__).parents[1] / "tools/build-whisper-vulkan.sh").read_text()
    patch = script.split("<<'PATCH'\n", 1)[1].split("\nPATCH", 1)[0]
    subprocess.run(
        [__import__("sys").executable, "-", str(file)], input=patch, text=True, check=True
    )
    result = file.read_text()
    assert 'WHISPER_LOG_INFO("benchmark GPU: %s\\n",' in result
    assert "description(dev));\n    ggml_backend_t" in result
