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
        log + "whisper_backend_init_gpu: failed to initialize Vulkan0 backend",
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


@pytest.mark.parametrize("beam_size", [1, 3, 5])
def test_native_server_lifecycle(tmp_path, beam_size):
    # A real child and loopback connection exercise readiness, upload and cleanup.
    import sys

    script = tmp_path / "native.py"
    script.write_text(
        """
import json, sys
from http.server import BaseHTTPRequestHandler, HTTPServer
port = int(sys.argv[sys.argv.index("--port") + 1])
assert "-ng" in sys.argv and sys.argv[sys.argv.index("-bo") + 1] == "1"
assert sys.argv[sys.argv.index("--host") + 1] == "127.0.0.1"
class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b'{"status":"ok"}')
    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"]))
        assert b'RIFF' in body and b'temperature_inc' in body
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b'{"text":"Stop all engines."}')
HTTPServer(("127.0.0.1", port), Handler).serve_forever()
""".replace(
            "port = int", f"assert sys.argv[sys.argv.index('-bs') + 1] == '{beam_size}'\nport = int"
        )
    )
    # Executable shim keeps the production invocation intact on every test Python.
    shim = tmp_path / "server"
    shim.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{script}" "$@"\n')
    shim.chmod(0o700)
    server = v.Server(
        shim, tmp_path / "model", "cpu", tmp_path / "native.log", tmp_path, beam_size=beam_size
    )
    with server:
        assert server.load_seconds > 0
        assert server.request(b"RIFF test") == "Stop all engines."
        assert server.process.poll() is None
    assert server.process.poll() is not None


def test_binary_checksum_precedes_execution(tmp_path):
    folder = tmp_path / "bin"
    folder.mkdir()
    (folder / "whisper-server").write_bytes(b"not executable")
    (tmp_path / "build-info.json").write_text('{"binary_sha256":"wrong"}')
    with pytest.raises(ModelCacheError, match="checksum"):
        v.check_binary(tmp_path)


def test_prompt_is_explicit_in_every_request_and_does_not_carry_context():
    _, hinted = v.multipart(b"RIFF", "Railway: horn, whistle, train brake.")
    _, plain = v.multipart(b"RIFF")
    assert b"Railway: horn, whistle, train brake." in hinted
    assert b"Railway:" not in plain
    assert b'name="prompt"\r\n\r\n\r\n' in plain
    assert b'name="carry_initial_prompt"\r\n\r\nfalse' in hinted


def test_hint_file_is_bounded_plain_data(tmp_path):
    path = tmp_path / "hint.txt"
    literal = "Railway: train brake. $(touch SHOULD_NOT_EXIST)"
    path.write_text(literal)
    assert v.read_prompt(path) == literal
    assert v.read_prompt(None) == ""
    for invalid in (b"x" * 2049, b"bad\0hint", b"\n "):
        path.write_bytes(invalid)
        with pytest.raises(ValueError):
            v.read_prompt(path)


def test_metal_backend_is_verified_without_weakening_deck_checks():
    log = "whisper_backend_init_gpu: using MTL0 backend\nbenchmark GPU: Apple M4 Max\n"
    assert v.verify_backend(log, "metal") == dict(backend="MTL0", device="Apple M4 Max")
    for mode in ("cpu", "vulkan"):
        with pytest.raises(ModelCacheError):
            v.verify_backend(log, mode)
    for bad in (
        "",
        log.replace("MTL0 backend", "Vulkan0 backend"),
        log.replace("benchmark GPU:", "unknown:"),
        log + "failed to initialize",
    ):
        with pytest.raises(ModelCacheError):
            v.verify_backend(bad, "metal")
