"""Offline Deck comparison using a persistent, loopback-only whisper.cpp server."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import platform
import re
import socket
import subprocess
import time
import urllib.request
from pathlib import Path

from . import speech_benchmark as bench
from .speech_models import GGML_SMALL_EN, ModelCacheError, ensure_model, invalid_files
from .speech_speed import capture_metadata


def verify_backend(log, mode):
    selected = re.search(r"whisper_backend_init_gpu: using (Vulkan\d+) backend", log)
    if mode == "cpu":
        if selected:
            raise ModelCacheError("CPU comparison unexpectedly selected Vulkan.")
        return "CPU"
    hardware = re.search(r"benchmark GPU: (.+)", log)
    if not selected or not hardware or "failed to initialize" in log:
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


def load_study_corpus(folder):
    manifest = json.loads((folder / "manifest.json").read_text())
    if manifest.get("study") == "final-horn-v1":
        from .speech_final_validation import load_corpus

        return load_corpus(folder)
    return bench.load_corpus(folder)


async def run(args):
    initial_prompt = read_prompt(args.prompt_file)
    if invalid_files(GGML_SMALL_EN, args.model_dir):
        raise ModelCacheError("GGML model missing/corrupt. Run prepare first.")
    binary, build = check_binary(args.native)
    # Validate all inputs before starting either native backend.
    corpora = [(corpus, load_study_corpus(corpus)) for corpus in args.corpora]
    args.output.mkdir(mode=0o700, parents=True, exist_ok=False)
    reports = []
    modes = ("cpu", "vulkan") if args.backend == "both" else (args.backend,)
    for mode in modes:
        temporary = args.output / f"tmp-{mode}"
        temporary.mkdir(mode=0o700)
        with Server(
            binary,
            (args.model_dir / GGML_SMALL_EN.weights_file).resolve(),
            mode,
            args.output / f"{mode}.log",
            temporary.resolve(),
            beam_size=args.beam_size,
            initial_prompt=initial_prompt,
        ) as server:
            for index, (corpus, samples) in enumerate(corpora, 1):
                result = await bench.measure(samples, server, repeats=args.repeats)
                result.update(
                    backend=f"whisper.cpp-{mode}",
                    case=args.case,
                    corpus=str(corpus),
                    capture=capture_metadata(corpus),
                    samples=[
                        {key: value for key, value in sample.items() if key != "audio"}
                        for sample in samples
                    ],
                    hardware=server.hardware,
                    load_seconds=server.load_seconds,
                    build=build,
                    model_source=GGML_SMALL_EN.provenance(),
                    host=platform.platform(),
                    settings=dict(
                        initial_prompt=initial_prompt,
                        threads=4,
                        beam_size=args.beam_size,
                        best_of=1,
                        temperature=0,
                        flash_attention=False,
                        no_context=True,
                    ),
                )
                path = args.output / f"{mode}-{index}.json"
                bench._private_write(path, bench._json_bytes(result))
                reports.append(result)
                print(f"{mode} {corpus}: {result['summary']}", flush=True)
        temporary.rmdir()
    return reports


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="mode", required=True)
    check = commands.add_parser("check")
    check.add_argument("--native", type=Path, default=Path("whisper-vulkan"))
    check.add_argument("-prompt-file", "--prompt-file", type=Path)
    prepare = commands.add_parser("prepare")
    prepare.add_argument("--model-dir", type=Path, default=Path("models/ggml-small.en"))
    run_parser = commands.add_parser("run")
    run_parser.add_argument("--model-dir", type=Path, default=Path("models/ggml-small.en"))
    run_parser.add_argument("--native", type=Path, default=Path("whisper-vulkan"))
    run_parser.add_argument("--output", type=Path, required=True)
    run_parser.add_argument("--repeats", type=bench._positive, default=3)
    run_parser.add_argument("-prompt-file", "--prompt-file", type=Path)
    run_parser.add_argument("-beam-size", "--beam-size", type=int, choices=(1, 3, 5), default=1)
    run_parser.add_argument(
        "-backend", "--backend", choices=("both", "cpu", "vulkan"), default="both"
    )
    run_parser.add_argument(
        "-case",
        "--case",
        default="candidate",
        choices=("reference-start", "candidate", "reference-end"),
    )
    compare = commands.add_parser("compare")
    compare.add_argument("-output", "--output", type=Path, required=True)
    compare.add_argument(
        "-reference-dir", "--reference-dir", type=Path, default=Path("vulkan-beam-reference")
    )
    compare.add_argument("reports", type=Path, nargs="+")
    compare.add_argument("-study", "--study", choices=("beam", "hint"), default="beam")
    compare.add_argument("--without-history", action="store_true")
    run_parser.add_argument("corpora", type=Path, nargs="+")
    args = parser.parse_args(argv)
    try:
        if args.mode == "check":
            read_prompt(args.prompt_file)
            _, build = check_binary(args.native)
            print("Verified native binary:", build["revision"])
        elif args.mode == "compare":
            from .speech_vulkan_compare import compare_reports

            result = compare_reports(
                args.reports,
                () if args.without_history else args.reference_dir.glob("*.json"),
                study=args.study,
            )
            bench._private_write(args.output, bench._json_bytes(result))
            for row in result["comparisons"]:
                print(
                    f"{row['condition']} {row['case']} beam {row['beam_size']}: "
                    f"{row['median_seconds']:.3f}s; normalized accuracy "
                    f"{row['number_normalized_match_fraction']:.0%}; "
                    f"{len(row['changed_files'])} transcripts changed"
                )
                if "non_speech_trials" in row:
                    print(
                        f"  Speech matches: {row['speech_match_fraction']:.0%}; "
                        f"non-speech captures producing text: "
                        f"{row['non_speech_nonempty_trials']}/{row['non_speech_trials']}"
                    )
        elif args.mode == "prepare":
            changed = ensure_model(GGML_SMALL_EN, args.model_dir)
            print(
                "Downloaded verified GGML small.en."
                if changed
                else "Verified cached GGML small.en."
            )
        else:
            asyncio.run(run(args))
        return 0
    except KeyboardInterrupt:
        return 130
    except Exception as exc:
        print(f"Vulkan study failed: {exc}")
        return 1
