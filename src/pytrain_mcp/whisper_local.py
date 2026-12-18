"""Pinned local whisper.cpp server lifecycle shared by the app and benchmarks."""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
import socket
import subprocess
import time
import urllib.request

from .speech_models import ModelCacheError


def verify_backend(log, mode):
    if mode not in {"cpu", "vulkan", "metal"}:
        raise ModelCacheError("Unsupported local speech backend.")
    selected = re.search(r"whisper_backend_init_gpu: using (\S+) backend", log)
    if mode == "cpu":
        if selected:
            raise ModelCacheError("CPU comparison unexpectedly selected Vulkan.")
        return "CPU"
    hardware = re.search(r"benchmark GPU: (.+)", log)
    if mode == "metal":
        if (
            not selected
            or not re.fullmatch(r"MTL\d+", selected[1])
            or not hardware
            or "failed to initialize" in log
        ):
            raise ModelCacheError("Metal hardware use was not confirmed; inspect the native log.")
        return dict(backend=selected[1], device=hardware[1].strip())
    if (
        not selected
        or not re.fullmatch(r"Vulkan\d+", selected[1])
        or not hardware
        or "failed to initialize" in log
    ):
        raise ModelCacheError("Vulkan hardware use was not confirmed; inspect the native log.")
    name = hardware[1].strip()
    if not re.search(r"AMD|RADV|VANGOGH|Van Gogh", name, re.I) or re.search(
        r"llvmpipe|lavapipe|swiftshader|software", name, re.I
    ):
        raise ModelCacheError("Expected the Deck AMD GPU; refusing an unknown/software adapter.")
    return dict(backend=selected[1], device=name)


def multipart(audio, initial_prompt=""):
    validate_prompt(initial_prompt)
    # A boundary absent from the WAV avoids accidental multipart delimiter collisions.
    boundary = "pytrain-" + hashlib.sha256(audio).hexdigest()
    fields = {
        "prompt": initial_prompt,
        "carry_initial_prompt": "false",
        "response_format": "json",
        "language": "en",
        "temperature": "0.0",
        "temperature_inc": "0.0",
        "token_timestamps": "false",
    }
    chunks = []
    for key, value in fields.items():
        chunks.append(
            f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"'
            f"\r\n\r\n{value}\r\n".encode()
        )
    chunks.extend(
        [
            f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="sample.wav"'
            "\r\nContent-Type: audio/wav\r\n\r\n".encode(),
            audio,
            f"\r\n--{boundary}--\r\n".encode(),
        ]
    )
    return boundary, b"".join(chunks)


class Server:
    def __init__(self, binary, model, mode, log, temporary, *, beam_size=1, initial_prompt=""):
        if type(beam_size) is not int or beam_size not in (1, 3, 5):
            raise ValueError("Beam size must be 1, 3 or 5.")
        validate_prompt(initial_prompt)
        self.initial_prompt = initial_prompt
        self.beam_size = beam_size
        self.binary, self.model, self.mode = binary, model, mode
        self.log, self.temporary = log, temporary
        self.process = None
        self.stream = None
        self.http = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def __enter__(self):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        self.url = f"http://127.0.0.1:{port}"
        command = [
            str(self.binary),
            "-m",
            str(self.model),
            "-t",
            "4",
            "-bo",
            "1",
            "-bs",
            str(self.beam_size),
            "-l",
            "en",
            "-nf",
            "-nfa",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--tmp-dir",
            str(self.temporary),
        ]
        if self.mode == "cpu":
            command.append("-ng")
        self.stream = self.log.open("xb")
        start = time.perf_counter()
        try:
            self.process = subprocess.Popen(command, stdout=self.stream, stderr=self.stream)
            deadline = start + 180
            while time.perf_counter() < deadline:
                if self.process.poll() is not None:
                    raise ModelCacheError("Native server exited; inspect its log.")
                try:
                    with self.http.open(self.url + "/health", timeout=1) as response:
                        if json.loads(response.read(4096)).get("status") == "ok":
                            break
                except (OSError, ValueError):
                    pass
                time.sleep(0.1)
            else:
                raise ModelCacheError("Native server startup timed out.")
            self.load_seconds = time.perf_counter() - start
            self.hardware = verify_backend(self.log.read_text(errors="replace"), self.mode)
            return self
        except BaseException:
            self.__exit__(None, None, None)
            raise

    def __exit__(self, *_):
        if self.process is not None and self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(timeout=5)
        if self.stream:
            self.stream.close()

    def request(self, audio):
        boundary, body = multipart(audio, self.initial_prompt)
        request = urllib.request.Request(
            self.url + "/inference",
            data=body,
            headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        )
        with self.http.open(request, timeout=120) as response:
            raw = response.read(1024 * 1024 + 1)
        if len(raw) > 1024 * 1024:
            raise ModelCacheError("Oversized transcription response.")
        result = json.loads(raw)
        if not isinstance(result, dict) or not isinstance(result.get("text"), str):
            raise ModelCacheError("Invalid transcription response.")
        return result["text"].strip()

    async def transcribe(self, audio):
        # Local HTTP only; no cloud provider or MCP control is involved.
        return await asyncio.to_thread(self.request, audio)


def check_binary(native):
    build = json.loads((native / "build-info.json").read_text())
    binary = (native / "bin/whisper-server").resolve()
    if hashlib.sha256(binary.read_bytes()).hexdigest() != build["binary_sha256"]:
        raise ModelCacheError("Native binary checksum mismatch.")
    result = subprocess.run([str(binary), "--help"], capture_output=True, timeout=15)
    if result.returncode:
        detail = result.stderr.decode(errors="replace")[:500]
        raise ModelCacheError("Native binary could not launch: " + detail)
    return binary, build


def validate_prompt(text):
    if not isinstance(text, str) or len(text.encode("utf-8")) > 2048 or "\0" in text:
        raise ValueError(
            "Vocabulary hint must be plain text, at most 2048 UTF-8 bytes, without NUL."
        )


def read_prompt(path):
    if path is None:
        return ""
    with path.open("rb") as stream:
        raw = stream.read(2049)
    if len(raw) > 2048:
        raise ValueError("Vocabulary hint exceeds 2048 bytes.")
    text = raw.decode("utf-8").strip()
    validate_prompt(text)
    if not text:
        raise ValueError("Vocabulary hint file is empty.")
    return text
