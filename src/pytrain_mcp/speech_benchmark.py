"""Record and replay speech samples without creating a layout/control session."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import io
import json
import math
import os
import platform
import random
import re
import statistics
import sys
import time
import wave
from datetime import datetime, timezone
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

from .version import add_version_argument
from .voice import (
    DEFAULT_TRANSCRIPTION_MODEL,
    MAX_AUDIO_BYTES,
    SAMPLE_RATE,
    OpenAITranscriber,
    SoundDeviceRecorder,
    VoiceError,
    _validate_wav,
    read_terminal_line,
)

PHRASES = (
    "Select my Amtrak switcher.",
    "Fire up Biden.",
    "Start my Amtrak switcher.",
    "Shut her down silently.",
    "Ring the bell once.",
    "Blow the horn twice.",
    "Set her to slow speed.",
    "Set engine eighty eight to speed ten.",
    "Set engine seven thirty seven to speed zero.",
    "Stop all engines.",
    "Shutdown all engines.",
    "Reverse direction.",
    "Momentum up.",
    "Apply the train brake.",
    "Open the rear coupler.",
    "Smoke off.",
    "RPM down.",
    "Effects up.",
    "Make it quieter.",
    "Turn the lights on, then ring the bell.",
)


VALIDATION_PHRASES = (
    "Blow the horn twice.",
    "Blow the horn once.",
    "Sound the horn.",
    "Blow the whistle twice.",
    "Ring the bell once.",
    "Apply the train brake.",
    "Release the train brake.",
    "Set the train brake to two.",
    "Increase the train brake.",
    "Decrease the train brake.",
    "Do not blow the horn.",
    "Do not apply the brake.",
    "Is the train brake on?",
    "Which engine is selected?",
    "Start my Amtrak switcher.",
    "Fire up Biden.",
    "Shut her down silently.",
    "Set engine eighty eight to speed five.",
    "Stop all engines.",
    "Smoke off.",
    "Turn the headlight on.",
    "Make it quieter.",
    "Open the front coupler.",
    "Turn the lights on, then ring the bell.",
)


def _private_write(path, content):
    # Exclusive creation avoids overwriting recordings or previous results.
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as stream:
        stream.write(content)


def _json_bytes(value):
    return (json.dumps(value, indent=2, ensure_ascii=False) + "\n").encode()


async def record_corpus(
    folder, *, phrases=PHRASES, recorder=None, read_line=read_terminal_line, metadata=None
):
    folder = Path(folder).expanduser()
    folder.mkdir(parents=True, mode=0o700, exist_ok=False)
    recorder = recorder or SoundDeviceRecorder()
    entries = []
    print("Benchmark recordings stay on disk. Nothing is transcribed or sent to the layout.")
    print("Read each phrase exactly; Enter starts/stops. Type q before recording to finish.")
    try:
        for number, phrase in enumerate(phrases, 1):
            answer = await read_line(f"\n{number}/{len(phrases)}: {phrase}\nEnter to record: ")
            if answer.strip().casefold() in {"q", "quit"}:
                break
            if answer.strip():
                raise VoiceError("Use Enter to record or q to finish.")
            audio = await recorder.capture(lambda: read_line("Recording; Enter to stop: "))
            _validate_wav(audio)
            name = f"{number:02d}.wav"
            _private_write(folder / name, audio)
            entries.append({"file": name, "expected": phrase})
            # Persist each successful sample, retaining it if capture is interrupted.
            temporary = folder / ".manifest.tmp"
            _private_write(
                temporary,
                _json_bytes({"version": 1, "samples": entries, "capture": metadata or {}}),
            )
            temporary.replace(folder / "manifest.json")
            print(f"Saved {name}")
    finally:
        print(f"Saved {len(entries)} sample(s) in {folder}")
    return entries


def load_corpus(folder):
    root = Path(folder).expanduser().resolve()
    manifest = json.loads((root / "manifest.json").read_text())
    entries = manifest.get("samples") if isinstance(manifest, dict) else None
    if (
        not isinstance(manifest, dict)
        or manifest.get("version") != 1
        or not isinstance(entries, list)
        or not 1 <= len(entries) <= 100
    ):
        raise VoiceError("Expected a version 1 manifest containing 1–100 samples.")
    samples = []
    seen = set()
    for entry in entries:
        if not isinstance(entry, dict):
            raise VoiceError("Invalid sample entry.")
        filename, expected = entry.get("file"), entry.get("expected")
        if not isinstance(filename, str) or not isinstance(expected, str) or not expected.strip():
            raise VoiceError(
                "Each sample needs a relative file and a nonempty expected transcript."
            )
        if len(expected) > 4000:
            raise VoiceError("Expected transcripts must be at most 4000 characters.")
        path = (root / filename).resolve()
        if Path(filename).is_absolute() or not path.is_relative_to(root) or path in seen:
            raise VoiceError("Samples must be unique files inside the corpus directory.")
        seen.add(path)
        with path.open("rb") as stream:
            audio = stream.read(MAX_AUDIO_BYTES + 1)
        _validate_wav(audio)
        with wave.open(io.BytesIO(audio), "rb") as stream:
            seconds = stream.getnframes() / stream.getframerate()
        samples.append(
            dict(
                file=filename,
                expected=expected,
                audio=audio,
                seconds=seconds,
                sha256=hashlib.sha256(audio).hexdigest(),
            )
        )
    return samples


def _words(text):
    return re.findall(r"\w+", text.casefold())


def word_errors(expected, actual):
    reference, hypothesis = _words(expected), _words(actual)
    row = list(range(len(hypothesis) + 1))
    for i, word in enumerate(reference, 1):
        previous, row = row, [i]
        for j, heard in enumerate(hypothesis, 1):
            row.append(min(row[-1] + 1, previous[j] + 1, previous[j - 1] + (word != heard)))
    return row[-1], len(reference)


class LocalTranscriber:
    def __init__(self, args):
        self.backend = args.backend
        self.beam_size = getattr(args, "whisper_beam_size", 1)
        if type(self.beam_size) is not int or self.beam_size not in (1, 3, 5):
            raise ValueError("Whisper beam size must be 1, 3 or 5.")
        if self.backend == "faster-whisper":
            from faster_whisper import WhisperModel

            self.model = WhisperModel(
                args.whisper_model, device="cpu", compute_type="int8", cpu_threads=args.threads
            )
        else:
            from vosk import Model, SetLogLevel

            if args.vosk_model is None or not args.vosk_model.expanduser().is_dir():
                raise VoiceError("Vosk requires -vosk-model PATH to an extracted model directory.")
            SetLogLevel(-1)
            self.model = Model(str(args.vosk_model.expanduser()))

    def _transcribe(self, audio):
        if self.backend == "faster-whisper":
            segments, _ = self.model.transcribe(
                io.BytesIO(audio),
                language="en",
                beam_size=self.beam_size,
                condition_on_previous_text=False,
                vad_filter=False,
                temperature=0,
            )
            # Inference is lazy: include consuming every segment in the timing.
            return " ".join(segment.text.strip() for segment in segments).strip()
        from vosk import KaldiRecognizer

        recognizer = KaldiRecognizer(self.model, SAMPLE_RATE)
        parts = []
        with wave.open(io.BytesIO(audio), "rb") as stream:
            while chunk := stream.readframes(4000):
                if recognizer.AcceptWaveform(chunk):
                    parts.append(json.loads(recognizer.Result()).get("text", ""))
        parts.append(json.loads(recognizer.FinalResult()).get("text", ""))
        return " ".join(part for part in parts if part).strip()

    async def transcribe(self, audio):
        return await asyncio.to_thread(self._transcribe, audio)

    async def aclose(self):
        self.model = None


def create_transcriber(args):
    if args.backend != "openai":
        return LocalTranscriber(args)
    # Only explicitly requested cloud runs load credentials or initialize a provider.
    if args.env_file.expanduser().is_file():
        from dotenv import load_dotenv

        load_dotenv(args.env_file.expanduser(), override=False, interpolate=False)
    return OpenAITranscriber(model=args.openai_model, timeout=args.timeout)


async def measure(samples, transcriber, *, repeats=3, clock=time.perf_counter):
    started = clock()
    warmup_text = await transcriber.transcribe(samples[0]["audio"])
    warmup = {"seconds": clock() - started, "file": samples[0]["file"], "text": warmup_text}
    trials = [(repeat, sample) for repeat in range(1, repeats + 1) for sample in samples]
    random.Random(0).shuffle(trials)
    rows = []
    for repeat, sample in trials:
        started = clock()
        text = await transcriber.transcribe(sample["audio"])
        seconds = clock() - started
        errors, words = word_errors(sample["expected"], text)
        rows.append(
            dict(
                file=sample["file"],
                repeat=repeat,
                seconds=seconds,
                text=text,
                word_errors=errors,
                reference_words=words,
                exact_match=_words(sample["expected"]) == _words(text),
            )
        )
    latencies = sorted(row["seconds"] for row in rows)
    total_words = sum(row["reference_words"] for row in rows)
    return dict(
        warmup=warmup,
        trials=rows,
        summary=dict(
            count=len(rows),
            median_seconds=statistics.median(latencies),
            p95_seconds=latencies[math.ceil(len(latencies) * 0.95) - 1],
            exact_match_fraction=sum(row["exact_match"] for row in rows) / len(rows),
            word_error_rate=sum(row["word_errors"] for row in rows) / max(1, total_words),
        ),
    )


def _versions():
    result = {}
    for package in ("openai", "faster-whisper", "ctranslate2", "av", "vosk", "sounddevice"):
        try:
            result[package] = version(package)
        except PackageNotFoundError:
            pass
    return result


async def run_benchmark(args):
    # Validate every input before creating a provider or sending any audio.
    samples = load_corpus(args.corpus)
    capture = json.loads((args.corpus.expanduser() / "manifest.json").read_text()).get(
        "capture", {}
    )
    capture = (
        {
            key: value
            for key, value in capture.items()
            if key in {"condition", "recorder", "input_device", "phrase_set"}
            and isinstance(value, str)
            and len(value) <= 256
        }
        if isinstance(capture, dict)
        else {}
    )
    output = args.output.expanduser()
    if output.exists():
        raise VoiceError("Output already exists; choose a new report filename.")
    print(f"Replaying {len(samples)} samples via {args.backend}, {args.repeats} repeats.")
    if args.backend == "openai":
        print("This sends saved audio to OpenAI, including one warm-up request; API charges apply.")
    started = time.perf_counter()
    transcriber = create_transcriber(args)
    load_seconds = time.perf_counter() - started
    try:
        report = await measure(samples, transcriber, repeats=args.repeats)
    finally:
        await transcriber.aclose()
    report.update(
        version=1,
        created_at=datetime.now(timezone.utc).isoformat(),
        backend=args.backend,
        model=(
            args.openai_model
            if args.backend == "openai"
            else args.whisper_model
            if args.backend == "faster-whisper"
            else args.vosk_model.name
        ),
        settings={
            "threads": args.threads,
            "cpu_int8": args.backend == "faster-whisper",
            "whisper_beam_size": getattr(args, "whisper_beam_size", 1)
            if args.backend == "faster-whisper"
            else None,
            "language": "en",
            "seed": 0,
        },
        host={
            "system": platform.system(),
            "machine": platform.machine(),
            "python": platform.python_version(),
            "cpu_count": os.cpu_count(),
        },
        capture=capture,
        packages=_versions(),
        initialization_seconds=load_seconds,
        corpus=[{k: v for k, v in sample.items() if k != "audio"} for sample in samples],
    )
    _private_write(output, _json_bytes(report))
    summary = report["summary"]
    print(
        f"Median {summary['median_seconds']:.3f}s; p95 {summary['p95_seconds']:.3f}s; "
        f"exact {summary['exact_match_fraction']:.0%}; WER {summary['word_error_rate']:.1%}"
    )
    print(f"Report: {output}")
    return report


def _positive(value):
    number = int(value)
    if not 1 <= number <= 32:
        raise argparse.ArgumentTypeError("Use an integer from 1 to 32.")
    return number


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    add_version_argument(parser)
    commands = parser.add_subparsers(dest="mode", required=True)
    record = commands.add_parser("record", help="Save explicit microphone recordings locally")
    record.add_argument("-corpus", "--corpus", type=Path, required=True)
    record.add_argument(
        "-phrase-set", "--phrase-set", choices=["baseline", "validation"], default="baseline"
    )
    record.add_argument(
        "-condition",
        "--condition",
        choices=["unspecified", "quiet", "layout-noise"],
        default="unspecified",
    )
    record.add_argument(
        "-recorder", "--recorder", choices=["auto", "pipewire", "sounddevice"], default="auto"
    )
    record.add_argument(
        "-input-device",
        "--input-device",
        help="PipeWire target node or sounddevice input name/index",
    )
    run = commands.add_parser("run", help="Replay the corpus; no layout commands are executed")
    run.add_argument("-corpus", "--corpus", type=Path, required=True)
    run.add_argument(
        "-backend", "--backend", choices=["openai", "vosk", "faster-whisper"], required=True
    )
    run.add_argument("-output", "--output", type=Path, required=True)
    run.add_argument("-repeats", "--repeats", type=_positive, default=3)
    run.add_argument("-threads", "--threads", type=_positive, default=4)
    run.add_argument("-whisper-model", "--whisper-model", default="base.en")
    run.add_argument(
        "-whisper-beam-size",
        "--whisper-beam-size",
        type=int,
        choices=[1, 3, 5],
        default=1,
        help="Decoder alternatives; 1 retains the original baseline",
    )
    run.add_argument("-vosk-model", "--vosk-model", type=Path)
    run.add_argument("-openai-model", "--openai-model", default=DEFAULT_TRANSCRIPTION_MODEL)
    run.add_argument("-env-file", "--env-file", type=Path, default=Path(".env"))
    run.add_argument("-timeout", "--timeout", type=float, default=45.0)
    args = parser.parse_args(argv)
    if args.mode == "run" and (not math.isfinite(args.timeout) or args.timeout <= 0):
        parser.error("Timeout must be a positive finite number.")
    try:
        if args.mode == "record":
            from .benchmark_recording import select_recorder

            recorder, kind = select_recorder(args.recorder, args.input_device)
            metadata = {
                "condition": args.condition,
                "recorder": kind,
                "input_device": args.input_device or "default",
                "phrase_set": args.phrase_set,
            }
            phrases = VALIDATION_PHRASES if args.phrase_set == "validation" else PHRASES
            print(f"Input: {kind}, {metadata['input_device']}; condition: {args.condition}.")
            asyncio.run(
                record_corpus(args.corpus, phrases=phrases, recorder=recorder, metadata=metadata)
            )
        else:
            asyncio.run(run_benchmark(args))
        return 0
    except (KeyboardInterrupt, EOFError):
        print("Benchmark stopped. Previously saved recordings are retained.", file=sys.stderr)
        return 130
    except Exception as exc:
        # Provider/native-library exceptions may include credentials or private paths.
        detail = str(exc) if isinstance(exc, VoiceError) else type(exc).__name__
        print(f"Benchmark failed: {detail}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
